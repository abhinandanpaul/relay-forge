"""Run Relay Forge as a standalone browser application."""
import argparse
from contextlib import asynccontextmanager
from pathlib import Path
from threading import Thread
import webbrowser

import httpx
import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware

from forge_routes import install_forge_routes
from forge_relay import RelayLink

WEB = Path(__file__).resolve().parent / "forge_web"


def create_forge_app(relay_url=None, *, relay_local=False):
    @asynccontextmanager
    async def lifespan(app):
        async with httpx.AsyncClient(follow_redirects=False, trust_env=False, timeout=35) as client:
            app.state.relay = RelayLink(relay_url, client, local_only=relay_local) if relay_url else None
            yield

    app = FastAPI(title="Relay Forge", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1", "[::1]", "testserver"])

    @app.middleware("http")
    async def same_origin(request: Request, call_next):
        origin = request.headers.get("origin")
        if (origin and origin != str(request.base_url).rstrip("/")) or request.headers.get("sec-fetch-site") in (
            "cross-site", "same-site",
        ):
            return JSONResponse({"detail": "Open Forge directly in your browser."}, status_code=403)
        response = await call_next(request)
        response.headers.update({
            "Content-Security-Policy": (
                "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; "
                "form-action 'none'; base-uri 'none'; frame-ancestors 'none'"
            ),
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
            "Referrer-Policy": "no-referrer",
        })
        return response

    @app.get("/")
    async def index():
        return FileResponse(WEB / "index.html")

    @app.get("/health")
    async def health():
        return {"service": "forge", "status": "ready"}

    install_forge_routes(app)
    app.mount("/assets", StaticFiles(directory=WEB), name="forge-assets")
    return app


class BrowserServer(uvicorn.Server):
    def __init__(self, config, url):
        super().__init__(config)
        self.url = url

    async def startup(self, sockets=None):
        await super().startup(sockets)
        if self.started and self.url:
            Thread(target=webbrowser.open, args=(self.url,), daemon=True).start()


def main():
    parser = argparse.ArgumentParser(description="Start the standalone Relay Forge website.")
    parser.add_argument("--port", default=8765, type=int)
    parser.add_argument("--relay-url", help="Optional origin of a separately running local Relay router.")
    parser.add_argument("--relay-local", action="store_true", help="Ask Relay to use local models only.")
    parser.add_argument("--open-browser", action="store_true")
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error("Port must be between 1 and 65535.")
    app = create_forge_app(args.relay_url, relay_local=args.relay_local)
    config = uvicorn.Config(app, host="127.0.0.1", port=args.port, proxy_headers=False, server_header=False)
    url = f"http://127.0.0.1:{args.port}" if args.open_browser else None
    BrowserServer(config, url).run()


if __name__ == "__main__":
    main()
