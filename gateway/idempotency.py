"""A caller who heard nothing may send the same request again without paying twice, by adding an
Idempotency-Key. This covers the gateway's own bill and its own calls. No gateway can promise that a
provider bills exactly once, so when the end of the first request is unclear, the caller is told."""
import asyncio
import hashlib
import json
import time
import uuid

from redis.exceptions import RedisError

from . import telemetry as tm


class Slip:
    """The claim on one key. It ends once, as done, free (nothing happened) or unknown."""

    def __init__(self, owner, key):
        self.owner, self.key, self.token, self.ended = owner, key, uuid.uuid4().hex, False

    async def end(self, state, answer=None):
        if self.ended:
            return
        self.ended = True
        try:
            await self.owner.script_end(keys=[self.key], args=[self.token, state, json.dumps(answer) if answer else "", self.owner.ttl])
        except RedisError:  # the record stays "running" and turns into "unknown" when its lease ends
            tm.REDIS_ERRORS.labels("idempotency").inc()


class Idempotency:
    def __init__(self, store, ttl_s, lease_s, wait_s):
        self.script_begin, self.script_end = store._idem_begin, store._idem_end
        self.ttl, self.lease_ms, self.wait_s = ttl_s, int(lease_s * 1000), wait_s

    async def begin(self, team, key, payload: bytes):
        """Returns (state, slip or answer). A copy that arrives during the work waits for the first one."""
        # Neither the key nor the payload is stored, and the digest cannot be compared between keys.
        scope = hashlib.sha256(json.dumps([team.owner, team.name, key]).encode()).hexdigest()
        digest = hashlib.sha256(key.encode() + b"\n" + payload).hexdigest()
        slip, end = Slip(self, f"idem:{{{scope}}}"), time.monotonic() + self.wait_s
        while True:
            state, *answer = await self.script_begin(keys=[slip.key], args=[digest, slip.token, self.lease_ms, self.ttl])
            if state == "running" and time.monotonic() < end:
                await asyncio.sleep(.04)
                continue
            tm.REPLAYED.labels(state).inc()
            return state, slip if state == "new" else json.loads(answer[0]) if answer else None
