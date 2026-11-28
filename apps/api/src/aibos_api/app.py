"""Application factory. Run with `uvicorn --factory aibos_api.app:create_app`."""

from fastapi import FastAPI

from aibos_api.core import health
from aibos_api.core.correlation import RequestContextMiddleware
from aibos_api.core.errors import install_error_handlers
from aibos_api.core.logs import configure_logging
from aibos_api.core.settings import Settings, load_settings


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or load_settings()
    configure_logging(settings.log_level)
    # No Swagger/ReDoc/openapi routes: /health is the only route for now. The OpenAPI
    # schema is exported offline from `app.openapi()` (T012).
    app = FastAPI(
        title="AI Business OS API",
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    app.state.settings = settings
    app.add_middleware(RequestContextMiddleware)
    install_error_handlers(app)
    app.include_router(health.router)
    return app
