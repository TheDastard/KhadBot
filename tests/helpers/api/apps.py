"""
tests/helpers/api/apps.py

``build_app`` builds the dashboard API for a test: ``create_app`` with the report detail and night summary served from
read models projected from the app's own records (``helpers.db.read_models.records_source``), so no test needs
Postgres for them.
"""

from __future__ import annotations

from typing import Any

from fastapi import FastAPI

from helpers.db.read_models import records_source
from khadbot.api import create_app


def build_app(*args: Any, **kwargs: Any) -> FastAPI:
    """``create_app(*args, **kwargs)``, its read source projected from the records it serves."""
    app = create_app(*args, **kwargs)
    ctx = app.state.ctx
    ctx.read_source = records_source(ctx.data, ctx.raw, ctx.findings)
    return app
