from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException


class Website(StaticFiles):
    """Serves the built React app. Unknown paths such as /agent get index.html, and React picks the page."""

    async def get_response(self, path, scope):
        try:
            return await super().get_response(path, scope)
        except HTTPException as e:
            if e.status_code == 404 and "." not in path.rsplit("/", 1)[-1] and not path.startswith(("v1/", "admin/", "demo/", "api/")):
                return await super().get_response("index.html", scope)
            raise
