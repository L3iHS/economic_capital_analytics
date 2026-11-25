"""Dashboard endpoints for direct and model-based dNPV attribution."""
from datetime import date
from typing import Literal

from fastapi import APIRouter, HTTPException, Query, Request

from .dnpv_analysis import demo_direct, monthly_steps, saved_direct
from .dnpv_demo import PORTFOLIO, SCENARIOS, months


def _history(store, portfolio: str):
    if portfolio == PORTFOLIO:
        return [{
            "id": PORTFOLIO, "label": "Синтетические кривые", "currency": "RUB",
            "dates": [month.snapshot.report_date.isoformat() for month in months()],
            "scenarios": SCENARIOS, "missing_dates": [],
        }]
    return [{
        "id": series["id"], "label": series["scenario_version"] or f"Excel · {series['id'][-8:]}",
        "currency": series["currency"], "dates": [point["report_date"] for point in series["points"]],
        "scenarios": {
            key: name for key, name in series["scenarios"].items()
            if all(key in point["stresses"] for point in series["points"])
        },
        "missing_dates": series["missing_dates"], "points": series["points"],
    } for series in store.portfolio_history(portfolio)]


def create_dnpv_router() -> APIRouter:
    router = APIRouter(prefix="/api/case1/dnpv-analysis")

    @router.get("/sources")
    def sources(request: Request, portfolio: str = Query(PORTFOLIO, max_length=64)):
        store = request.app.state.store
        series = _history(store, portfolio)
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
        series = next((item for item in _history(store, portfolio) if item["id"] == series_id), None)
        if not series or scenario not in series["scenarios"] or len(series["dates"]) < 2:
            raise HTTPException(422, "Выберите стресс и два сопоставимых среза портфеля.")
        dates = list(map(date.fromisoformat, series["dates"]))
        first_date = before if before is not None else dates[-2]
        second_date = after if after is not None else dates[-1]
        if first_date >= second_date or first_date not in dates or second_date not in dates:
            raise HTTPException(422, "Выберите две существующие даты в хронологическом порядке.")
        first, second = dates.index(first_date), dates.index(second_date)

        def calculate(i, j, details=False):
            if method == "model":
                from .dnpv_model import model_pair
                return model_pair(i, j, scenario, details=details)
            if portfolio == PORTFOLIO:
                return demo_direct(i, j, scenario, details=details)
            return saved_direct(store, series, i, j, scenario, details=details)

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
        return {
            "method": method, "scenario": scenario, "currency": series["currency"],
            "selected": selected, "history": history,
            "gaps": gaps,
        }

    return router
