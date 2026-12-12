"""Jev (TypeSafe System One) client: one `choice` question over many options.

Jev does not generate text and has no embeddings. What it does give back is a
probability for every option of a `choice` question, which is enough to rank
candidates in a single cheap call. Its weak spots (vendor-documented): it leans
toward the first option, and accuracy drops as unrelated text grows. Callers
therefore shuffle option order and keep the option list short.
"""
import asyncio
import logging
from dataclasses import dataclass

import httpx

from app import config

logger = logging.getLogger(__name__)
RETRYABLE = {429, 500, 502, 503, 504, 529}
QUESTION = "match"


class JevError(RuntimeError):
    """Jev was unreachable, refused the call, or returned an unusable answer."""


@dataclass(frozen=True)
class JevChoice:
    probabilities: dict
    input_tokens: int
    model: str

    @property
    def cost_usd(self):
        return self.input_tokens * config.JEV_INPUT_USD_PER_MILLION / 1_000_000


class JevClient:
    def __init__(self, api_key=None, base_url=None, model=None, transport=None):
        self.api_key = config.JEV_API_KEY if api_key is None else api_key
        self.base_url = (base_url or config.JEV_BASE_URL).rstrip("/")
        self.model = model or config.JEV_MODEL
        self.transport = transport

    async def choose(self, state, instructions, options):
        """Probability of each option label being the right one.

        ``options`` maps label -> description. Labels are opaque to Jev, so the
        caller keeps its own ids out of the model's sight where it can.
        """
        if not self.api_key:
            raise JevError("Chưa cấu hình JEV_API_KEY.")
        if not options:
            raise ValueError("choose() needs at least one option")
        body = {"model": self.model, "state": state,
                "questions": {QUESTION: {"type": "choice", "instructions": instructions,
                                         "criteria": options}}}
        headers = {"Authorization": f"Bearer {self.api_key}"}
        for attempt in range(3):
            try:
                async with httpx.AsyncClient(timeout=config.JEV_TIMEOUT, transport=self.transport) as client:
                    response = await client.post(f"{self.base_url}/v1/systemone", json=body, headers=headers)
            except httpx.RequestError as exc:
                if attempt == 2:
                    raise JevError("Không kết nối được tới Jev.") from exc
            else:
                if response.status_code == 200:
                    return self.parse(response, options)
                if response.status_code not in RETRYABLE or attempt == 2:
                    # The body of a 4xx can echo the input, so log the status only.
                    raise JevError(f"Jev trả về HTTP {response.status_code}.")
            await asyncio.sleep(0.5 * 2 ** attempt)
        raise JevError("Jev không phản hồi.")  # pragma: no cover

    def parse(self, response, options):
        try:
            data = response.json()
            answer = data["answers"][QUESTION]
            if answer["type"] != "choice":
                raise TypeError("not a choice answer")
            raw = answer.get("probabilities") or {answer["choice"]: 1.0}
            probabilities = {label: float(p) for label, p in raw.items() if label in options}
            usage = data.get("usage") or {}
            tokens = usage.get("input_tokens", 0)
            if not probabilities or any(not 0 <= p <= 1 for p in probabilities.values()) \
                    or type(tokens) is not int:
                raise ValueError("implausible probabilities")
        except (KeyError, TypeError, ValueError, AttributeError) as exc:
            raise JevError("Jev trả về dữ liệu không đúng cấu trúc.") from exc
        return JevChoice(probabilities, tokens, str(data.get("model", "")))
