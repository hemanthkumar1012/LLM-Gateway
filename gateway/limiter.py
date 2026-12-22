"""Finds out how many calls a provider can take at once, and shares those places by priority.

Works like TCP: go up slowly while things are fine, come down quickly when they are not.
Each gateway copy learns its own share, so no Redis call is needed on this path.
"""
import asyncio
import heapq
import itertools
import statistics

INTERACTIVE, BATCH = 0, 1


class Slot:
    """One place at a provider. Releasing twice is harmless."""

    def __init__(self, limiter):
        self._limiter = limiter

    def release(self):
        limiter, self._limiter = self._limiter, None
        if limiter:
            limiter._leave()


class Limiter:
    def __init__(self, settings):
        s = settings
        self.limit = float(s.limit_start)
        self.low, self.high, self.batch_share = s.limit_min, s.limit_max, s.batch_share
        self.tolerance = s.slowdown_tolerance
        self.in_use = 0
        self.normal = None          # what an unhurried call looks like
        self.samples, self.lost, self.was_full = [], 0, False
        self.waiting, self._seq = [], itertools.count()

    # ---- places
    def _room(self, priority):
        cap = self.limit if priority == INTERACTIVE else max(1, self.limit * self.batch_share)
        return self.in_use < int(cap)

    def try_enter(self, priority):
        if self._room(priority) and not any(p <= priority and not f.done() for p, _, f in self.waiting):
            self.in_use += 1
            return Slot(self)
        self.was_full = True
        return None

    async def enter(self, priority, wait_s):
        if slot := self.try_enter(priority):
            return slot
        future = asyncio.get_running_loop().create_future()
        heapq.heappush(self.waiting, (priority, next(self._seq), future))
        try:
            return await asyncio.wait_for(asyncio.shield(future), wait_s)
        except BaseException as e:
            if future.done() and not future.cancelled():
                slot = future.result()  # granted at the very moment we gave up
                if isinstance(e, TimeoutError):
                    return slot
                slot.release()
            future.cancel()
            if isinstance(e, TimeoutError):
                return None
            raise

    def _leave(self):
        self.in_use -= 1
        self._wake()

    def _wake(self):
        while self.waiting:
            priority, _, future = self.waiting[0]
            if future.done():
                heapq.heappop(self.waiting)
            elif self._room(priority):
                heapq.heappop(self.waiting)
                self.in_use += 1
                future.set_result(Slot(self))
            else:
                return  # interactive is always at the front, so batch cannot jump ahead

    # ---- learning
    def record(self, value=None):
        """value = how long the call took for its size; None = timed out, refused or overtaken."""
        if value is None:
            self.lost += 1
        else:
            self.samples.append(value)
        n = len(self.samples) + self.lost
        if n < max(10, self.limit / 2):
            return
        if self.lost / n > 0.1:
            self.limit = max(self.low, self.limit * 0.7)
        elif self.samples:
            # The median, so that a few slow answers do not look like overload.
            typical = statistics.median(self.samples)
            self.normal = min(self.normal * 1.01, typical) if self.normal else typical
            if typical > self.normal * self.tolerance:
                self.limit = max(self.low, self.limit * 0.8)
            elif self.was_full:  # only grow if the places were really needed
                self.limit = min(self.high, self.limit + max(1, self.limit * 0.05))
        self.samples, self.lost, self.was_full = [], 0, False
        self._wake()
