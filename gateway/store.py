"""Everything shared between gateway replicas lives in Redis and changes only through Lua,
so each check-and-update is one atomic step."""
import uuid
from datetime import datetime, timezone
from pathlib import Path

from redis.asyncio import Redis

from .batch import Batch

LUA = Path(__file__).parent / "lua"
BUDGET_TTL_S = 40 * 24 * 3600
VERSION_TTL_S = 24 * 3600


class Store:
    def __init__(self, redis: Redis, settings):
        self.r, self.s, self.batch = redis, settings, Batch(redis)
        for f in LUA.glob("*.lua"):
            setattr(self, "_" + f.stem, self.batch.script(f.read_text()))

    # ---- rate limits and budgets
    @staticmethod
    def _buckets(team):
        return [f"rl:{{{team.name}}}:req", f"rl:{{{team.name}}}:tok"]

    @staticmethod
    def month() -> str:
        return datetime.now(timezone.utc).strftime("%Y-%m")

    @staticmethod
    def _budget(team, month):
        base = f"budget:{{{team.name}}}:{month}"
        return [f"{base}:spent", f"{base}:holds", f"{base}:expiry"]

    async def open(self, team, month, request_id, tokens, amount, hold_s):
        """Charges the rate limit and holds the worst-case cost. Returns (verdict, two numbers), see open.lua."""
        return await self._open(keys=self._buckets(team) + self._budget(team, month), args=[
            team.rpm, team.tpm, tokens, team.budget_micro, amount, request_id, int(hold_s * 1000), BUDGET_TTL_S])

    async def close(self, team, month, request_id, tokens_back, actual):
        return await self._close(keys=self._buckets(team)[1:] + self._budget(team, month),
                                 args=[team.tpm, tokens_back, request_id, actual, BUDGET_TTL_S])

    async def has_spending(self, team):
        return await self.r.exists(self._budget(team, self.month())[0])

    async def set_spending(self, team, amount):
        await self.r.set(self._budget(team, self.month())[0], amount, nx=True, ex=BUDGET_TTL_S)

    async def usage(self, team):
        spent, holds, _ = self._budget(team, self.month())
        return int(await self.r.get(spent) or 0), int(await self.r.hget(holds, "_total") or 0)

    # ---- the version of a workspace's settings, so that all gateway copies notice a change
    async def settings_version(self, workspace_id):
        """Never empty. If Redis lost its data there is a new version, and everything is read again."""
        key = f"settings:{workspace_id}"
        return await self.r.get(key) or await self._new_version(key, nx=True) or await self.r.get(key)

    async def settings_changed(self, workspace_id):
        await self._new_version(f"settings:{workspace_id}")

    async def _new_version(self, key, nx=False):
        version = uuid.uuid4().hex
        return version if await self.r.set(key, version, nx=nx, ex=VERSION_TTL_S) else None

    # ---- circuit breaker
    async def breaker_acquire(self, target_id) -> int:
        if not self.s.breaker_enabled:
            return 1
        return await self._breaker_acquire(
            keys=[f"cb:{target_id}"], args=[int(self.s.attempt_timeout_s * 1000) + 1000])

    async def breaker_report(self, target_id, ok, probe=False, force_open_s=0.0) -> bool:
        if not self.s.breaker_enabled:
            return False
        s = self.s
        return bool(await self._breaker_report(keys=[f"cb:{target_id}"], args=[
            int(ok), int(probe), s.breaker_window_calls, s.breaker_min_failures,
            s.breaker_failure_rate, int(s.breaker_open_s * 1000),
            int(force_open_s * 1000)]))

    async def breaker_reset(self, target_id):
        await self.r.delete(f"cb:{target_id}")

    async def breaker_state(self, target_id) -> str:
        until = await self.r.hget(f"cb:{target_id}", "open_until")
        if not until:
            return "closed"
        sec, micro = await self.r.time()
        return "open" if sec * 1000 + micro // 1000 < int(until) else "half_open"
