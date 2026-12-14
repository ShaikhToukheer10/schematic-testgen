"""Small HTTP seam for a later UI. Phase 1 only exposes a health check."""

from __future__ import annotations

from fastapi import FastAPI

from testgen import __version__


def create_app() -> FastAPI:
    app = FastAPI(title="schematic-testgen", version=__version__)

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "version": __version__}

    return app
