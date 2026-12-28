from __future__ import annotations

from urllib.parse import urlsplit

from starlette.responses import PlainTextResponse

_SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}


class LocalOriginGuard:
    """Blocks DNS rebinding (Host), cross-site writes, and cross-site WebSockets (Origin).

    Also enforces ``X-Content-Type-Options: nosniff`` on HTTP responses.
    """

    def __init__(self, app, allowed_hosts: list[str], allowed_origins: list[str]) -> None:
        self.app = app
        self.allowed_hosts = {h.strip().lower() for h in allowed_hosts if h.strip()}
        self.allowed_origins = {o.strip().rstrip("/").lower() for o in allowed_origins if o.strip()}

    async def __call__(self, scope, receive, send):
        if scope["type"] not in ("http", "websocket"):
            return await self.app(scope, receive, send)

        headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope.get("headers", [])}
        host = (headers.get("host") or "").strip()
        origin = headers.get("origin")

        bad_host = True
        if host:
            try:
                parsed_host = (urlsplit(f"//{host}").hostname or "").strip().lower()
                bad_host = parsed_host not in self.allowed_hosts
            except ValueError:
                bad_host = True

        needs_origin_check = scope["type"] == "websocket" or scope.get("method", "GET") not in _SAFE_METHODS
        bad_origin = False
        if needs_origin_check and origin is not None:
            clean_origin = origin.strip().rstrip("/").lower()
            if clean_origin not in self.allowed_origins:
                try:
                    p_orig = urlsplit(origin.strip())
                    bad_origin = not (
                        p_orig.scheme.lower() in ("http", "https")
                        and p_orig.netloc.lower() == host.lower()
                    )
                except ValueError:
                    bad_origin = True

        if bad_host or bad_origin:
            if scope["type"] == "websocket":
                return await send({"type": "websocket.close", "code": 1008})
            return await PlainTextResponse("Forbidden", status_code=403)(scope, receive, send)

        async def send_nosniff(message):
            if message["type"] == "http.response.start":
                hdrs = list(message.get("headers", []))
                if not any(k.lower() == b"x-content-type-options" for k, _ in hdrs):
                    hdrs.append((b"x-content-type-options", b"nosniff"))
                message["headers"] = hdrs
            await send(message)

        await self.app(scope, receive, send_nosniff if scope["type"] == "http" else send)
