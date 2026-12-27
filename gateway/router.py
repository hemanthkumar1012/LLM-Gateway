"""Gets one answer from a route's list of targets: fails over on errors, hedges on slowness."""
import asyncio
import logging
import random
import time
from collections import defaultdict, deque

from opentelemetry import trace
from redis.exceptions import RedisError

from . import providers, telemetry as tm
from .limiter import INTERACTIVE, Limiter, Slot
from .providers import Chunk, ProviderError
from .structured import Checker

log = logging.getLogger("gateway")
ANYTHING = Checker()

NOT_A_FAILURE = ("ok", "cancelled", "still_checking", "breaker_open", "busy", "deadline")


class AllFailed(Exception):
    def __init__(self, attempts, spent=(), message="", retry_after=0.0):
        self.attempts, self.spent, self.message, self.retry_after = attempts, spent, message, retry_after


class BadRequest(Exception):
    pass


class LiveStream:
    """A started answer that keeps its place at the provider until it ends."""

    def __init__(self, gen, slot):
        self.gen, self.slot = gen, slot

    def __aiter__(self):
        return self._items()

    async def _items(self):
        try:
            async for chunk in self.gen:
                yield chunk
        finally:
            self.slot.release()

    async def aclose(self):
        self.slot.release()
        await self.gen.aclose()

    def __del__(self):  # the caller can vanish before the first chunk is read
        self.slot.release()


async def _once(answer):
    yield answer


class NoLimit:
    limit = in_use = 0

    def try_enter(self, priority):
        return Slot(None)

    async def enter(self, priority, wait_s):
        return Slot(None)

    def record(self, value=None):
        pass


class Router:
    def __init__(self, client, store, settings):
        self.client, self.store, self.s = client, store, settings
        self.recent = defaultdict(lambda: deque(maxlen=100))  # answer times, per target
        self.allowance = defaultdict(lambda: float(settings.hedge_burst))
        self.retries = defaultdict(lambda: float(settings.retry_burst))
        self.behind = lambda target: False  # a server of our own that reports a long queue
        self.on_open = None  # told when a breaker opens, and whether it had only been testing
        self.on_back = None  # told when a closed line answers again
        self.background = set()
        self.limits = defaultdict(lambda: Limiter(settings) if settings.adaptive_limits else NoLimit())

    # ---- breaker
    async def _acquire(self, target) -> int:
        try:
            return await self.store.breaker_acquire(target.key)
        except RedisError:
            tm.REDIS_ERRORS.labels("breaker").inc()
            return 1  # without shared state, try the target rather than block it

    async def _report(self, target, ok, probe=False, force=0.0):
        try:
            if await self.store.breaker_report(target.key, ok, probe, force):
                tm.OPENED.labels(target.label).inc()
                log.warning("breaker opened for %s", target.id)
                if self.on_open:
                    self._later(self.on_open(target, probe))
            elif ok and probe and self.on_back:
                self._later(self.on_back(target))
        except RedisError:
            tm.REDIS_ERRORS.labels("breaker").inc()

    def _later(self, coro):
        task = asyncio.ensure_future(coro)
        self.background.add(task)
        task.add_done_callback(self.background.discard)

    def _tidy(self):
        """Forget idle workspaces, so memory does not grow with every visitor."""
        if len(self.limits) > 3000:
            for key in [k for k, limit in self.limits.items() if not limit.in_use]:
                del self.limits[key]
            self.recent.clear()
            self.allowance.clear()
            self.retries.clear()

    # ---- hedging
    def hedge_delay(self, target, streaming) -> float:
        """1.5 x the 90th percentile of recent answers: normal requests rarely reach it."""
        times = sorted(self.recent[target.key, streaming])
        if len(times) < 10:
            return self.s.hedge_default_s
        return max(self.s.hedge_min_s, 1.5 * times[int(len(times) * 0.9)])

    def retry_wait(self, times) -> float:
        """Doubles each time. Half of it is chance, so that callers who failed together do not return together."""
        ceiling = min(self.s.retry_max_s, self.s.retry_base_s * 2 ** (times - 1))
        return ceiling * random.uniform(.5, 1)

    # ---- one provider call
    async def _attempt(self, target, probe, rec, req, ctx, streaming, left, slot, checker):
        t0 = time.monotonic()
        span = tm.tracer.start_span(f"chat {target.model}", context=ctx, kind=trace.SpanKind.CLIENT,
                                    attributes={"gen_ai.operation.name": "chat",
                                                "gen_ai.provider.name": target.provider.name,
                                                "gen_ai.request.model": target.model,
                                                "gateway.probe": probe})
        error, outcome, live, sign = None, None, streaming and not checker.json, None
        try:
            if live:
                async with asyncio.timeout(min(left, self.s.first_token_timeout_s)) as clock:
                    gen, sign = await self._open_stream(target, req, checker, clock, min(left, self.s.attempt_timeout_s))
                    result = LiveStream(gen, slot)
            else:
                # JSON can be checked only when it is complete, so a stream of it is sent in one piece.
                async with asyncio.timeout(min(left, self.s.attempt_timeout_s)):
                    result = checker.check(await providers.complete(self.client, target, req))
            outcome = "ok"
        except TimeoutError:
            error = ProviderError("timeout", "no answer in time")
        except ProviderError as e:
            error = e
        finally:
            took = time.monotonic() - t0
            outcome = error.kind if error else outcome
            rec["billing"] = error.billing if error else "billed" if outcome else "possible"
            if outcome:  # None means cancelled, and the caller has already labelled it
                rec.update(outcome=outcome, ms=round(took * 1000))
            else:
                rec["ms"] = round(took * 1000)
            if outcome != "ok":
                span.set_status(trace.StatusCode.ERROR, rec["outcome"])
            span.set_attribute("gateway.outcome", rec["outcome"])
            if outcome == "ok":  # numbers only: spans never hold a prompt, an answer or a provider's error text
                if live:
                    span.set_attribute("gateway.first_token_ms", round((sign - t0) * 1000))
                elif result.tokens_out is not None:
                    span.set_attribute("gen_ai.usage.input_tokens", result.tokens_in or 0)
                    span.set_attribute("gen_ai.usage.output_tokens", result.tokens_out)
            span.end()
            tm.ATTEMPTS.labels(target.label, rec["outcome"]).inc()
            tm.ATTEMPT_TIME.labels(target.label).observe(took)

        if error is None:
            self.recent[target.key, live].append(took)
            # Long answers take longer without any overload, so judge time against size.
            # Starting up counts as 50 tokens. For streams this is the first token alone.
            size = 50 if live else 50 + (result.tokens_out or 0)
            if live:
                tm.PROVIDER_TTFT.labels(target.label).observe(sign - t0)
            self.limits[target.key].record(((sign - t0) if live else took) / size)
            await self._report(target, True, probe)
            return LiveStream(_once(result), slot) if streaming and not live else result
        if error.kind in ("timeout", "network", "rate_limited") or error.kind.startswith("http_5"):
            self.limits[target.key].record(None)
        # A 400 means the provider is healthy: it read the request and said no.
        await self._report(target, error.healthy, probe, min(error.retry_after, 300))
        if error.failover:
            log.info("%s failed: %s %s", target.id, error.kind, error.message)
        raise error

    async def _discard(self, task):
        """Let a call that lost the race end cleanly."""
        try:
            result = await task
            if hasattr(result, "aclose"):
                await result.aclose()
        except (ProviderError, asyncio.CancelledError):
            pass

    # ---- the whole request
    async def run(self, chain, req, route, ctx, streaming, priority=INTERACTIVE, may_hedge=False, checker=ANYTHING,
                  within_s=None, abandoned=None):
        """Returns (target, attempts, result, losers). The result is a Chunk, or for streaming
        an async generator whose first real chunk has already arrived. Losers are pairs of a target
        and its usage: answers that were no use, and calls that were still running when another one
        won (usage None; they may charge for the prompt). within_s shortens the deadline. If the request is
        cancelled, the calls that were still running are added to `abandoned`, in the same form as losers."""
        spent, message, failed, hints = [], "", {}, {}
        attempts, queue, running, busy, again = [], iter(chain), {}, [], []
        began, scope = time.monotonic(), chain[0].scope
        end = began + min(self.s.route_deadline_s, within_s or self.s.route_deadline_s)
        self._tidy()
        if may_hedge:  # every request earns a fraction of a hedge, so hedges stay a small share
            self.allowance[scope] = min(self.s.hedge_burst, self.allowance[scope] + self.s.hedge_ratio)

        if self.s.retry_rounds:
            self.retries[scope] = min(self.s.retry_burst, self.retries[scope] + self.s.retry_ratio)
        calls = 0

        def may_call():
            return not self.s.max_attempts or calls < self.s.max_attempts

        def passed():
            return round((time.monotonic() - began) * 1000)

        async def start_next() -> bool:
            while may_call() and (target := next(queue, None)):
                left = end - time.monotonic()
                if left <= 0:
                    attempts.append({"target": target.id, "outcome": "deadline", "ms": 0, "at": passed()})
                    return False
                rec = {"target": target.id, "outcome": "busy", "ms": 0, "at": passed()}
                attempts.append(rec)
                # A server that is behind is not refused, only asked last.
                slot = None if self.behind(target) else self.limits[target.key].try_enter(priority)
                if slot is None:
                    busy.append(target)
                    tm.ATTEMPTS.labels(target.label, "busy").inc()
                    continue
                if await launch(target, slot, rec, left):
                    return True
            return False

        async def wait_for_place() -> bool:
            """Every target was full or failed. Wait briefly; interactive work goes first."""
            while busy and may_call():
                target, t0 = busy.pop(0), time.monotonic()
                wait = min(self.s.queue_wait_s, end - t0)
                slot = await self.limits[target.key].enter(priority, wait) if wait > 0 else None
                tm.QUEUED.labels(target.label).observe(time.monotonic() - t0)
                if slot is None:
                    return False
                rec = {"target": target.id, "outcome": "cancelled", "ms": 0, "at": passed()}
                attempts.append(rec)
                if await launch(target, slot, rec, end - time.monotonic()):
                    return True
            return False

        async def start_again() -> bool:
            """Every provider has failed. Ask one of them again, the one that is ready first."""
            while again and may_call():
                ready, times, target = again.pop(min(range(len(again)), key=lambda i: again[i][0]))
                now = time.monotonic()
                if ready >= end or self.retries[scope] < 1:
                    return False
                self.retries[scope] -= 1  # taken before the wait, or a thousand waiting requests would all see it free
                await asyncio.sleep(ready - now)
                rec = {"target": target.id, "outcome": "busy", "ms": 0, "at": passed()}
                attempts.append(rec)
                slot = await self.limits[target.key].enter(priority, min(self.s.queue_wait_s, end - time.monotonic()))
                if slot is None:
                    tm.ATTEMPTS.labels(target.label, "busy").inc()
                    continue
                failed[target.id] = times
                if await launch(target, slot, rec, end - time.monotonic()):
                    tm.RETRIES.labels(route).inc()
                    return True
            return False

        async def launch(target, slot, rec, left) -> bool:
            nonlocal calls
            # The place comes first: a recovery probe must not be handed out and then not used.
            started = False
            try:
                permit = await self._acquire(target)
                rec["outcome"] = "cancelled"
                if not permit:
                    rec["outcome"] = "breaker_open"
                    tm.ATTEMPTS.labels(target.label, "breaker_open").inc()
                    return False
                task = asyncio.create_task(
                    self._attempt(target, permit == 2, rec, req, ctx, streaming, left, slot, checker))
                started = True
                calls += 1

                def done(t):  # runs even if the task is cancelled before its first step
                    if t.cancelled() or t.exception() or not isinstance(t.result(), LiveStream):
                        slot.release()
                task.add_done_callback(done)
                running[task] = (target, permit == 2, rec, time.monotonic())
                return True
            finally:
                if not started:
                    slot.release()

        try:
            while True:
                if not running and not await start_next() and not await wait_for_place() and not await start_again():
                    raise AllFailed(attempts, spent, message, min(hints.values(), default=0))
                timeout = None
                if may_hedge and len(running) == 1:
                    target, _, _, t0 = next(iter(running.values()))
                    timeout = max(0, t0 + self.hedge_delay(target, streaming and not checker.json) - time.monotonic())
                done, _ = await asyncio.wait(running, timeout=timeout, return_when=asyncio.FIRST_COMPLETED)
                if not done:  # slower than usual: ask the next target too
                    may_hedge = False
                    if self.allowance[scope] >= 1 and await start_next():
                        self.allowance[scope] -= 1
                        tm.HEDGES.labels(route).inc()
                    continue

                for task in [t for t in running if t in done]:
                    target, _, _, won_t0 = running.pop(task)
                    error = task.exception()
                    if isinstance(error, ProviderError):
                        if not error.failover:
                            raise BadRequest(error.message)
                        message = error.message
                        if error.usage:
                            spent.append((target, error.usage))
                        hints[target.id] = error.retry_after
                        times = failed.get(target.id, 0) + 1
                        if error.repeatable and times <= self.s.retry_rounds:
                            # The hint is when the line opens again. A little later, or the call comes too early.
                            wait = max(self.retry_wait(times), error.retry_after and error.retry_after + random.uniform(.05, .25))
                            again.append((time.monotonic() + wait, times, target))
                        continue
                    if error:
                        raise error
                    losers = spent + self._settle_race(running, won_t0)
                    if target.id != chain[0].id:
                        tm.FAILOVERS.labels(route, target.label).inc()
                    return target, attempts, task.result(), losers
        finally:
            for task, (target, *_) in running.items():  # only on errors, a race that was won leaves this empty
                if abandoned is not None:
                    abandoned.append((target, None))
                task.cancel()
                self._later(self._discard(task))

    def _settle_race(self, running, won_t0):
        losers = []
        for task, (target, probe, rec, t0) in list(running.items()):
            losers.append((target, None))
            rec["ms"] = round((time.monotonic() - t0) * 1000)
            if probe:
                # Let a recovery probe finish. It reports the truth about a provider that is
                # merely slower now; cancelling it would keep the breaker open for ever.
                rec["outcome"] = "still_checking"
            elif t0 < won_t0:
                # Without this, hedging would hide a hanging provider from the breaker, because
                # no call would ever live long enough to time out.
                rec["outcome"] = "overtaken"
                self.limits[target.key].record(None)
                task.cancel()
                self._later(self._report(target, False))
            else:
                task.cancel()
            self._later(self._discard(task))
        running.clear()
        return losers

    async def _open_stream(self, target, req, checker, clock, longest):
        """Wait for the first text. Until then nothing has reached the caller, so switching
        provider is still invisible to them. A tool call is held back until it is complete."""
        gen, sign = providers.stream(self.client, target, req), None
        early, began = [], time.monotonic()
        try:
            async for chunk in gen:
                early.append(chunk)
                if (chunk.text or chunk.pieces) and not sign:
                    sign = time.monotonic()
                    clock.reschedule(asyncio.get_running_loop().time() + longest - (sign - began))
                if chunk.finish:
                    checker.check(chunk)
                if chunk.finish or (chunk.text and not checker.must_call):
                    break
        except BaseException:
            await gen.aclose()
            raise
        sign = sign or time.monotonic()
        return self._rest(target, gen, early, checker, sign), sign

    async def _rest(self, target, gen, early, checker, first):
        made, ended = None, None
        try:
            for chunk in early:
                made = chunk.tokens_out or made
                yield chunk
            async for chunk in gen:
                made = chunk.tokens_out or made
                if chunk.text:
                    ended = time.monotonic()
                yield checker.check(chunk) if chunk.finish else chunk
            if made and made > 1 and ended and ended > first:
                tm.SPEED.labels(target.label).observe((made - 1) / (ended - first))
        except ProviderError as e:
            tm.ATTEMPTS.labels(target.label, "broke_mid_stream").inc()
            await self._report(target, e.healthy)
            raise
        finally:
            await gen.aclose()


__all__ = ["Router", "AllFailed", "BadRequest", "Chunk"]
