"""Translation limits the admin changes on the web, kept in the system_settings table.

The web (Render) and the translation worker (the home PC) share one database, so a
limit saved here reaches the worker on its next token reservation, with no restart
and no change to the server's environment. Values in app/config.py stay the default
for a database that has none saved.

Only the daily token ceiling lives here. Turning automatic translation on is not a
setting: DeepSeek costs real money, so translation starts only from an admin's click.
"""
from __future__ import annotations

import json

from sqlalchemy import select

from app import config
from app.database import dialect_insert
from app.models import SystemSetting

SETTINGS_KEY = "translation_limits"
MAX_DAILY_TOKENS = 50_000_000


async def daily_token_limit(db) -> int:
    raw = await db.scalar(select(SystemSetting.value).where(SystemSetting.key == SETTINGS_KEY))
    try:
        value = json.loads(raw)["daily_token_limit"] if raw else None
    except (ValueError, KeyError, TypeError):
        value = None
    if type(value) is not int or not 0 <= value <= MAX_DAILY_TOKENS:
        return config.TRANSLATION_DAILY_TOKEN_LIMIT
    return value


async def save_daily_token_limit(db, value: int) -> int:
    if type(value) is not int or not 0 <= value <= MAX_DAILY_TOKENS:
        raise ValueError(f"Hạn mức phải từ 0 đến {MAX_DAILY_TOKENS} token.")
    statement = dialect_insert(SystemSetting).values(key=SETTINGS_KEY, value=json.dumps({"daily_token_limit": value}))
    await db.execute(statement.on_conflict_do_update(index_elements=["key"], set_={"value": statement.excluded.value}))
    await db.commit()
    return value
