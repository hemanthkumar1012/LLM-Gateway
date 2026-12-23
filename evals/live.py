"""Real calls to real providers. Everything here exists to say no: no price, no budget, no key, no call."""
import asyncio
import math
import os
import time
from datetime import date, datetime, timezone
from urllib.parse import urlsplit

import yaml

from gateway import providers
from gateway.config import Provider, Target
from gateway.http import Http
from gateway.providers import ProviderError

from . import runs
from .collect import collect, worst_case

MAX_PRICE_AGE_DAYS = 30


class Refused(ValueError):
    pass


def today() -> date:
    return datetime.now(timezone.utc).date()


def _model(m):
    name = f"{m.get('name')}/{m.get('model')}"

    def no(why):
        raise Refused(f"{name}: {why}")
    if m.get("type") not in providers.ADAPTERS or not m.get("model") or not m.get("name"):
        no("needs a name, a model and a type that the gateway knows")
    url = urlsplit(m.get("base_url") or "")
    if url.scheme != "https" and url.hostname not in ("localhost", "127.0.0.1"):
        no("base_url must use https")
    for field in ("input_per_m", "output_per_m"):
        price = m.get(field)
        if isinstance(price, bool) or not isinstance(price, (int, float)) or not math.isfinite(price) or price < 0:
            no(f"{field} must be the price in USD for 1M tokens")
        if price == 0 and m.get("free") is not True:
            no(f"{field} is 0; write free: true if it really costs nothing")
    if not str(m.get("price_source") or "").startswith("https://"):
        no("price_source must be the address of the provider's price page")
    try:
        checked = date.fromisoformat(str(m.get("price_checked")))
    except ValueError:
        no("price_checked must be the day on which you compared the price with that page")
    if not 0 <= (today() - checked).days <= MAX_PRICE_AGE_DAYS:
        no(f"price_checked is older than {MAX_PRICE_AGE_DAYS} days, or in the future")
    key = os.getenv(m["api_key_env"], "") if m.get("api_key_env") else ""
    if m.get("api_key_env") and not key:
        no(f"{m['api_key_env']} is not set")
    return Target(Provider(m["name"], m["type"], m["base_url"].rstrip("/"), key, m.get("max_tokens_field", "max_tokens")),
                  m["model"], m["input_per_m"], m["output_per_m"])


def load_models(path, allowed):
    """The strongest model comes first in the file. Only models that are also named by hand are used."""
    with open(path) as f:
        listed = {f"{m.get('name')}/{m.get('model')}": m for m in (yaml.safe_load(f) or {}).get("models", ())}
    if not allowed:
        raise Refused("name the models with --allow")
    if unknown := [a for a in allowed if a not in listed]:
        raise Refused(f"not in {path}: {', '.join(unknown)}")
    return [_model(m) for name, m in listed.items() if name in allowed]


def plan(tasks, models, thinking=0) -> int:
    """The highest possible bill, in micro-dollars."""
    return sum(worst_case(t, m, thinking) for t in tasks for m in models)


class Live:
    def __init__(self, timeout_s):
        self.http, self.timeout_s = Http(timeout_s), timeout_s

    async def call(self, target, request):
        began = time.monotonic()
        try:
            async with asyncio.timeout(self.timeout_s):
                chunk = await providers.complete(self.http, target, request)
        except TimeoutError:
            raise ProviderError("timeout", "no answer in time") from None
        return chunk, round((time.monotonic() - began) * 1000)


async def run(path, data, tasks, models, *, seed, max_usd, max_requests, concurrency, timeout_s, retries=0, thinking=0):
    log = runs.Log.open(path, {**runs.header(data, tasks, models, "live", seed), "thinking": thinking})
    backend = Live(timeout_s)
    try:
        return await collect(log, tasks, models, backend, max_usd=max_usd, max_requests=max_requests,
                             concurrency=concurrency, retries=retries, thinking=thinking)
    finally:
        await backend.http.close()
        log.close()
