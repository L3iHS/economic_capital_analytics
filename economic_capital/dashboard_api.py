"""Serve the dashboard's sensitivity calculation with market discount factors."""
import json
import logging
from math import isfinite
import os
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import FastAPI, HTTPException

from .cashflows.records import as_date
from .valuation.market_curves import MarketDataError, MarketSnapshotUnavailable, load_market_snapshot
from .valuation.sensitivity import analyse_market


DEFAULT_REFERENCE = Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "reference_ann.json"
LOGGER = logging.getLogger(__name__)


def create_app() -> FastAPI:
    reference_path = Path(os.environ.get("ECON_CAP_DEAL_REFERENCE", str(DEFAULT_REFERENCE)))
    reference = json.loads(reference_path.read_text(encoding="utf-8"))
    report = as_date(reference["record"]["report_dttm"])
    base_url = os.environ.get("ECON_CAP_CURVE_API_URL", "http://127.0.0.1:8000")
    url = urlsplit(base_url)
    if url.scheme not in ("http", "https") or not url.hostname or url.query or url.fragment:
        raise ValueError("ECON_CAP_CURVE_API_URL must be an HTTP(S) base URL")
    timeout = float(os.environ.get("ECON_CAP_CURVE_TIMEOUT_SECONDS", "390"))
    if not isfinite(timeout) or timeout <= 0:
        raise ValueError("ECON_CAP_CURVE_TIMEOUT_SECONDS must be finite and positive")

    app = FastAPI(title="Economic Capital Dashboard API")

    @app.get("/api/deals/sensitivity/moex")
    def market_sensitivity():
        if (reference["record"].get("currency_id") or "RUB").upper() != "RUB":
            raise HTTPException(422, detail={"message": "Кривые MOEX доступны для сделок в RUB."})
        try:
            snapshot = load_market_snapshot(base_url, report, timeout=timeout)
        except MarketSnapshotUnavailable as error:
            raise HTTPException(404, detail={"message": str(error), "code": "market_snapshot_missing"}) from error
        except MarketDataError as error:
            LOGGER.warning("MOEX snapshot for %s: %s", report, error)
            raise HTTPException(error.status, detail={"message": str(error)}) from error
        try:
            return analyse_market(reference, snapshot.curves, market=snapshot.source, source=reference_path.name)
        except ValueError as error:
            raise HTTPException(422, detail={"message": str(error)}) from error

    return app
