import asyncio
import hmac
import json
import logging
import math
import os
import time
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace
from typing import Literal

import httpx
import orjson
from fastapi import Depends, FastAPI, Header, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response, StreamingResponse
from opentelemetry import propagate, trace
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from pydantic import BaseModel, ConfigDict, Field
from redis.asyncio import Redis
from redis.exceptions import RedisError

from . import config as cfg, telemetry as tm
from .activity import Activity
from .cache import Cache
from .http import Http
from .idempotency import Idempotency
from .learner import KINDS, Learner, kind_of, owner_scores
from .limiter import BATCH, INTERACTIVE
from .local import Watch
from .privacy import Masker, StreamRestorer
from .requests import ChatRequest
from .router import AllFailed, BadRequest, Chunk, Router
from .predictor import Pilot, Predictor, health_of
from .providers import ProviderError
from .releases import Releases
from .signatures import Signatures
from .store import Store
from .structured import BadSchema, Checker
from .website import Website

logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"))
logging.getLogger("httpx").setLevel(logging.WARNING)
log = logging.getLogger("gateway")


class Json(Response):
    """An answer. orjson is several times faster than the standard library."""
    media_type = "application/json"

    def render(self, content):
        return orjson.dumps(content)


class ApiError(Exception):
    def __init__(self, status, code, message, headers=None, **extra):
        self.status, self.headers = status, headers or {}
        self.code = code
        self.body = {"error": {"message": message, "type": code, "code": code, **extra}}


def guess_tokens(text: str) -> int:
    # Bytes, not characters: Telugu or Hindi text uses about 3 bytes and more tokens per character.
    return len(text.encode()) // 3 + 1


def route_label(team, body):
    """Route names in workspaces are typed by users, and metrics need a fixed set of labels."""
    return "workspace" if team.space.id else body.model


class Ledger:
    """Holds money and tokens for one request and gives back the difference exactly once."""

    def __init__(self, store, team, chain, req, hold_s, hedged=False, checked=False):
        self.store, self.team, self.hold_s = store, team, hold_s
        self.id, self.month = uuid.uuid4().hex, store.month()
        self.est_in = sum(guess_tokens(m["content"] + "".join(
            c["function"]["name"] + c["function"]["arguments"] for c in m.get("tool_calls") or ())) + 4 for m in req["messages"])
        if shape := [req[k] for k in ("tools", "response_format") if k in req]:
            self.est_in += guess_tokens(json.dumps(shape))
        self.max_tokens = req["max_tokens"]
        self.est_tokens = self.est_in + self.max_tokens
        costs = sorted((t.cost(self.est_in, req["max_tokens"]) for t in chain), reverse=True)
        # A hedge can pay two providers. If answers are checked, every line may write one that is no use.
        self.est_cost = sum(costs) if checked else sum(costs[:2]) if hedged else costs[0]
        self.active = self.done = False

    async def open(self, fail_open):
        team = self.team
        if self.est_tokens > team.tpm:
            raise ApiError(400, "request_too_large",
                           f"needs up to {self.est_tokens} tokens but the team limit is {team.tpm} per minute")
        try:
            verdict, *numbers = await self.store.open(team, self.month, self.id, self.est_tokens, self.est_cost, self.hold_s)
            if verdict == 0:
                wait, left = numbers[0] / 1000, numbers[1]
                tm.REJECTED.labels(team.label, "rate_limit").inc()
                raise ApiError(429, "rate_limit_exceeded", f"team limit reached, try again in {wait:.1f}s",
                               {"retry-after": str(int(wait) + 1), "x-ratelimit-remaining-requests": str(left)})
            if verdict == 2:
                spent, held = numbers
                tm.REJECTED.labels(team.label, "budget").inc()
                raise ApiError(402, "budget_exceeded", "this request could cross the team's monthly budget",
                               spent_usd=spent / 1e6, held_usd=held / 1e6, limit_usd=team.monthly_budget_usd)
            self.active = True
            return numbers[0]
        except RedisError as e:
            tm.REDIS_ERRORS.labels("limits").inc()
            if fail_open:
                return None
            tm.REJECTED.labels(team.label, "redis_down").inc()
            raise ApiError(503, "limits_unavailable", "cannot check limits right now") from e

    def extra(self, losers):
        """What the other lines cost. Without a count, it had already read the prompt, so assume the prompt is billed."""
        return [(t, t.cost(*((self.est_in, 0) if not usage or usage[0] is None else (usage[0], usage[1] or 0))))
                for t, usage in losers]

    def unconfirmed(self, attempts, chain, losers=()):
        """The most that providers may still bill for calls which failed without a clear answer. The caller does
        not pay this. It is reported, so that a surprise on the provider's invoice can be explained."""
        prices, charged, total = {t.id: t for t in chain}, [t.id for t, _ in losers], 0
        for a in attempts:
            if a.get("billing") == "possible":
                target = prices[a["target"]]
                extra = target.cost(self.est_in, self.max_tokens)
                if target.id in charged:  # its prompt is in the bill already
                    charged.remove(target.id)
                    extra -= target.cost(self.est_in, 0)
                total += extra
                tm.UNCONFIRMED.labels(target.label).inc(extra / 1e6)
        return {"unconfirmed_usd": total / 1e6} if total else {}

    async def close(self, target=None, tokens_in=0, tokens_out=0, losers=()):
        if self.done:
            return
        self.done = True
        cost = target.cost(tokens_in, tokens_out) if target else 0
        if target:
            tm.TOKENS.labels(self.team.label, target.label, "input").inc(tokens_in)
            tm.TOKENS.labels(self.team.label, target.label, "output").inc(tokens_out)
            tm.COST.labels(self.team.label, target.label).inc(cost / 1e6)
        for t, extra in self.extra(losers):
            tm.COST.labels(self.team.label, t.label).inc(extra / 1e6)
            cost += extra
        if not self.active:
            return
        try:
            await self.store.close(self.team, self.month, self.id, self.est_tokens - tokens_in - tokens_out, cost)
        except RedisError:
            tm.REDIS_ERRORS.labels("settle").inc()
            log.error("could not settle request %s: team=%s cost_micro_usd=%s", self.id, self.team.name, cost)


def create_app() -> FastAPI:
    conf = cfg.load(os.getenv("GATEWAY_CONFIG", "config.yaml"))
    s = conf.settings
    admin_key = os.getenv("ADMIN_KEY", "")
    sim_url = os.getenv("SIMULATOR_URL", "") if os.getenv("DEMO_MODE") == "true" else ""
    background: set[asyncio.Task] = set()
    hold_s = s.route_deadline_s + s.attempt_timeout_s * 10  # longer than any request takes
    service = None
    # Workspaces need the simulator, because every new one starts with simulated providers.
    service_wanted = os.getenv("WORKSPACES") == "true"
    if service_wanted:
        from workspaces import alerts, api as console_api, company, design, engineer, google, host, notify, objectives, people, profile, replay, second
        from workspaces.common import Problem, show_problem
        from workspaces.service import Service

    async def line_closed(target, again):
        if not target.scope:
            return
        if not again:  # a failed test of a closed line is no news
            await service.add_event(target.scope, "line_closed", f"{target.id} kept failing, so its line was closed")
        await service.engineer.line_closed(target)

    async def line_back(target):
        if target.scope:
            await service.add_event(target.scope, "line_open", f"{target.id} answers again, so its line was opened")

    @asynccontextmanager
    async def lifespan(app):
        nonlocal service
        tracing = tm.setup_tracing()
        redis = Redis.from_url(os.getenv("REDIS_URL", "redis://localhost:6379"), decode_responses=True,
                               socket_timeout=2, socket_connect_timeout=2)
        http = Http(s.attempt_timeout_s)  # for providers
        async with httpx.AsyncClient(timeout=10) as client:
            app.state.store = Store(redis, s)
            app.state.router = Router(http, app.state.store, s)
            app.state.cache = Cache(app.state.store, s.cache_ttl_s, s.attempt_timeout_s + 5)
            app.state.idempotency = Idempotency(app.state.store, s.idempotency_ttl_s, hold_s, s.route_deadline_s)
            app.state.pilot = Pilot(app.state.store, s, Predictor.load(s.predictor_file)) if s.predictor_file else None
            app.state.learner = Learner(app.state.store, s)
            app.state.signatures = Signatures(redis)
            app.state.activity = Activity(redis)
            app.state.client = client
            app.state.watch = watch = Watch(conf.targets, client, s.local_poll_s)
            app.state.router.behind = watch.behind
            watching = asyncio.ensure_future(watch.run()) if watch.providers else None
            if service_wanted:
                service = Service(app.state.store, client, http, ask, ApiError)
                await service.start()
                app.state.service, app.state.answer, app.state.vote = service, answer, vote
                app.state.router.on_open, app.state.router.on_back = line_closed, line_back
                app.state.releases = service.releases = Releases(app.state.store, service.release_verdict)
            log.info("routes=%s teams=%s providers not set up=%s", list(conf.routes),
                     [t.name for t in conf.teams], conf.skipped)
            yield
            if watching:
                watching.cancel()
            if service:
                await service.stop()
            if left := background | app.state.router.background:
                await asyncio.wait(left, timeout=5)
        await http.close()
        await redis.aclose()
        if tracing:
            tracing.shutdown()

    app = FastAPI(title="LLM Gateway", lifespan=lifespan)

    @app.exception_handler(ApiError)
    async def api_error(_, e: ApiError):
        return JSONResponse(e.body, e.status, headers=e.headers)

    @app.exception_handler(RedisError)
    async def redis_down(_, e):
        tm.REDIS_ERRORS.labels("api").inc()
        return JSONResponse({"error": {"message": "The service is not ready. Try again in a moment."}}, 503)

    @app.exception_handler(RequestValidationError)
    async def invalid(_, e):
        first = e.errors()[0]
        where = ".".join(str(x) for x in first["loc"][1:])
        return JSONResponse({"error": {"message": f"{where}: {first['msg']}",
                                       "type": "invalid_request", "code": "invalid_request"}}, 400)

    async def team_auth(authorization: str = Header("")):
        key = authorization.removeprefix("Bearer ").strip()
        team = conf.team_for(key)
        if not team and service and key.startswith("gw_"):
            team = await service.team_for_key(key)
        if not team:
            raise ApiError(401, "invalid_api_key", "unknown gateway key")
        return team

    def admin_auth(authorization: str = Header("")):
        given = authorization.removeprefix("Bearer ").strip()
        if not admin_key or not hmac.compare_digest(given.encode(), admin_key.encode()):
            raise ApiError(401, "invalid_api_key", "admin key needed")

    def allowed(team):
        return [r for r in team.space.routes if not team.routes or r in team.routes]

    @app.get("/v1/models")
    async def models(team=Depends(team_auth)):
        return {"object": "list", "data": [{"id": r, "object": "model", "owned_by": "gateway"}
                                           for r in allowed(team)]}

    @app.post("/v1/chat/completions")
    async def chat(body: ChatRequest, request: Request, team=Depends(team_auth)):
        if not s.cancel_on_disconnect or "idempotency-key" in request.headers:
            return await answer(body, request, team)
        # A copy of this request may be waiting for the cached answer. It then takes over by itself.
        working, leaving = asyncio.ensure_future(answer(body, request, team)), asyncio.ensure_future(hung_up(request))
        try:
            await asyncio.wait((working, leaving), return_when=asyncio.FIRST_COMPLETED)
            if not working.done():
                working.cancel()
            return await working
        except asyncio.CancelledError:
            if not leaving.done():
                raise
            return Response(status_code=499)  # nobody reads it
        finally:
            working.cancel()
            leaving.cancel()

    async def hung_up(request):
        while (await request.receive())["type"] != "http.disconnect":
            pass

    async def ask(team, body):
        """For the console's own work, such as replays: a request without a network round trip."""
        response = await answer(body, SimpleNamespace(headers={}), team)
        return orjson.loads(response.body)

    async def answer(body, request, team):
        t0 = time.monotonic()
        if body.model not in allowed(team):
            raise ApiError(404, "model_not_found", f"no route '{body.model}'. Available: {allowed(team)}")
        req = body.model_dump(include={"temperature", "top_p"})
        req["messages"] = [{"content": m.content, **m.model_dump(exclude_none=True)} for m in body.messages]
        req.update(body.shape())
        try:
            checker = Checker(req.get("tools"), req.get("tool_choice"), req.get("response_format"))
        except BadSchema as e:
            raise ApiError(400, "invalid_request", str(e))
        req["stop"] = [body.stop] if isinstance(body.stop, str) else body.stop
        req["max_tokens"] = body.max_completion_tokens or body.max_tokens or s.default_max_tokens
        if team.max_tokens:
            req["max_tokens"] = min(req["max_tokens"], team.max_tokens)
        masker = Masker()
        if team.mask_personal_data:
            req["messages"] = masker.hide(req["messages"])
            for kind, n in masker.summary.items():
                tm.MASKED.labels(team.label, kind).inc(n)

        if "idempotency-key" not in request.headers:
            return await cached_or_new(body, request, team, req, masker, checker, t0)
        name = request.headers["idempotency-key"]
        if not 1 <= len(name) <= 255 or not name.isprintable():
            raise ApiError(400, "invalid_request", "Idempotency-Key must have 1 to 255 printable characters")
        try:
            state, slip = await app.state.idempotency.begin(team, name, orjson.dumps(body.model_dump(), option=orjson.OPT_SORT_KEYS))
        except RedisError as e:
            tm.REDIS_ERRORS.labels("idempotency").inc()
            if s.on_redis_failure == "open":
                return await cached_or_new(body, request, team, req, masker, checker, t0)
            raise ApiError(503, "limits_unavailable", "cannot check the Idempotency-Key right now") from e
        if state == "conflict":
            raise ApiError(422, "idempotency_key_reused", "this Idempotency-Key was used for a different request")
        if state == "running":
            raise ApiError(409, "idempotency_in_progress", "the first request with this Idempotency-Key is still running", {"retry-after": "1"})
        if state == "unknown":
            raise ApiError(409, "idempotency_outcome_unknown", "the first request with this Idempotency-Key broke off, and the provider "
                           "may have billed it. To ask again anyway, use a new key.")
        if state == "done":
            return cached_reply(slip, masker, body.stream, checker, {"idempotent-replayed": "true"}, slip["id"])
        try:
            response = await cached_or_new(body, request, team, req, masker, checker, t0, slip)
        except ApiError:
            await slip.end("free")  # the caller knows that there is no answer, and the attempts show what may be billed
            raise
        except BaseException:
            await asyncio.shield(slip.end("unknown"))
            raise
        return response

    async def cached_or_new(body, request, team, req, masker, checker, t0, slip=None):
        # From here on everything, including the cache, sees only the masked text.
        cache, key, lock = app.state.cache, None, None
        if body.model in team.space.cache and "no-cache" not in request.headers.get("cache-control", ""):
            key = cache.key(team, body.model, req)
            try:
                if body.stream:
                    hit = await cache.get(key)
                else:
                    hit, lock, waited = await cache.join(key, s.route_deadline_s)
                    if hit and waited:
                        tm.CACHE.labels(route_label(team, body), "shared").inc()
                tm.CACHE.labels(route_label(team, body), "hit" if hit else "miss").inc()
                if hit:
                    first = team.space.routes[body.model][0]
                    note(team, body, masker, answer=hit["text"], tokens_in=hit["in"], tokens_out=hit["out"],
                         req=req, status="ok", target="cache", ms=since(t0), cost=0, rescued=False,
                         saved=first.cost(hit["in"], hit["out"]), attempts=[])
                    tm.REQUESTS.labels(team.label, route_label(team, body), "ok").inc()
                    tm.DURATION.labels(route_label(team, body)).observe(time.monotonic() - t0)
                    if slip:
                        await slip.end("done", {**hit, "id": uuid.uuid4().hex})
                    return cached_reply(hit, masker, body.stream)
            except RedisError:
                tm.REDIS_ERRORS.labels("cache").inc()
                key = None
        try:
            return await serve(body, request, team, req, masker, key, t0, checker, slip)
        finally:
            if lock:
                try:
                    await asyncio.shield(cache.release(key, lock))
                except RedisError:
                    tm.REDIS_ERRORS.labels("cache").inc()  # the lock expires by itself

    def in_background(job):
        async def run():
            try:
                await job
            except RedisError:
                tm.REDIS_ERRORS.labels("background").inc()
            except Exception:
                log.exception("background work failed")
        task = asyncio.ensure_future(run())
        background.add(task)
        task.add_done_callback(background.discard)

    def since(t0):
        return round((time.monotonic() - t0) * 1000)

    def whole(req):
        """The masked request as the caller could send it again. Very long ones are not kept."""
        kept = {k: req[k] for k in ("messages", "tools", "tool_choice", "response_format", "temperature", "max_tokens") if req.get(k) is not None}
        return kept if len(json.dumps(kept)) < 30000 else None

    def note(team, body, masker, req, answer, tokens_in, tokens_out, **request):
        if team.space.id:
            keep = team.space.keep_text
            service.record(team, route=console_api.INTERNAL if team.quiet else body.model, streamed=body.stream, masked=masker.summary,
                           question=req["messages"][-1]["content"][:4000] if keep else None, answer=answer[:4000] if keep else None,
                           body=whole(req) if keep else None,
                           tokens_in=tokens_in, tokens_out=tokens_out, **request)
            return

        in_background(app.state.activity.add(**request))

    def cached_reply(hit, masker, streaming, checker=None, extra_headers=None, rid=None):
        text = (masker.restore_json if checker and checker.json else masker.restore)(hit["text"])
        calls, rid = open_calls(hit.get("calls") or (), masker), rid or uuid.uuid4().hex
        base = {"id": f"chatcmpl-{rid}", "created": int(time.time()), "model": hit["model"]}
        usage = {"prompt_tokens": hit["in"], "completion_tokens": hit["out"], "total_tokens": hit["in"] + hit["out"]}
        info = {"attempts": [{"target": "cache", "outcome": "ok", "ms": 0}], "cost_usd": 0.0,
                "masked": masker.summary}
        headers = {"x-request-id": rid, "x-gateway-target": hit["model"], **(extra_headers or {"x-gateway-cache": "hit"})}
        finish = hit.get("finish") or "stop"
        if not streaming:
            return JSONResponse({**base, "object": "chat.completion", "usage": usage, "gateway": info, "choices": [
                {"index": 0, "finish_reason": finish, "message": {
                    "role": "assistant", "content": text if text or not calls else None, **({"tool_calls": calls} if calls else {})}}]},
                headers=headers)

        async def events():
            parts = {"tool_calls": [{"index": i, **c} for i, c in enumerate(calls)]} if calls else {}
            for choices, extra in (([{"index": 0, "delta": {"role": "assistant", "content": text, **parts},
                                      "finish_reason": None}], {}),
                                   ([{"index": 0, "delta": {}, "finish_reason": finish}], {}),
                                   ([], {"usage": usage, "gateway": info})):
                yield "data: " + json.dumps({**base, "object": "chat.completion.chunk",
                                             "choices": choices, **extra}) + "\n\n"
            yield "data: [DONE]\n\n"
        return StreamingResponse(events(), media_type="text/event-stream", headers=headers)

    def open_calls(calls, masker):
        """Tool calls in the OpenAI format, with the personal data put back."""
        return [{"id": c["id"], "type": "function", "function": {
            "name": c["name"], "arguments": masker.restore_json(c["arguments"])}} for c in calls]

    async def remember(key, target, result, text, tin, tout):
        if key and result.finish == "stop" and text:
            try:
                await app.state.cache.put(key, {"text": text, "model": target.id, "in": tin, "out": tout})
            except RedisError:
                tm.REDIS_ERRORS.labels("cache").inc()

    async def serve(body, request, team, req, masker, key, t0, checker, slip):
        chain = team.space.routes[body.model]
        hedge = body.model in team.space.hedge
        release, arm = team.space.releases.get(body.model), None
        try:
            if release and not await app.state.releases.stopped(release.id):
                arm = app.state.releases.pick(release, body.user)
                chain = app.state.releases.chain(release, arm, chain)
                key = None if arm == "new" else key  # an answer on trial is not given to others
            if signatures := await app.state.signatures.load(team, req["messages"]):
                req["signatures"] = signatures
        except RedisError:
            tm.REDIS_ERRORS.labels("release").inc()
        ledger = Ledger(app.state.store, team, chain, req, hold_s, hedge, checker.needed)
        span = tm.tracer.start_span("gateway.chat", context=propagate.extract(dict(request.headers)),
                                    kind=trace.SpanKind.SERVER,
                                    attributes={"gateway.team": team.name, "gateway.route": body.model})
        ctx = trace.set_span_in_context(span)
        # A caller may lower its own priority, never raise it.
        batch = team.batch or request.headers.get("x-gateway-priority") == "batch"
        learning = body.model in team.space.learn
        if learning:
            kind = kind_of(req["messages"], request.headers.get("x-gateway-task", ""))
            chain = await app.state.learner.order(team, body.model, kind, chain, ledger.est_in, req["max_tokens"])
            span.set_attribute("gateway.kind", kind)
        pilot, seat, seat_note = app.state.pilot, None, None
        if pilot and not team.space.id and pilot.covers(body.model):
            try:
                chain, seat, seat_note = await pilot.choose(body.model, req, chain, ledger.est_in, body.user, await health_of(app.state.store, chain))
            except RedisError:
                tm.REDIS_ERRORS.labels("predict").inc()
            key = None if seat == "new" else key

        def finish(status, target=None, attempts=(), tokens=(0, 0), losers=(), text=""):
            cost, saved = sum(x for _, x in ledger.extra(losers)), 0
            if target:
                cost += target.cost(*tokens)
                saved = max(0, team.space.routes[body.model][0].cost(*tokens) - cost)
            note(team, body, masker, req=req, answer=text,
                 tokens_in=tokens[0], tokens_out=tokens[1], status=status, target=target.id if target else None, ms=since(t0), cost=cost, saved=saved,
                 rescued=any(a["outcome"] != "ok" for a in attempts),
                 attempts=[(a["target"], a["outcome"], a["ms"], a["at"]) for a in attempts])
            tm.REQUESTS.labels(team.label, route_label(team, body), status).inc()
            tm.DURATION.labels(route_label(team, body)).observe(time.monotonic() - t0)
            if arm:
                in_background(app.state.releases.record(release, arm, status, attempts, cost))
            if seat:
                in_background(pilot.finished(body.model, seat, status, attempts, cost))
            span.set_attribute("gateway.status", status)
            span.end()

        within, abandoned = request.headers.get("x-gateway-timeout-ms"), []
        try:
            if within is not None and not (within.isascii() and within.isdigit() and int(within)):
                raise ApiError(400, "invalid_request", "x-gateway-timeout-ms must be a whole number above 0")
            left = await ledger.open(s.on_redis_failure == "open")
            target, attempts, result, losers = await app.state.router.run(
                chain, req, route_label(team, body), ctx, body.stream, BATCH if batch else INTERACTIVE, hedge, checker,
                int(within) / 1000 if within else None, abandoned)
        except ApiError as e:
            finish(e.code)
            raise
        except BadRequest as e:
            await ledger.close()
            finish("bad_request")
            raise ApiError(400, "provider_rejected_request", str(e))
        except AllFailed as e:
            await ledger.close(losers=e.spent)
            unconfirmed = ledger.unconfirmed(e.attempts, chain)
            if all(a["outcome"] in ("busy", "breaker_open") for a in e.attempts) and \
                    any(a["outcome"] == "busy" for a in e.attempts):
                tm.REJECTED.labels(team.label, "overloaded").inc()
                finish("overloaded", attempts=e.attempts)
                raise ApiError(503, "overloaded", "all providers are full, try again shortly",
                               {"retry-after": "1"}, attempts=e.attempts)
            outcomes = {a["outcome"] for a in e.attempts} - {"busy", "breaker_open"}
            if outcomes == {"refused_request"}:
                finish("bad_request", attempts=e.attempts)
                raise ApiError(400, "provider_rejected_request", e.message, attempts=e.attempts, **unconfirmed)
            if "broken_output" in outcomes:
                finish("broken_output", attempts=e.attempts, losers=e.spent)
                raise ApiError(502, "broken_output", f"no provider wrote an answer that fits. Last problem: {e.message}",
                               attempts=e.attempts, **unconfirmed)
            finish("all_failed", attempts=e.attempts)
            raise ApiError(503, "all_providers_failed", "no provider could answer",
                           {"retry-after": str(max(int(s.breaker_open_s) or 1, math.ceil(min(e.retry_after, 300))))}, attempts=e.attempts, **unconfirmed)
        except asyncio.CancelledError:  # the caller hung up; the providers have read the prompt by now
            await asyncio.shield(ledger.close(losers=abandoned))
            finish("client_left", losers=abandoned)
            raise
        except BaseException:
            await asyncio.shield(ledger.close())
            finish("internal_error")
            raise

        # What the providers took: until the winner answered, with every failed try and wait before it.
        outside = max(a["at"] + a["ms"] for a in attempts if a["outcome"] == "ok") / 1000

        def note_overhead():
            tm.OVERHEAD.labels(route_label(team, body)).observe(max(0, time.monotonic() - t0 - outside))
        base = {"id": f"chatcmpl-{ledger.id}", "created": int(time.time()), "model": target.id}
        headers = {"x-request-id": ledger.id, "x-gateway-target": target.id,
                   "x-gateway-attempts": str(len(attempts)),
                   "x-gateway-path": ", ".join(f"{a['target']}={a['outcome']}" for a in attempts)}
        if key:
            headers["x-gateway-cache"] = "miss"
        if learning:
            headers["x-gateway-task"] = kind
            await app.state.learner.remember(ledger.id, team, body.model, kind, target)
        if arm:
            headers["x-gateway-release"] = arm
            in_background(app.state.releases.remember(ledger.id, team, release, arm))
        if seat_note:
            await pilot.remember(ledger.id, team, body.model, seat, seat_note, target)
        if seat:
            headers["x-gateway-predictor"] = seat
        if left is not None:
            headers["x-ratelimit-remaining-requests"] = str(left)

        def usage_of(c: Chunk, text):
            tin = c.tokens_in if c.tokens_in is not None else ledger.est_in
            tout = c.tokens_out if c.tokens_out is not None else (guess_tokens(text) if text else 0)
            return tin, tout

        def cost_usd(tin, tout):
            return (target.cost(tin, tout) + sum(x for _, x in ledger.extra(losers))) / 1e6

        def show_calls(calls):
            in_background(app.state.signatures.save(team, calls))
            return open_calls(calls, masker)

        async def keep(c, text, calls, tin, tout):
            if slip:
                await slip.end("done", {"id": ledger.id, "text": text, "model": target.id, "in": tin, "out": tout, "finish": c.finish,
                                        "calls": [{k: x[k] for k in ("id", "name", "arguments")} for x in calls]})

        def as_text(calls):
            return "".join(f"{c['name']}({c['arguments']})\n" for c in calls)

        restored = masker.restore_json if checker.json else masker.restore
        if not body.stream:
            written = result.text + as_text(result.tool_calls)
            tin, tout = usage_of(result, written)
            await asyncio.shield(ledger.close(target, tin, tout, losers))
            await keep(result, result.text, result.tool_calls, tin, tout)
            await remember(key, target, result, result.text, tin, tout)
            finish("ok", target, attempts, (tin, tout), losers, written)
            note_overhead()
            return Json({**base, "object": "chat.completion",
                                 "choices": [{"index": 0, "finish_reason": result.finish, "message": {
                                     "role": "assistant", "content": restored(result.text) if result.text or not result.tool_calls else None,
                                     **({"tool_calls": show_calls(result.tool_calls)} if result.tool_calls else {})}}],
                                 "usage": {"prompt_tokens": tin, "completion_tokens": tout,
                                           "total_tokens": tin + tout},
                                 "gateway": {"attempts": attempts, "cost_usd": cost_usd(tin, tout),
                                             "masked": masker.summary, **ledger.unconfirmed(attempts, chain, losers)}},
                                headers=headers)

        async def events():
            total, text, status, restorer, plain, calls = Chunk(), [], "client_left", StreamRestorer(masker), [], []

            def sse(delta, finish_reason=None, **extra):
                return "data: " + json.dumps({**base, "object": "chat.completion.chunk", "choices": [
                    {"index": 0, "delta": delta, "finish_reason": finish_reason}], **extra}) + "\n\n"
            try:
                yield sse({"role": "assistant"}, gateway={"attempts": attempts, "masked": masker.summary})
                async for c in result:
                    total.tokens_in = c.tokens_in if c.tokens_in is not None else total.tokens_in
                    total.tokens_out = c.tokens_out if c.tokens_out is not None else total.tokens_out
                    total.finish = c.finish or total.finish
                    if c.text:
                        if not text:
                            tm.TTFT.labels(route_label(team, body)).observe(time.monotonic() - t0)
                            note_overhead()
                        text.append(c.text)
                        plain.append(c.text)
                        if ready := restorer.feed(c.text):
                            yield sse({"content": ready})
                    if c.tool_calls:
                        if rest := restorer.flush():
                            yield sse({"content": rest})
                        text.append(as_text(c.tool_calls))
                        calls += c.tool_calls
                        yield sse({"tool_calls": [{"index": i, **call} for i, call in enumerate(show_calls(c.tool_calls))]})
                if rest := restorer.flush():
                    yield sse({"content": rest})
                status = "ok"
                tin, tout = usage_of(total, "".join(text))
                await keep(total, "".join(plain), calls, tin, tout)
                await remember(key, target, total, "".join(text), tin, tout)
                yield sse({}, total.finish)
                yield "data: " + json.dumps({**base, "object": "chat.completion.chunk", "choices": [],
                                             "usage": {"prompt_tokens": tin, "completion_tokens": tout,
                                                       "total_tokens": tin + tout},
                                             "gateway": {"cost_usd": cost_usd(tin, tout),
                                                         **ledger.unconfirmed(attempts, chain, losers)}}) + "\n\n"
                yield "data: [DONE]\n\n"
            except ProviderError as e:
                # Text has already reached the caller. Another model would start a different
                # answer, so say it broke and let the caller decide.
                status = "broke_mid_stream"
                if rest := restorer.flush():
                    yield sse({"content": rest})
                yield "data: " + json.dumps({"error": {"type": "stream_interrupted", "code": e.kind,
                                                       "message": "the provider stopped part-way"}}) + "\n\n"
            finally:
                # On a client disconnect this block is being cancelled, so the bookkeeping
                # runs as its own task.
                tin, tout = usage_of(total, "".join(text))
                for job in (ledger.close(target, tin, tout, losers), result.aclose()):
                    in_background(job)
                if slip:  # the caller has part of an answer, or none that it could read to the end
                    in_background(slip.end("unknown"))
                finish(status, target, attempts, (tin, tout), losers, "".join(text))

        return StreamingResponse(events(), media_type="text/event-stream",
                                 headers={**headers, "cache-control": "no-cache", "x-accel-buffering": "no"})

    async def vote(request_id, team, good):
        """The route's learning and a running release can both use the vote."""
        learned = await app.state.learner.feedback(request_id, team, good)
        compared = bool(team.space.releases) and await app.state.releases.vote(request_id, team, good)
        predicted = bool(app.state.pilot) and await app.state.pilot.vote(request_id, team, good)
        return learned or compared or predicted

    class Feedback(BaseModel):
        model_config = ConfigDict(extra="forbid")
        id: str = Field(max_length=80)
        good: bool

    @app.post("/v1/feedback")
    async def feedback(body: Feedback, team=Depends(team_auth)):
        try:
            if not await vote(body.id.removeprefix("chatcmpl-"), team, body.good):
                raise ApiError(404, "not_found", "no answer with this id is waiting for feedback")
        except RedisError:
            raise ApiError(503, "limits_unavailable", "cannot save feedback right now")
        return {"saved": True}

    @app.get("/admin/learned", dependencies=[Depends(admin_auth)])
    async def learned():
        rows = []
        try:
            for team in conf.teams:
                for route in s.learn_routes:
                    if route in conf.routes:
                        rows += await owner_scores(app.state.learner, team.owner, route, conf.routes[route], KINDS)
        except RedisError:
            raise ApiError(503, "limits_unavailable", "Redis is not reachable")
        return rows

    async def snapshot():
        store = app.state.store
        targets = [{"id": t.id, "breaker": await store.breaker_state(t.key),
                    "limit": int(app.state.router.limits[t.key].limit),
                    "in_use": app.state.router.limits[t.key].in_use} for t in conf.targets]
        teams = []
        for t in conf.teams:
            spent, held = await store.usage(t)
            teams.append({"name": t.name, "spent_usd": spent / 1e6, "held_usd": held / 1e6,
                          "limit_usd": t.monthly_budget_usd, "rpm": t.rpm, "tpm": t.tpm})
        return {"targets": targets, "teams": teams,
                "routes": {r: [t.id for t in c] for r, c in conf.routes.items()}, "demo": bool(sim_url),
                "learn_routes": [r for r in s.learn_routes if r in conf.routes]}

    @app.get("/admin/predictor", dependencies=[Depends(admin_auth)])
    async def predictor_state():
        if not app.state.pilot:
            raise ApiError(404, "no_predictor", "no predictor_file is set")
        return await app.state.pilot.state()

    @app.get("/admin/status", dependencies=[Depends(admin_auth)])
    async def status():
        try:
            return await snapshot()
        except RedisError:
            raise ApiError(503, "limits_unavailable", "Redis is not reachable")

    @app.get("/admin/activity", dependencies=[Depends(admin_auth)])
    async def activity(minutes: int = Query(5, ge=1, le=60), step: int = Query(10, ge=5, le=300)):
        try:
            return await app.state.activity.summary(minutes, step)
        except RedisError:
            raise ApiError(503, "limits_unavailable", "Redis is not reachable")

    if sim_url:  # failure switches exist only in demo mode
        class SimMode(BaseModel):
            model_config = ConfigDict(extra="forbid")
            mode: Literal["ok", "slow", "error", "hang", "ratelimit", "cut"]

        @app.get("/admin/simulator", dependencies=[Depends(admin_auth)])
        async def sim_state():
            return (await app.state.client.get(f"{sim_url}/control")).json()

        @app.post("/admin/simulator/{name}", dependencies=[Depends(admin_auth)])
        async def sim_set(name: Literal["alpha", "beta", "gamma"], body: SimMode):
            r = await app.state.client.post(f"{sim_url}/{name}/control", json=body.model_dump())
            return JSONResponse(r.json(), r.status_code)

    @app.get("/metrics")
    async def metrics():
        try:
            snap = await snapshot()
            for t in snap["targets"]:
                tm.BREAKER.labels(t["id"]).set({"closed": 0, "half_open": 1, "open": 2}[t["breaker"]])
                tm.PLACES.labels(t["id"]).set(t["limit"])
                tm.IN_USE.labels(t["id"]).set(t["in_use"])
            for t in snap["teams"]:
                tm.SPENT.labels(t["name"]).set(t["spent_usd"])
                tm.LIMIT.labels(t["name"]).set(t["limit_usd"])
        except RedisError:
            tm.REDIS_ERRORS.labels("metrics").inc()
        return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)

    @app.get("/healthz")
    async def healthz():
        return {"ok": True}

    @app.get("/readyz")
    async def readyz():
        try:
            await app.state.store.r.ping()
        except RedisError:
            raise ApiError(503, "not_ready", "Redis is not reachable")
        return {"ok": True}

    if service_wanted:
        for part in (people, company, second, host, notify, profile, google, console_api, replay, engineer, alerts, design, objectives):
            app.include_router(part.router)
        app.include_router(company.hosts)
        app.add_exception_handler(Problem, show_problem)

    if os.getenv("AGENT_DEMO") == "true":  # optional, needs requirements-agent.txt
        from agent.api import router as agent_router
        app.include_router(agent_router)

    website = Path(__file__).parent.parent / "web" / "dist"
    if website.is_dir():
        app.mount("/", Website(directory=website, html=True), name="website")

    return app
