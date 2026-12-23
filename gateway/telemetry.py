import os

from opentelemetry import trace
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from prometheus_client import Counter, Gauge, Histogram

LAT = (.005, .01, .025, .05, .1, .25, .5, 1, 2, 4, 8, 15, 30, 60)
REQUESTS = Counter("gateway_requests_total", "Finished requests", ["team", "route", "status"])
DURATION = Histogram("gateway_request_seconds", "Whole request time", ["route"], buckets=LAT)
TTFT = Histogram("gateway_first_token_seconds", "Time to first streamed token", ["route"], buckets=LAT)
ATTEMPTS = Counter("gateway_attempts_total", "Provider calls", ["target", "outcome"])
ATTEMPT_TIME = Histogram("gateway_attempt_seconds", "One provider call", ["target"], buckets=LAT)
FAILOVERS = Counter("gateway_failovers_total", "Requests answered by a backup", ["route", "target"])
HEDGES = Counter("gateway_hedges_total", "Backup calls started because the first was slow", ["route"])
RETRIES = Counter("gateway_retries_total", "Providers asked again after a failure", ["route"])
UNCONFIRMED = Counter("gateway_unconfirmed_cost_usd_total", "Highest cost of failed calls that a provider may still bill", ["target"])
PROVIDER_TTFT = Histogram("gateway_provider_first_token_seconds", "From sending a call to its first token", ["target"], buckets=LAT)
SPEED = Histogram("gateway_provider_tokens_per_second", "Speed of one streamed answer after its first token", ["target"],
                  buckets=(2, 5, 10, 20, 30, 50, 75, 100, 150, 250, 400, 800))
QUEUED = Histogram("gateway_queue_seconds", "Waiting in the gateway for a free place at a provider", ["target"], buckets=LAT)
OVERHEAD = Histogram("gateway_overhead_seconds", "Time inside the gateway: the whole request without the providers", ["route"],
                     buckets=(.0005, .001, .002, .003, .005, .01, .02, .05, .1, .25, 1))
SERVING = Gauge("gateway_model_server", "State of an own vLLM server", ["provider", "what"])
ROLLBACKS = Counter("gateway_predictor_rollbacks_total", "Times the trained predictor was taken off a route", ["route"])
REPLAYED = Counter("gateway_idempotency_total", "Requests with an Idempotency-Key", ["result"])
CACHE = Counter("gateway_cache_total", "Cache results (shared = waited for an identical request)", ["route", "result"])
MASKED = Counter("gateway_masked_total", "Personal data items hidden", ["team", "kind"])
FEEDBACK = Counter("gateway_feedback_total", "Votes on answers", ["route", "kind", "target", "vote"])
PLACES = Gauge("gateway_concurrency_limit", "Learned number of calls at once", ["target"])
IN_USE = Gauge("gateway_concurrency_in_use", "Calls running now", ["target"])
REJECTED = Counter("gateway_rejected_total", "Refused before any provider call", ["team", "reason"])
TOKENS = Counter("gateway_tokens_total", "Tokens used", ["team", "target", "kind"])
COST = Counter("gateway_cost_usd_total", "Money spent", ["team", "target"])
OPENED = Counter("gateway_breaker_opened_total", "Times a breaker opened", ["target"])
BREAKER = Gauge("gateway_breaker_state", "0 closed, 1 half open, 2 open", ["target"])
SPENT = Gauge("gateway_budget_spent_usd", "Spent this month", ["team"])
LIMIT = Gauge("gateway_budget_limit_usd", "Monthly limit", ["team"])
REDIS_ERRORS = Counter("gateway_redis_errors_total", "Failed Redis operations", ["op"])


def setup_tracing():
    if os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT"):
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
        provider = TracerProvider(resource=Resource.create({"service.name": "llm-gateway"}))
        provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter()))
        trace.set_tracer_provider(provider)
        return provider


tracer = trace.get_tracer("llm-gateway")
