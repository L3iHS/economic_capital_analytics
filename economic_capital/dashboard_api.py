"""Dashboard HTTP API for deal sensitivity and synthetic portfolio runs."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
import csv
from datetime import date
from decimal import Decimal
import io
import json
import logging
from math import isfinite
import os
from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import urlsplit

from fastapi import FastAPI, HTTPException, Path as ApiPath, Query, Response
from pydantic import BaseModel, Field, model_validator

from .case1.runs import RunStore
from .case1.synthetic import PortfolioOptions
from .cashflows.records import as_date
from .valuation.market_curves import MarketDataError, MarketSnapshotUnavailable, load_market_snapshot
from .valuation.sensitivity import analyse_market

DEFAULT_REFERENCE = Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "reference_ann.json"
LOGGER = logging.getLogger(__name__)
MAX_DEALS = 10_000
LAST_REPORT_DATE = date(9969, 12, 31)  # Discount buckets can extend 30 years.
PaymentPeriod = Literal["before", "after"]
DealId = Annotated[int, ApiPath(ge=1, le=2**63 - 1)]


class PortfolioParameters(BaseModel):
    shares: tuple[int, int, int, int] = (34, 33, 33, 0)
    term_months: tuple[int, int] = (2, 36)
    periods: tuple[Literal[1, 3], ...] = (1, 3)
    principal: tuple[int, int] = (100_000, 5_000_000)
    rate_bps: tuple[int, int] = (500, 2000)

    def options(self) -> PortfolioOptions:
        return PortfolioOptions(**self.model_dump())

    @model_validator(mode="after")
    def check_options(self):
        self.options()
        return self


class CompositionParameters(BaseModel):
    count: int = Field(default=12, ge=1, le=MAX_DEALS)
    portfolio: PortfolioParameters | None = None


class RunParameters(CompositionParameters):
    seed: int = Field(default=42, ge=-(2**53 - 1), le=2**53 - 1)
    before_date: date = Field(le=LAST_REPORT_DATE)
    after_date: date = Field(le=LAST_REPORT_DATE)
    discount_rate: Decimal = Field(default=Decimal("0.10"), gt=-1, max_digits=12, decimal_places=8)
    valuation: Literal["flat", "team2"] = "flat"

    @model_validator(mode="after")
    def check_dates(self):
        if self.after_date <= self.before_date:
            raise ValueError("Вторая дата должна быть позже первой.")
        return self


def create_app() -> FastAPI:
    reference_path = Path(os.environ.get("ECON_CAP_DEAL_REFERENCE", str(DEFAULT_REFERENCE)))
    reference = json.loads(reference_path.read_text(encoding="utf-8"))
    report = as_date(reference["record"]["report_dttm"])
    directory = Path(os.environ.get("CASE1_RUNS_DIR", "artifacts/case1-runs"))
    calculator_url = os.environ.get("CASE1_CALCULATOR_URL", "http://127.0.0.1:8082")
    batch_size = int(os.environ.get("CASE1_BATCH_SIZE", "500"))
    curve_url = os.environ.get("ECON_CAP_CURVE_API_URL", "http://127.0.0.1:8000")
    url = urlsplit(curve_url)
    if url.scheme not in ("http", "https") or not url.hostname or url.query or url.fragment:
        raise ValueError("ECON_CAP_CURVE_API_URL must be an HTTP(S) base URL")
    curve_timeout = float(os.environ.get("ECON_CAP_CURVE_TIMEOUT_SECONDS", "390"))
    if batch_size < 1:
        raise ValueError("CASE1_BATCH_SIZE must be positive")
    if not isfinite(curve_timeout) or curve_timeout <= 0:
        raise ValueError("ECON_CAP_CURVE_TIMEOUT_SECONDS must be finite and positive")

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.store = RunStore(directory)
        with ThreadPoolExecutor(max_workers=1, thread_name_prefix="case1") as executor:
            app.state.executor = executor
            yield

    app = FastAPI(title="Economic Capital Dashboard API", lifespan=lifespan)

    def get_run(run_id: str, *, completed: bool = False) -> dict:
        run = app.state.store.get(run_id)
        if run is None:
            raise HTTPException(404, "Расчёт не найден.")
        if completed and run["status"] != "completed":
            raise HTTPException(409, "Результат расчёта пока недоступен.")
        return run

    @app.get("/api/health")
    def health():
        return {"status": "ok"}

    @app.get("/api/deals/sensitivity/moex")
    def market_sensitivity():
        if (reference["record"].get("currency_id") or "RUB").upper() != "RUB":
            raise HTTPException(422, detail={"message": "Кривые MOEX доступны для сделок в RUB."})
        try:
            snapshot = load_market_snapshot(curve_url, report, timeout=curve_timeout)
        except MarketSnapshotUnavailable as error:
            raise HTTPException(404, detail={"message": str(error), "code": "market_snapshot_missing"}) from error
        except MarketDataError as error:
            LOGGER.warning("MOEX snapshot for %s: %s", report, error)
            raise HTTPException(error.status, detail={"message": str(error)}) from error
        try:
            return analyse_market(reference, snapshot.curves, market=snapshot.source, source=reference_path.name)
        except ValueError as error:
            raise HTTPException(422, detail={"message": str(error)}) from error

    @app.post("/api/case1/composition")
    def composition(parameters: CompositionParameters):
        options = parameters.portfolio.options() if parameters.portfolio else PortfolioOptions()
        return options.composition(parameters.count)

    @app.post("/api/case1/runs", status_code=202)
    def start(parameters: RunParameters):
        store = app.state.store
        run_id = store.start(parameters.model_dump(mode="json"))
        if run_id is None:
            raise HTTPException(409, "Другой расчёт ещё выполняется.")
        app.state.executor.submit(
            store.calculate, run_id, **parameters.model_dump(exclude={"portfolio"}),
            options=parameters.portfolio.options() if parameters.portfolio else None,
            calculator_url=calculator_url, batch_size=batch_size, curve_url=curve_url, curve_timeout=curve_timeout,
        )
        return {"id": run_id}

    @app.get("/api/case1/runs/{run_id}")
    def run_status(run_id: str):
        return get_run(run_id)

    @app.get("/api/case1/runs/{run_id}/deals")
    def deals(run_id: str, offset: int = Query(0, ge=0, le=MAX_DEALS), limit: int = Query(50, ge=1, le=100),
              deal_id: int | None = Query(None, ge=1, le=2**63 - 1)):
        run = get_run(run_id, completed=True)
        if deal_id is not None:
            item = app.state.store.deal_summary(run_id, deal_id)
            return {"total": int(item is not None), "items": [item] if item and not offset else []}
        return {"total": run["parameters"]["count"], "items": app.state.store.deals(run_id, offset, limit)}

    @app.get("/api/case1/runs/{run_id}/payment-overview")
    def payment_overview(run_id: str, period: PaymentPeriod = "after"):
        run = get_run(run_id, completed=True)
        return app.state.store.payment_overview(run, period)

    @app.get("/api/case1/runs/{run_id}/deals/{deal_id}/payments")
    def deal_payments(run_id: str, deal_id: DealId, period: PaymentPeriod = "after",
                      offset: int = Query(0, ge=0, le=2**63 - 1), limit: int = Query(50, ge=1, le=50)):
        get_run(run_id, completed=True)
        row = app.state.store.deal_payments(run_id, deal_id, period, offset, limit)
        if row is None:
            raise HTTPException(404, "Сделка не найдена.")
        return row

    @app.get("/api/case1/runs/{run_id}/deals/{deal_id}/payments.csv", response_class=Response)
    def download_payments(run_id: str, deal_id: DealId, period: PaymentPeriod = "after"):
        run = get_run(run_id, completed=True)
        page = app.state.store.deal_payments(run_id, deal_id, period, 0, None)
        if page is None or page["closed"]:
            raise HTTPException(404, "График платежей не найден.")
        filename = f"payments-{deal_id}-{run['parameters'][f'{period}_date']}.csv"
        output = io.StringIO(newline="")
        writer = csv.writer(output, delimiter=";")
        currency = page["currency"]
        writer.writerow(("Дата платежа", f"Тело долга, {currency}", f"Проценты, {currency}",
                         f"Платёж, {currency}", f"Остаток, {currency}"))
        for payment in page["items"]:
            day = date.fromisoformat(payment["date"]).strftime("%d.%m.%Y")
            writer.writerow((day, *(payment[key].replace(".", ",")
                                    for key in ("principal", "interest", "cashflow", "balance"))))
        return Response(output.getvalue().encode("utf-8-sig"), media_type="text/csv",
                        headers={"Content-Disposition": f'attachment; filename="{filename}"'})

    @app.get("/api/case1/runs/{run_id}/deals/{deal_id}")
    def deal(run_id: str, deal_id: int):
        get_run(run_id, completed=True)
        row = app.state.store.deal(run_id, deal_id)
        if row is None:
            raise HTTPException(404, "Сделка не найдена.")
        return row

    return app
