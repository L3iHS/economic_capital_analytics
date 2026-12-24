"""Versioned portfolio history built from completed uploads."""
from datetime import date
from decimal import Decimal
from hashlib import sha256
import json

from ..cashflows.models import Payment, ScheduleResult
from ..valuation.curves import Bucket, DiscountCurve


def curve_record(curve: DiscountCurve) -> dict:
    return {
        "id": curve.id, "name": curve.name, "method": curve.method,
        "buckets": [[bucket.label, str(bucket.tenor)] for bucket in curve.buckets],
        "factors": [str(factor) for factor in curve.factors],
        **({"rates_pct": list(map(str, curve.rates_pct))} if curve.rates_pct else {}),
    }


def restore_curve(record: dict) -> DiscountCurve:
    return DiscountCurve(
        record["id"], record["name"],
        tuple(Bucket(label, Decimal(tenor)) for label, tenor in record["buckets"]),
        tuple(Decimal(factor) for factor in record["factors"]), method=record["method"],
        rates_pct=tuple(map(Decimal, record.get("rates_pct", ()))),
    )


def series_key(summary: dict, curves: dict) -> str:
    market = summary.get("market")
    if market:
        source = ":team1" if market.get("valuation_source") == "team1" else ""
        if custom := market.get("custom_scenario"):
            source += f":custom-{custom['scenario_id']}-v{custom['version']}"
        return "team2:" + market["scenario_version"] + source
    return "reference:" + sha256(json.dumps(curves["before"], sort_keys=True).encode()).hexdigest()


def history_point(run_id: str, summary: dict, period: str) -> dict:
    return {
        "run": run_id, "period": period,
        "report_date": summary[f"report_date_{period}"],
        "base": summary["portfolio"][f"pv_{period}"],
        "stresses": {key: value[period] for key, value in summary.get("dnpv", {}).items()},
        "curve_date": (summary["market"][f"source_{period}"]["curve_date"] if "market" in summary
                       else summary["curve_source"]["reference_date"]),
    }


def restore_schedule(schedule: dict) -> ScheduleResult:
    return ScheduleResult(
        schedule["deal_id"], Decimal(schedule["opening_principal"]),
        tuple(Payment(date.fromisoformat(row["date"]), Decimal(row["principal"]),
                      Decimal(row["interest"]), Decimal(row["balance"])) for row in schedule["payments"]),
        currency=schedule["currency"], warnings=tuple(schedule["warnings"]),
    )
