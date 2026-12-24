"""Dashboard endpoints for direct and model-based dNPV attribution."""
from datetime import date
from functools import lru_cache
from typing import Literal

from fastapi import APIRouter, HTTPException, Query, Request

from .dnpv_analysis import demo_direct, monthly_steps, saved_direct
from .dnpv_demo import PORTFOLIO, SCENARIOS, months


def analysis_series(store, portfolio: str):
    if portfolio == PORTFOLIO:
        return [{
            "id": PORTFOLIO, "label": "Синтетические кривые", "currency": "RUB",
            "dates": [month.snapshot.report_date.isoformat() for month in months()],
            "scenarios": SCENARIOS, "missing_dates": [],
        }]
    return [{
        "id": series["id"],
        "label": (series["scenarios"].get(series["id"].split(":")[-1])
                  or series["scenario_version"] or f"Excel · {series['id'][-8:]}"),
        "currency": series["currency"], "dates": [point["report_date"] for point in series["points"]],
        "scenarios": {
            key: name for key, name in series["scenarios"].items()
            if all(key in point["stresses"] for point in series["points"])
        },
        "missing_dates": series["missing_dates"], "points": series["points"],
    } for series in store.portfolio_history(portfolio)]


@lru_cache(maxsize=24)
def _saved_period(store, old_snapshot, new_snapshot, scenario, details):
    # Run IDs and sides identify immutable stored snapshots, even when a date is re-uploaded.
    points = [dict(zip(("run", "period", "report_date"), snapshot))
              for snapshot in (old_snapshot, new_snapshot)]
    return saved_direct(store, {"points": points}, 0, 1, scenario, details=details)


def selected_period(store, portfolio, series, method, scenario, first, second, *, details=False,
                    unabridged: Literal["deals", "interactions"] | None = None):
    # A query by ID or sign needs the complete group before applying a display limit.
    if method == "model":
        if portfolio != PORTFOLIO:
            raise ValueError("CatBoost доступен для встроенной синтетической истории.")
        from .dnpv_model import model_pair
        return model_pair(first, second, scenario, details=details, unabridged=unabridged)
    all_details = unabridged == "deals"
    if portfolio == PORTFOLIO:
        return demo_direct(first, second, scenario, details=details or all_details, all_details=all_details)
    # Keep large user portfolios out of the dashboard's LRU cache.
    if all_details:
        return saved_direct(store, series, first, second, scenario, details=True, all_details=True)
    snapshots = [tuple(series["points"][i][key] for key in ("run", "period", "report_date"))
                 for i in (first, second)]
    return _saved_period(store, *snapshots, scenario, details)


def create_dnpv_router() -> APIRouter:
    router = APIRouter(prefix="/api/case1/dnpv-analysis")

    @router.get("/sources")
    def sources(request: Request, portfolio: str = Query(PORTFOLIO, max_length=64)):
        store = request.app.state.store
        series = analysis_series(store, portfolio) if portfolio else []
        return {
            "portfolios": [{"id": PORTFOLIO, "label": "Синтетический портфель · 2024", "model": True}, *[
                {"id": key, "label": key, "model": False} for key in store.portfolio_ids() if key != PORTFOLIO
            ]],
            "series": [{key: value for key, value in item.items() if key != "points"} for item in series],
        }

    @router.get("")
    def analyse(request: Request, scenario: str = Query(max_length=160),
                portfolio: str = Query(PORTFOLIO, max_length=64),
                series_id: str = Query(PORTFOLIO, max_length=160),
                method: Literal["direct", "model"] = "direct",
                before: date | None = None, after: date | None = None):
        if method == "model" and portfolio != PORTFOLIO:
            raise HTTPException(422, "CatBoost доступен для встроенной синтетической истории.")
        store = request.app.state.store
        series = next((item for item in analysis_series(store, portfolio) if item["id"] == series_id), None)
        if not series or scenario not in series["scenarios"] or len(series["dates"]) < 2:
            raise HTTPException(422, "Выберите стресс и два сопоставимых среза портфеля.")
        dates = list(map(date.fromisoformat, series["dates"]))
        first_date = before if before is not None else dates[-2]
        second_date = after if after is not None else dates[-1]
        if first_date >= second_date or first_date not in dates or second_date not in dates:
            raise HTTPException(422, "Выберите две существующие даты в хронологическом порядке.")
        first, second = dates.index(first_date), dates.index(second_date)

        def calculate(i, j, details=False):
            return selected_period(store, portfolio, series, method, scenario, i, j, details=details)

        try:
            selected = calculate(first, second, details=True)
            transitions, gaps = monthly_steps(dates)
            history = [
                {key: value for key, value in (
                    selected if (i, j) == (first, second) else calculate(i, j)
                ).items() if key in {"before", "after", "delta", "contributions", "residual", "predicted_delta", "holdout"}}
                for i, j in transitions
            ]
        except ImportError as error:
            if method != "model":
                raise
            raise HTTPException(503, "Для расчёта установите зависимости проекта с опцией dnpv-model.") from error
        except ValueError as error:
            raise HTTPException(422, str(error)) from error
        # A pair assembled from different uploads has no single archived deal page.
        source = {}
        if "points" in series:
            old, new = series["points"][first], series["points"][second]
            if old["run"] == new["run"] and old["period"] == "before" and new["period"] == "after":
                source["run_id"] = old["run"]
        return {
            **source, "method": method, "scenario": scenario, "currency": series["currency"],
            "selected": selected, "history": history,
            "gaps": gaps,
        }

    return router
