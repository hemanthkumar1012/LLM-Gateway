"""Exact-match answer cache. Identical requests that arrive together share one provider call.

Keys and answers are built from the masked text, so no detected personal data reaches Redis.
"""
import asyncio
import hashlib
import json
import time
import uuid


class Cache:
    def __init__(self, store, ttl_s, lock_s):
        self.r, self.unlock_script, self.ttl, self.lock_s = store.r, store._unlock, ttl_s, lock_s

    @staticmethod
    def key(team, route, req):
        # The owner is part of the key: one customer's answers are never shown to another.
        raw = json.dumps([team.owner, route, req], sort_keys=True)
        return f"cache:{{{hashlib.sha256(raw.encode()).hexdigest()}}}"

    async def get(self, key):
        raw = await self.r.get(key)
        return json.loads(raw) if raw else None

    async def join(self, key, wait_s):
        """Returns (answer, lock, waited). With a lock, this caller does the work for the rest."""
        token, end, waited = uuid.uuid4().hex, time.monotonic() + wait_s, False
        while True:
            if hit := await self.get(key):
                return hit, None, waited
            if waited and not await self.r.exists(key + ":lock"):
                # The leader finished without a cacheable answer. Re-check once, then go alone:
                # queueing for the lock again would make every waiter fail one after another.
                return await self.get(key), None, waited
            if not waited and await self.r.set(key + ":lock", token, nx=True, px=int(self.lock_s * 1000)):
                return None, token, False
            if time.monotonic() > end:
                return None, None, waited
            waited = True
            await asyncio.sleep(0.03)

    async def put(self, key, answer):
        await self.r.set(key, json.dumps(answer), ex=self.ttl)

    async def release(self, key, token):
        await self.unlock_script(keys=[key + ":lock"], args=[token])
