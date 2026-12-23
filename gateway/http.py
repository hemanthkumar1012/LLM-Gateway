"""The HTTP client for provider calls. This is the hottest path, and aiohttp needs about a third of
the CPU time of httpx here. Everything else keeps using httpx."""
import asyncio
import os
from contextlib import asynccontextmanager

import aiohttp
import orjson


class NetworkProblem(Exception):
    def __init__(self, kind, name, sent=True):
        super().__init__(name)
        self.kind, self.sent = kind, sent


class Reply:
    def __init__(self, response):
        self.status_code, self.headers, self._r = response.status, response.headers, response

    async def read(self):
        return await self._r.read()

    async def lines(self):
        """Lines of an event stream. One line can be long, so aiohttp's own reader does not fit: it has a limit."""
        rest = b""
        async for data in self._r.content.iter_any():
            *whole, rest = (rest + data).split(b"\n")
            for line in whole:
                yield line
        if rest:
            yield rest


class Http:
    def __init__(self, timeout_s):
        # Drop idle connections before servers do (often after 5 s). Otherwise a request can be sent
        # on a connection that is just being closed, and looks like a provider failure.
        self.session = aiohttp.ClientSession(
            connector=aiohttp.TCPConnector(limit=500, keepalive_timeout=4),
            timeout=aiohttp.ClientTimeout(total=None, sock_connect=3, sock_read=timeout_s))
        self.proxy = os.getenv("HTTPS_PROXY") or os.getenv("https_proxy")

    async def close(self):
        await self.session.close()

    @asynccontextmanager
    async def send(self, url, headers, body):
        try:
            async with self.session.post(url, data=orjson.dumps(body), allow_redirects=False,
                                         proxy=self.proxy if url.startswith("https:") else None,
                                         headers={"content-type": "application/json", **headers}) as response:
                yield Reply(response)
        except aiohttp.ConnectionTimeoutError as e:
            raise NetworkProblem("timeout", type(e).__name__, sent=False) from e
        except asyncio.TimeoutError as e:
            raise NetworkProblem("timeout", type(e).__name__) from e
        except aiohttp.ClientConnectorError as e:  # nobody was there, so nothing was sent
            raise NetworkProblem("network", type(e).__name__, sent=False) from e
        except (aiohttp.ClientError, OSError) as e:
            raise NetworkProblem("network", type(e).__name__) from e
