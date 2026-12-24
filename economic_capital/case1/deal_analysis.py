"""Read-only deal analytics shared by the dashboard and its assistant."""
from dataclasses import replace
from datetime import date
from decimal import Decimal
from heapq import nsmallest
import json

from ..valuation.market_curves import _parse_snapshot
from .comparison import Snapshot
from .dnpv_analysis import curve_pairs, direct_pair
from .history import restore_schedule


class DealDataError(ValueError):
    """The saved data cannot substantiate this breakdown or ranking."""


def saved_quotes(store, run, period):
    # A comparison may refer to two distinct uploads. Resolve each original snapshot.
    ref = run["parameters"].get("snapshots", {}).get(period)
    source_id, side = (ref["run"], ref["period"]) if ref else (run["id"], period)
    if ref:
        source = store.get(source_id)
        if (not source or source["status"] != "completed" or not source["summary"]
                or source["parameters"].get("portfolio_id") != run["parameters"].get("portfolio_id")
                or source["summary"].get("history_series") != run["summary"].get("history_series")
                or source["parameters"][f"{side}_date"] != run["parameters"][f"{period}_date"]):
            raise DealDataError("По этой дате нет подтверждённого источника кривой.")
    path = store.directory / source_id / "curves.json"
    if not path.exists():
        return None
    source = json.loads(path.read_text(encoding="utf-8"), parse_float=Decimal)[side]
    day = run["parameters"][f"{period}_date"]
    return _parse_snapshot({"date_from": day, "date_to": day, "snapshots": [source], "missing_dates": []},
                           date.fromisoformat(day))


def saved_curves(store, run, period):
    if (store.directory / run["id"] / "valuation-curves.json").exists():
        return store.snapshot_curves(run["id"], period)
    snapshot = saved_quotes(store, run, period)
    if not snapshot:
        raise DealDataError("У расчёта нет сохранённых кривых для разложения по сделке.")
    method = "linear_df" if (run["summary"].get("market") or {}).get("valuation_source") == "team1" else "exact"
    return {curve.id: replace(curve, method=method) for curve in snapshot.curves}


def deal_factors(store, run, scenario, deal_id, row):
    """Reuse the direct method for a single ID when a run stored only its total change."""
    if row.get("shapley"):
        return {"contributions": row["shapley"], "rounding": row.get("shapley_rounding_adjustment", "0.00"),
                "delta": row["delta"]}
    deal = store.deal(run["id"], int(deal_id))
    if not deal:
        raise DealDataError(f"Сделки ID {deal_id} нет в выбранном расчёте.")
    snapshots = []
    for side in ("before", "after"):
        record = deal["payments"][side]
        day = date.fromisoformat(run["parameters"][f"{side}_date"])
        schedules = {deal_id: restore_schedule(record)} if record else {}
        npv = None
        if (run["summary"].get("market") or {}).get("valuation_source") == "team1":
            npv = {deal_id: record["npv"]} if record else {}
        snapshots.append(Snapshot(day, "", {"cashflows_generated": 0}, schedules, npv))
    old, new = snapshots
    curves = curve_pairs(saved_curves(store, run, "before"), saved_curves(store, run, "after"), scenario)
    detail = direct_pair(old.report_date, new.report_date, scenario, curves, [(0, old, new)],
                         count=1, batch_size=1, details=False)
    if any(Decimal(detail[key]) != Decimal(row[field]) for key, field in (
        ("delta", "delta"), ("dnpv_before", "before"), ("dnpv_after", "after")
    )):
        raise DealDataError("Не удалось подтвердить разложение сохранённой оценки по сделке.")
    return detail


def deal_changes(store, run, scenario, metric):
    if scenario:
        group, field = ("$.dnpv", "$.delta") if metric == "dNPV" else ("$.scenarios", "$.delta_pv")
        sql = """SELECT d.deal_id, json_extract(v.value, ?) AS delta FROM deals AS d
                 LEFT JOIN json_each(d.summary, ?) AS v ON v.key = ? WHERE d.run_id = ?"""
        params = (field, group, scenario, run["id"])
    else:
        sql = "SELECT deal_id, json_extract(summary, '$.delta_pv') AS delta FROM deals WHERE run_id = ?"
        params = (run["id"],)
    seen = 0
    with store.connect() as db:
        for row in db.execute(sql, params):
            if row["delta"] is None:
                raise DealDataError("Часть сделок не оценена для этого сценария. Полный рейтинг недоступен.")
            seen += 1
            yield str(row["deal_id"]), row["delta"]
    expected = run.get("processed") or run["parameters"].get("count")
    if not seen or (expected and seen != expected):
        raise DealDataError("Для рейтинга нужен полный список сделок этого расчёта.")


def rank_changes(items, direction, limit):
    def candidates():
        for key, raw in items:
            value = Decimal(str(raw))
            if value and (direction == "absolute" or (value > 0) == (direction == "positive")):
                yield key, value

    return nsmallest(limit, candidates(), key=lambda row: (-abs(row[1]), int(row[0]) if row[0].isdigit() else row[0]))


def leading_deals(store, run, scenario):
    metric = "dNPV" if scenario in (run["summary"].get("dnpv") or {}) else "PV"
    return rank_changes(deal_changes(store, run, scenario, metric), "absolute", 5)
