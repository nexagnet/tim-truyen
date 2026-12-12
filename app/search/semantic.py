"""Idea search: rank every novel card against the reader's vague memory.

No keyword or rule matching happens here. The reader's text and the cards go to
Jev as one `choice` question and the per-option probabilities become the
ranking. A library bigger than one question can hold is searched in shards and
the shard winners play a final round.
"""
import asyncio
import hashlib
import logging
import random
import time
from collections import OrderedDict
from dataclasses import dataclass, field, replace
from datetime import date

from sqlalchemy import func, select

from app import config
from app.models import NovelCard
from app.search.jev import JevError

logger = logging.getLogger(__name__)
NONE_LABEL = "NONE"
NONE_TEXT = "Không truyện nào ở trên khớp với ký ức này."
SHARD_WINNERS = 5
RESULT_LIMIT = 8
CACHE_SIZE = 500
CACHE_TTL_SECONDS = 24 * 3600
SHARD_CONCURRENCY = 4
INSTRUCTIONS = ("The state is what a reader vaguely remembers about a web novel, written in Vietnamese. "
                "Each option is a summary of one novel. Choose the novel the reader most likely means. "
                f"If no summary plausibly fits, choose {NONE_LABEL}.")


class IdeaSearchUnavailable(Exception):
    """The daily Jev budget is spent."""


def normalize_query(text):
    return " ".join((text or "").split()).casefold()


@dataclass(frozen=True)
class SearchOutcome:
    novel_ids: tuple = ()
    uncertain: bool = False
    cached: bool = False
    no_index: bool = False
    calls: int = 0
    cost_usd: float = 0.0


@dataclass
class DailyBudget:
    """Caps Jev calls per UTC day. In RAM like the rate limiter (one web
    process); a restart resets it, which costs cents, not dollars."""
    limit: int
    day: date = field(default_factory=date.today)
    used: int = 0

    def take(self, calls):
        today = date.today()
        if today != self.day:
            self.day, self.used = today, 0
        if self.limit and self.used + calls > self.limit:
            return False
        self.used += calls
        return True


class ResultCache:
    """Same question twice in a day should not be paid for twice."""
    def __init__(self, size=CACHE_SIZE, ttl=CACHE_TTL_SECONDS):
        self.size, self.ttl, self.items = size, ttl, OrderedDict()

    def get(self, key):
        entry = self.items.get(key)
        if entry is None or entry[0] < time.monotonic():
            self.items.pop(key, None)
            return None
        self.items.move_to_end(key)
        return entry[1]

    def put(self, key, value):
        self.items[key] = (time.monotonic() + self.ttl, value)
        self.items.move_to_end(key)
        while len(self.items) > self.size:
            self.items.popitem(last=False)

    def clear(self):
        self.items.clear()


cache = ResultCache()
budget = DailyBudget(config.IDEA_SEARCH_DAILY_LIMIT)


def label_for(novel_id):
    return f"n{novel_id}"


def shuffled(items, seed_text):
    """Jev favours the first option, so order is shuffled, but from the query's
    own hash: the same question always gets the same order and stays cacheable."""
    ordered = sorted(items)
    random.Random(hashlib.sha256(seed_text.encode()).digest()).shuffle(ordered)
    return ordered


async def index_version(db):
    count, newest = (await db.execute(select(func.count(NovelCard.novel_id),
                                             func.max(NovelCard.created_at)))).one()
    return f"{count}:{newest}"


def ranked(probabilities):
    """(label, probability) pairs, best first, ties broken by label for stability."""
    return sorted(probabilities.items(), key=lambda pair: (-pair[1], pair[0]))


async def ask(jev, query, cards):
    """One Jev question over ``cards`` (label -> text), options in shuffled order."""
    options = {**{label: cards[label] for label in shuffled(cards, query)}, NONE_LABEL: NONE_TEXT}
    return await jev.choose(query, INSTRUCTIONS, options)


async def find_by_idea(db, jev, query):
    """Novel ids for ``query``, best first. Raises JevError / IdeaSearchUnavailable."""
    key = normalize_query(query)
    if not key:
        return SearchOutcome()
    rows = (await db.execute(select(NovelCard.novel_id, NovelCard.card))).all()
    if not rows:
        return SearchOutcome(no_index=True)
    cache_key = (key, await index_version(db))
    hit = cache.get(cache_key)
    if hit is not None:
        return replace(hit, cached=True, calls=0, cost_usd=0.0)

    cards = {label_for(novel_id): text for novel_id, text in rows}
    size = config.IDEA_SEARCH_MAX_OPTIONS
    labels = sorted(cards)
    shards = [labels[i:i + size] for i in range(0, len(labels), size)]
    calls = len(shards) + (1 if len(shards) > 1 else 0)
    if not budget.take(calls):
        raise IdeaSearchUnavailable("Daily idea-search budget is spent")

    gate = asyncio.Semaphore(SHARD_CONCURRENCY)

    async def run(shard):
        async with gate:
            return await ask(jev, query, {label: cards[label] for label in shard})

    answers = await asyncio.gather(*(run(shard) for shard in shards))
    cost = sum(answer.cost_usd for answer in answers)
    if len(answers) == 1:
        probabilities = answers[0].probabilities
    else:
        finalists = []
        for answer in answers:
            finalists += [pair for pair in ranked(answer.probabilities)
                          if pair[0] != NONE_LABEL][:SHARD_WINNERS]
        finalists = [label for label, _ in sorted(finalists, key=lambda pair: -pair[1])[:size]]
        if not finalists:
            return SearchOutcome(uncertain=True, calls=calls, cost_usd=cost)
        final = await ask(jev, query, {label: cards[label] for label in finalists})
        cost += final.cost_usd
        probabilities = final.probabilities

    order = ranked(probabilities)
    top_candidate = next((p for label, p in order if label != NONE_LABEL), 0.0)
    uncertain = probabilities.get(NONE_LABEL, 0.0) >= top_candidate
    ids = tuple(int(label[1:]) for label, _ in order if label != NONE_LABEL)[:RESULT_LIMIT]
    outcome = SearchOutcome(ids, uncertain, calls=calls, cost_usd=cost)
    cache.put(cache_key, outcome)
    logger.info("Idea search: %d cards, %d Jev calls, $%.5f", len(cards), calls, cost)
    return outcome


__all__ = ["JevError", "IdeaSearchUnavailable", "SearchOutcome", "find_by_idea"]
