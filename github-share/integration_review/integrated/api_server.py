"""HTTP entry point for MAINSU portfolio uploads."""
import sys
from pathlib import Path

# The Windows launcher can use pgAdmin as a fallback source of psycopg.
# Resolve application dependencies from MAINSU's virtual environment first.
for entry in tuple(sys.path):
    path = Path(entry)
    if path.name.lower() == 'site-packages' and any(part.lower() == 'pgadmin 4' for part in path.parts):
        sys.path.remove(entry)
        sys.path.append(entry)

from starlette.applications import Starlette

from web_portfolios import routes

from web_interviews import routes as interview_routes
from web_accounts import protect_workspaces, routes as account_routes
from web_admin import routes as admin_routes
from web_notifications import routes as notification_routes
from web_deletions import routes as deletion_routes
from web_content import routes as content_routes
from web_role_requests import routes as role_request_routes
from web_plan import routes as plan_routes
from starlette.responses import JSONResponse
from starlette.routing import Route
from starlette.middleware import Middleware
from starlette.middleware.base import BaseHTTPMiddleware
import web_postgres as pg

for stream in (sys.stdout, sys.stderr):
    if stream is not None and hasattr(stream, "reconfigure") and not stream.isatty():
        stream.reconfigure(encoding="utf-8", errors="backslashreplace")

async def health(request):
    return JSONResponse({"status": "ok", "voice_interviews": True,
                         "storage": "postgresql" if pg.enabled() else "local"})

app = Starlette(
    routes=routes + interview_routes + account_routes + admin_routes + notification_routes + deletion_routes + content_routes + role_request_routes + plan_routes + [Route("/api/health", health)],
    middleware=[Middleware(BaseHTTPMiddleware, dispatch=protect_workspaces)],
)
