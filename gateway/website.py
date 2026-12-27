from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException

# Vercel sends the same list, see vercel.json. tests/test_website.py compares the two.
HEADERS = {
    # Only files of this site may run, and no other site may show it in a frame.
    "content-security-policy": "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data: blob:; "
                               "object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'",
    "strict-transport-security": "max-age=63072000; includeSubDomains",
    "x-content-type-options": "nosniff",
    "x-frame-options": "DENY",
    "referrer-policy": "strict-origin-when-cross-origin",
    "permissions-policy": "camera=(), microphone=(), geolocation=(), payment=(), usb=()",
    "cross-origin-opener-policy": "same-origin",
}


class Website(StaticFiles):
    """Serves the built React app. Unknown paths such as /agent get index.html, and React picks the page."""

    async def get_response(self, path, scope):
        response = await self.find(path, scope)
        response.headers.update(HEADERS)
        return response

    async def find(self, path, scope):
        try:
            return await super().get_response(path, scope)
        except HTTPException as e:
            if e.status_code == 404 and "." not in path.rsplit("/", 1)[-1] and not path.startswith(("v1/", "admin/", "demo/", "api/")):
                return await super().get_response("index.html", scope)
            raise
