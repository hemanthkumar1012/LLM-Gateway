"""Gemini 3 signs its tool calls and refuses the next step if the signature is missing. The OpenAI
format has no place for it and most client libraries drop unknown fields, so it is kept here."""
import hashlib


class Signatures:
    def __init__(self, redis):
        self.r = redis

    @staticmethod
    def _key(team, call_id):
        return "signature:" + hashlib.sha256(f"{team.owner}:{call_id}".encode()).hexdigest()

    async def save(self, team, calls):
        for c in calls:
            if c["signature"]:
                await self.r.set(self._key(team, c["id"]), c["signature"], ex=86400)

    async def load(self, team, messages):
        ids = [c["id"] for m in messages for c in m.get("tool_calls") or ()]
        found = await self.r.mget([self._key(team, i) for i in ids]) if ids else []
        return {i: s for i, s in zip(ids, found) if s}
