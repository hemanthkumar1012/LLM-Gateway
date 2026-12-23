"""Watches model servers of our own (vLLM). A cloud provider hides its queue; vLLM reports it, so the
gateway can see that a server is behind before a user has to wait for it.

Names of the metrics: https://docs.vllm.ai/en/latest/usage/metrics/
GPU memory is not among them. It comes from the GPU's own exporter, such as NVIDIA's dcgm-exporter."""
import asyncio
import logging
import re
import time

import httpx

from . import telemetry as tm

log = logging.getLogger("gateway")
LINE = re.compile(r"^(vllm:\w+?)(?:_total)?(?:\{[^}]*\})?\s+([-+.\deE]+|NaN)(?:\s|$)", re.M)


def read(text):
    """Adds up the values of each metric over models and engines. Buckets are skipped."""
    out = {}
    for name, value in LINE.findall(text):
        if not name.endswith("_bucket") and value != "NaN":
            out[name] = out.get(name, 0.0) + float(value)
    return out


def _rate(now, before, part, whole):
    """The share or average since the last look, not since the server started."""
    grown = now.get(whole, 0) - before.get(whole, 0)
    return max(0.0, (now.get(part, 0) - before.get(part, 0)) / grown) if grown > 0 else None


class Watch:
    def __init__(self, targets, client, every_s):
        self.providers = {t.provider.name: t.provider for t in targets if t.provider.type == "vllm"}
        self.client, self.every_s, self.state, self._before = client, every_s, {}, {}

    async def look(self, provider):
        r = await self.client.get(provider.base_url.removesuffix("/v1") + "/metrics", timeout=2)
        r.raise_for_status()
        now, before = read(r.text), self._before.get(provider.name)
        if "vllm:num_requests_waiting" not in now:
            raise ValueError("this address does not show vLLM metrics")
        self._before[provider.name] = now
        row = {"running": now.get("vllm:num_requests_running", 0), "waiting": now["vllm:num_requests_waiting"], "kv_cache": now.get("vllm:kv_cache_usage_perc")}
        if before:
            row["prefix_hits"] = _rate(now, before, "vllm:prefix_cache_hits", "vllm:prefix_cache_queries")
            row["queue_s"] = _rate(now, before, "vllm:request_queue_time_seconds_sum", "vllm:request_queue_time_seconds_count")
        self.state[provider.name] = {**row, "at": time.monotonic()}
        for name, value in row.items():
            if value is not None:
                tm.SERVING.labels(provider.name, name).set(value)

    async def run(self):
        while True:
            for p in self.providers.values():
                try:
                    await self.look(p)
                except (httpx.HTTPError, ValueError) as e:
                    if self.state.pop(p.name, None):
                        log.warning("no metrics from %s: %s", p.name, type(e).__name__)
            await asyncio.sleep(self.every_s)

    def behind(self, target) -> bool:
        """Has this server more waiting requests than its limit? Old numbers and no limit mean no."""
        seen = self.state.get(target.provider.name)
        return bool(target.provider.max_waiting is not None and seen and not target.scope and seen["waiting"] > target.provider.max_waiting
                    and time.monotonic() - seen["at"] < 3 * self.every_s)
