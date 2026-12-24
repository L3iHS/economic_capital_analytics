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
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field, model_validator

from .assistant_api import Assistant, Provider, create_assistant_router
from .case1.deal_analysis import DealDataError, deal_factors, leading_deals
from .case1.dnpv_analysis_api import create_dnpv_router
from .case1.runs import RunStore
from .case1.synthetic import PortfolioOptions
from .case1.uploaded import LAST_REPORT_DATE, MAX_PORTFOLIO_BYTES, PortfolioInputError, validate_portfolio_csv
from .case1.valuation_api import create_valuation_router
from .cashflows.records import as_date
from .valuation.custom_curves import Selection, create_custom_router, resolve_revision
from .valuation.market_curves import MarketDataError, MarketSnapshotUnavailable, load_market_snapshot
from .valuation.sensitivity import analyse_market, reference_curves

DEFAULT_REFERENCE = Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "reference_ann.json"
LOGGER = logging.getLogger(__name__)
MAX_DEALS = 10_000
PaymentPeriod = Literal["before", "after"]
DealId = Annotated[int, ApiPath(ge=1, le=2**63 - 1)]
PortfolioId = Annotated[str, Field(min_length=1, max_length=64, pattern=r"^[a-zA-Z0-9_-]+$")]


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


class ReportDates(BaseModel):
    custom_scenario: Selection | None = None
    before_date: date = Field(le=LAST_REPORT_DATE)
    after_date: date = Field(le=LAST_REPORT_DATE)

    @model_validator(mode="after")
    def check_dates(self):
        if self.custom_scenario and self.valuation != "team2":
            raise ValueError("Дополнительный сценарий доступен только с кривыми MOEX.")
        if self.after_date <= self.before_date:
            raise ValueError("Вторая дата должна быть позже первой.")
        return self


class RunParameters(CompositionParameters, ReportDates):
    seed: int = Field(default=42, ge=-(2**53 - 1), le=2**53 - 1)
    discount_rate: Decimal = Field(default=Decimal("0.10"), gt=-1, max_digits=12, decimal_places=8)
    valuation: Literal["flat", "team2"] = "flat"


class UploadedRunParameters(ReportDates):
    before_csv: str = Field(max_length=MAX_PORTFOLIO_BYTES)
    after_csv: str = Field(max_length=MAX_PORTFOLIO_BYTES)
    valuation: Literal["team2", "reference"] = "team2"
    portfolio_id: PortfolioId | None = None


class SnapshotReference(BaseModel):
    run: str = Field(pattern=r"^[a-f0-9]{32}$")
    period: PaymentPeriod


class HistoryComparison(BaseModel):
    before: SnapshotReference
    after: SnapshotReference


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
    custom_url = os.environ.get("ECON_CAP_CUSTOM_CURVE_API_URL", curve_url)
    custom_target = urlsplit(custom_url)
    if (custom_target.scheme not in ("http", "https") or not custom_target.hostname
            or custom_target.query or custom_target.fragment or custom_target.username or custom_target.password):
        raise ValueError("ECON_CAP_CUSTOM_CURVE_API_URL must be an HTTP(S) base URL")
    monitor = os.environ.get("ECON_CAP_CURVE_DASHBOARD_URL", "http://153.76.117.71/")
    target = urlsplit(monitor)
    if target.scheme not in ("http", "https") or not target.hostname or target.username or target.password:
        raise ValueError("ECON_CAP_CURVE_DASHBOARD_URL must be a public HTTP(S) URL")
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
    app.include_router(create_custom_router(custom_url, curve_timeout))
    assistant = Assistant(Provider.configured())
    app.include_router(create_assistant_router(assistant))
    app.include_router(create_dnpv_router())
    app.include_router(create_valuation_router(
        calculator_url=calculator_url, curve_url=curve_url, curve_timeout=curve_timeout, custom_url=custom_url,
        reference=reference, reference_source=reference_path.name,
    ))

    def enqueue(parameters: dict, **options) -> dict:
        store = app.state.store
        if selection := options.pop("custom_scenario", None):
            options["revision"] = resolve_revision(Selection.model_validate(selection), custom_url, curve_timeout)
        run_id = store.start(parameters)
        if run_id is None:
            raise HTTPException(409, "Другой расчёт ещё выполняется.")
        app.state.executor.submit(
            store.calculate, run_id, **options, calculator_url=calculator_url,
            batch_size=batch_size, curve_url=curve_url, curve_timeout=curve_timeout,
        )
        return {"id": run_id}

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

    @app.get("/api/curves/dashboard")
    def curve_dashboard():
        return RedirectResponse(monitor, headers={"Referrer-Policy": "no-referrer"})

    @app.get("/api/curves/preview")
    def curve_preview(response: Response,
                      before_date: date | None = Query(None, le=LAST_REPORT_DATE),
                      after_date: date | None = Query(None, le=LAST_REPORT_DATE)):
        if not (before_date or after_date):
            raise HTTPException(422, "Выберите хотя бы одну отчётную дату.")
        if before_date and after_date and before_date >= after_date:
            raise HTTPException(422, "Вторая дата должна быть позже первой.")
        response.headers["Cache-Control"] = "no-store"
        # Match the run's selection order without triggering ingestion on the provider.
        version = None
        previews = []
        try:
            for day in (after_date, before_date):
                if day:
                    snapshot = load_market_snapshot(curve_url, day, timeout=min(10, curve_timeout),
                                                    scenario_version=version, load_missing=False)
                    version = snapshot.source["scenario_version"]
                    previews.append(snapshot.preview())
        except MarketSnapshotUnavailable as error:
            raise HTTPException(404, str(error)) from error
        except MarketDataError as error:
            raise HTTPException(error.status, str(error)) from error
        return {"snapshots": previews[::-1]}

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
            result = analyse_market(reference, snapshot.curves, market=snapshot.source, source=reference_path.name)
            result["assistant_snapshot"] = assistant.snapshots.remember(result)
            return result
        except ValueError as error:
            raise HTTPException(422, detail={"message": str(error)}) from error

    @app.post("/api/case1/composition")
    def composition(parameters: CompositionParameters):
        options = parameters.portfolio.options() if parameters.portfolio else PortfolioOptions()
        return options.composition(parameters.count)

    @app.post("/api/case1/runs", status_code=202)
    def start(parameters: RunParameters):
        return enqueue(
            parameters.model_dump(mode="json", exclude_none=True), **parameters.model_dump(exclude={"portfolio"}),
            options=parameters.portfolio.options() if parameters.portfolio else None,
        )

    @app.post("/api/case1/runs/portfolios", status_code=202)
    def start_uploaded(parameters: UploadedRunParameters):
        ids = set()
        for day, csv_text in ((parameters.before_date, parameters.before_csv),
                              (parameters.after_date, parameters.after_csv)):
            try:
                ids.update(validate_portfolio_csv(csv_text, day, max_deals=MAX_DEALS, allow_empty=True))
            except PortfolioInputError as error:
                status = 413 if error.code == "portfolio_too_large" else 422
                raise HTTPException(status, detail={"code": error.code, "message": f"{day}: {error}"}) from error
        count = len(ids)
        if not count:
            raise HTTPException(422, "Хотя бы один срез должен содержать сделки.")
        if count > MAX_DEALS:
            raise HTTPException(413, f"В двух срезах допускается до {MAX_DEALS} уникальных сделок.")
        fields = {"before_csv", "after_csv"}
        options = {}
        if parameters.valuation == "reference":
            curves = reference_curves(reference)
            options["curves"] = {curve.id: (curve, curve) for curve in curves}
            options["curve_source"] = {
                "mode": "reference", "file": reference_path.name, "reference_date": report.isoformat(),
                "scenarios": {curve.id: curve.name for curve in curves},
            }
        return enqueue(
            parameters.model_dump(mode="json", exclude=fields, exclude_none=True) | {"count": count, "input": "uploaded"},
            **parameters.model_dump(exclude=fields),
            count=count, seed=42, discount_rate=Decimal("0.10"),
            portfolios=(parameters.before_csv, parameters.after_csv), **options,
        )

    @app.get("/api/case1/runs")
    def recent_runs(limit: int = Query(25, ge=1, le=100), offset: int = Query(0, ge=0)):
        rows = app.state.store.recent(limit + 1, offset)
        return {"items": rows[:limit], "has_more": len(rows) > limit}

    @app.get("/api/case1/portfolio-history")
    def portfolio_history(portfolio_id: PortfolioId | None = None):
        store = app.state.store
        return {"portfolios": store.portfolio_ids(),
                "series": store.portfolio_history(portfolio_id) if portfolio_id is not None else []}

    @app.post("/api/case1/runs/compare-snapshots", status_code=202)
    def compare_history(parameters: HistoryComparison):
        first, second = parameters.before, parameters.after
        before, after = (get_run(ref.run, completed=True) for ref in (first, second))
        profile = before["parameters"].get("portfolio_id")
        series = before["summary"].get("history_series")
        if not profile or profile != after["parameters"].get("portfolio_id"):
            raise HTTPException(422, "Выберите срезы одного портфеля.")
        if not series or series != after["summary"].get("history_series"):
            raise HTTPException(422, "Для сравнения выберите две даты из одной серии расчётов.")
        before_date, after_date = (
            date.fromisoformat(run["summary"][f"report_date_{ref.period}"])
            for run, ref in ((before, first), (after, second))
        )
        if before_date >= after_date:
            raise HTTPException(422, "Вторая дата должна быть позже первой.")
        if first.run == second.run:
            return {"id": first.run}
        store = app.state.store
        count = store.snapshot_deal_count(first.run, first.period, second.run, second.period)
        if count > MAX_DEALS:
            raise HTTPException(413, f"В двух срезах допускается до {MAX_DEALS} уникальных сделок.")
        refs = parameters.model_dump(mode="json")
        previous = store.find_comparison(refs)
        if previous:
            return {"id": previous}
        valuation = before["parameters"]["valuation"]
        return enqueue(
            {"input": "uploaded", "portfolio_id": profile, "valuation": valuation, "count": count,
             "before_date": before_date.isoformat(), "after_date": after_date.isoformat(),
             "snapshots": refs, "series": series},
            valuation=valuation, before_date=before_date, after_date=after_date,
            count=count, seed=42, discount_rate=Decimal("0.10"),
            saved_sources=(before, first.period, after, second.period),
        )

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
        total = run["parameters"].get("count") or run["processed"]
        return {"total": total, "items": app.state.store.deals(run_id, offset, limit)}

    @app.get("/api/case1/runs/{run_id}/leading-deals")
    def deal_leaders(run_id: str, scenario: str = ""):
        run = get_run(run_id, completed=True)
        scenarios = run["summary"].get("scenarios") or {}
        if (scenarios or scenario) and scenario not in scenarios:
            raise HTTPException(422, "Выберите кривую из этого расчёта.")
        store = app.state.store
        try:
            ranked = leading_deals(store, run, scenario)
        except DealDataError as exc:
            raise HTTPException(409, str(exc)) from exc
        return {"items": [store.deal_summary(run_id, int(key)) for key, _ in ranked]}

    @app.get("/api/case1/runs/{run_id}/deals/{deal_id}/factors")
    def deal_breakdown(run_id: str, deal_id: DealId, scenario: str):
        run = get_run(run_id, completed=True)
        if scenario not in (run["summary"].get("dnpv") or {}):
            raise HTTPException(422, "Выберите стресс-сценарий из этого расчёта.")
        store = app.state.store
        item = store.deal_summary(run_id, deal_id)
        if not item:
            raise HTTPException(404, "Сделка не найдена в этом расчёте.")
        try:
            result = deal_factors(store, run, scenario, str(deal_id), item["dnpv"][scenario])
            return {key: result[key] for key in ("delta", "contributions", "rounding")}
        except (OSError, ValueError, LookupError, TypeError, ArithmeticError) as exc:
            raise HTTPException(409, "Не удалось подтвердить вклады факторов по сохранённой сделке.") from exc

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
