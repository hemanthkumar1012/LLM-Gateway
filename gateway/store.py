"""Everything shared between gateway replicas lives in Redis and changes only through Lua,
so each check-and-update is one atomic step."""
from datetime import datetime, timezone
from pathlib import Path

from redis.asyncio import Redis

LUA = Path(__file__).parent / "lua"
BUDGET_TTL_S = 40 * 24 * 3600


class Store:
    def __init__(self, redis: Redis, settings):
        self.r, self.s = redis, settings
        for f in LUA.glob("*.lua"):
            setattr(self, "_" + f.stem, redis.register_script(f.read_text()))

    # ---- rate limits
    @staticmethod
    def _buckets(team):
        return [f"rl:{{{team.name}}}:req", f"rl:{{{team.name}}}:tok"]

    async def take(self, team, tokens: int):
        ok, wait_ms, left = await self._bucket_take(
            keys=self._buckets(team), args=[team.rpm, team.tpm, tokens])
        return bool(ok), wait_ms / 1000, left

    async def adjust_tokens(self, team, delta: int):
        if delta:
            await self._bucket_adjust(keys=self._buckets(team)[1:], args=[team.tpm, delta])

    # ---- budgets
    @staticmethod
    def month() -> str:
        return datetime.now(timezone.utc).strftime("%Y-%m")

    @staticmethod
    def _budget(team, month):
        base = f"budget:{{{team.name}}}:{month}"
        return [f"{base}:spent", f"{base}:holds", f"{base}:expiry"]

    async def reserve(self, team, month, request_id, amount, hold_s):
        ok, spent, held = await self._budget_reserve(
            keys=self._budget(team, month),
            args=[team.budget_micro, amount, request_id, int(hold_s * 1000), BUDGET_TTL_S])
        return bool(ok), spent, held

    async def settle(self, team, month, request_id, actual):
        return await self._budget_settle(
            keys=self._budget(team, month), args=[request_id, actual, BUDGET_TTL_S])

    async def has_spending(self, team):
        return await self.r.exists(self._budget(team, self.month())[0])

    async def set_spending(self, team, amount):
        await self.r.set(self._budget(team, self.month())[0], amount, nx=True, ex=BUDGET_TTL_S)

    async def usage(self, team):
        spent, holds, _ = self._budget(team, self.month())
        return int(await self.r.get(spent) or 0), int(await self.r.hget(holds, "_total") or 0)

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
