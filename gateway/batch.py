"""Sends Redis scripts from many requests together.

A trip to Redis costs far more CPU time in Python than the script itself. While one group is on its
way, new calls wait in a list and leave as the next group. A single call never waits: with nothing
on the way, it leaves at once.
"""
import asyncio
import hashlib

from redis.exceptions import NoScriptError, RedisError

ON_THE_WAY = 4  # groups at the same time, so one slow reply does not hold up everything


class Batch:
    def __init__(self, redis):
        self.r, self.waiting, self.sending, self.tasks = redis, [], 0, set()

    def script(self, text):
        sha = hashlib.sha1(text.encode()).hexdigest()

        async def run(keys, args):
            try:
                return await self.call("EVALSHA", sha, len(keys), *keys, *args)
            except NoScriptError:  # the first use, or Redis was restarted
                return await self.call("EVAL", text, len(keys), *keys, *args)
        return run

    def call(self, *command):
        done = asyncio.get_running_loop().create_future()
        self.waiting.append((command, done))
        if self.sending < ON_THE_WAY:
            self.sending += 1
            task = asyncio.ensure_future(self._send())
            self.tasks.add(task)
            task.add_done_callback(self.tasks.discard)
        return done

    async def _send(self):
        try:
            while self.waiting:
                group, self.waiting = self.waiting[:200], self.waiting[200:]
                try:
                    pipe = self.r.pipeline(transaction=False)
                    for command, _ in group:
                        pipe.execute_command(*command)
                    results = await pipe.execute(raise_on_error=False)
                except Exception as e:
                    # Every caller needs an answer, whatever went wrong here.
                    problem = e if isinstance(e, RedisError) else RedisError(f"{type(e).__name__}: {e}")
                    results = [problem] * len(group)
                for (_, done), result in zip(group, results):
                    if done.done():
                        continue  # the caller has left
                    if isinstance(result, Exception):
                        done.set_exception(result)
                    else:
                        done.set_result(result)
        finally:
            self.sending -= 1
