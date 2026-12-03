"""Application factory: wires settings, routes, middleware, error handling and monitoring."""

from fastapi import FastAPI

from api.config import ApiSettings
from api.db import Database
from api.errors import register_error_handlers
from api.observability import configure_logging, init_sentry, install_request_middleware
from api.routes import health_router, v1

API_VERSION = "1.0.0"


def create_app(settings: ApiSettings) -> FastAPI:
    configure_logging(settings.log_level)
    init_sentry(settings)
    docs = settings.api_docs_enabled
    app = FastAPI(
        title="GateKeeper API",
        version=API_VERSION,
        docs_url="/docs" if docs else None,
        redoc_url="/redoc" if docs else None,
        openapi_url="/openapi.json" if docs else None,
    )
    app.state.settings = settings
    app.state.database = Database(settings)
    register_error_handlers(app)
    install_request_middleware(app)
    app.include_router(health_router)
    app.include_router(v1)
    return app
