"""Build small, read-only evidence packets using the same valuations as the dashboard."""
from collections import OrderedDict
from dataclasses import replace
from decimal import Decimal
from functools import lru_cache
from heapq import nsmallest
import json
from threading import Lock
from urllib.parse import urlencode
from uuid import uuid4

from .assistant_contract import Screen
from .assistant_knowledge import Evidence, ROOT
from .case1.dnpv_analysis_api import analysis_series, selected_period
from .case1.dnpv_demo import PORTFOLIO

LABELS = {
    "time": "Течение времени", "cashflows": "График платежей", "curves": "Кривые дисконтирования",
    "settled_payments": "Прошедшие платежи", "entries": "Новые сделки", "exits": "Выбывшие сделки",
    "balance": "Остаток долга", "contract_rate": "Договорная ставка", "remaining_days": "Остаточный срок",
    "accrued_interest": "Начисленные проценты", "payment_period": "Периодичность платежей",
    "product": "Вид сделки", "market_rate": "Базовая рыночная ставка", "stress_shift": "Сдвиг в стрессе",
    "settled_payments_effect": "Прошедшие платежи", "time_effect": "Течение времени",
    "curve_effect": "Изменение кривых", "recalculation_effect": "Пересчёт потоков",
    "scheduled_recalculation": "Пересчёт графика", "other_schedule": "Другие изменения графика",
}
PAGES = {"overview": "npv", "factors": "dnpv-factors", "deals": "portfolio-deals",
         "deal": "deal", "data": "data", "generator": "portfolio"}


class MissingEvidence(ValueError):
    """The precise screen selection cannot be backed by a stored calculation."""


def money(value) -> str:
    return format(Decimal(str(value)), ",.2f").replace(",", " ").replace(".", ",")


def portfolio_name(portfolio_id):
    if portfolio_id == PORTFOLIO:
        return "Синтетический портфель"
    if portfolio_id == "local-review":
        return "Контрольный портфель"
    return portfolio_id or "Загруженный портфель"


def curve_series_name(series_id):
    if series_id.startswith("team2:"):
        return "кривые MOEX"
    if series_id.startswith("reference:"):
        return "контрольные кривые"
    if series_id == PORTFOLIO:
        return "синтетические кривые"
    return "выбранные кривые"


def workspace_href(ctx: Screen, *, focus: str | None = None) -> str:
    query = {"focus": focus} if focus else {}
    if ctx.view == "generator":
        query["generator"] = "1"
    if ctx.view != "deal":
        for param, value in (("run", ctx.run_id), ("portfolio", ctx.portfolio_id), ("series", ctx.series_id),
                             ("before", ctx.before), ("after", ctx.after), ("scenario", ctx.scenario),
                             ("method", ctx.method), ("deal", ctx.deal_id)):
            if value is not None:
                query[param] = str(value)
    return "#" + PAGES[ctx.view] + (("?" + urlencode(query)) if query else "")


def as_evidence(label, text, ctx, *, focus=None):
    return Evidence(label, text, workspace_href(ctx, focus=focus))


def values(label, metric, before, after, change, currency):
    return (f"{label}. {metric} на первую дату {money(before)} {currency}, "
            f"на вторую {money(after)} {currency}. Изменение {money(change)} {currency}.")


def contributions(group, currency):
    ranked = sorted(group.items(), key=lambda row: -abs(Decimal(str(row[1]))))
    return ". ".join(f"{LABELS.get(k, k)} {money(v)} {currency}" for k, v in ranked[:12]) + "."


def interactions(items, currency):
    ranked = sorted(items, key=lambda row: -abs(Decimal(str(row["contribution"]))))
    return ". ".join(f"{' × '.join(LABELS.get(k, k) for k in row['factors'])} "
                     f"{money(row['contribution'])} {currency}" for row in ranked[:5]) + "."


def factor_history(store, ctx):
    if ctx.run_id:
        run = store.get(ctx.run_id)
        summary = run and run.get("summary")
        if (not summary or run["parameters"].get("portfolio_id") != ctx.portfolio_id
                or summary.get("history_series") != ctx.series_id
                or str(ctx.before) != run["parameters"].get("before_date")
                or str(ctx.after) != run["parameters"].get("after_date")):
            raise MissingEvidence("Выбор в факторном анализе не совпадает с указанным расчётом.")
    if not all((ctx.portfolio_id, ctx.series_id, ctx.method, ctx.scenario, ctx.before, ctx.after)):
        raise MissingEvidence("Для разбора факторов выберите портфель, серию кривых, стресс, метод и обе даты.")
    series = next((s for s in analysis_series(store, ctx.portfolio_id) if s["id"] == ctx.series_id), None)
    before, after = ctx.before.isoformat(), ctx.after.isoformat()
    if (not series or ctx.scenario not in series["scenarios"] or before >= after
            or any(day not in series["dates"] for day in (before, after))):
        raise MissingEvidence("В выбранной серии нет сопоставимой оценки на эти даты для этого стресса.")
    dates = series["dates"]
    try:
        data = selected_period(store, ctx.portfolio_id, series, ctx.method, ctx.scenario,
                               dates.index(before), dates.index(after), details=True)
    except (ValueError, OSError, ImportError) as exc:
        raise MissingEvidence("Результат факторного анализа для этого метода и периода недоступен.") from exc
    unit = series["currency"]
    title = (f"{portfolio_name(ctx.portfolio_id)}, {curve_series_name(series['id'])}, "
             f"{series['scenarios'][ctx.scenario]}, {before} → {after}")
    result = [as_evidence("Изменение dNPV", values(title, "dNPV", data["dnpv_before"], data["dnpv_after"],
                                                    data["delta"], unit), ctx)]
    method = "TreeSHAP, вклад в изменение прогноза CatBoost" if ctx.method == "model" else "Шепли, прямой расчёт"
    result.append(as_evidence("Вклады факторов", f"{method}. Взаимодействия уже распределены между факторами. "
                              "В порядке абсолютного вклада. "
                              + contributions(data["contributions"], unit), ctx))
    if ctx.method == "model":
        result.append(as_evidence("Остаток модели", f"Изменение прогноза {money(data['predicted_delta'])} {unit}. "
                                  f"Фактическое изменение минус прогноз {money(data['residual'])} {unit}.", ctx))
    if quality := data.get("quality"):
        text = (f"Проверка модели с {quality['test_from']} по {quality['test_through']}. "
                f"Средняя абсолютная ошибка dNPV сделки {money(quality['deal_mae'])} {unit}, "
                f"месячного изменения dNPV портфеля {money(quality['delta_mae'])} {unit}. "
                f"Для прогноза нулевого изменения ошибка {money(quality['no_change_mae'])} {unit}.")
        result.append(as_evidence("Качество модели на отложенных данных", text, ctx))
    if drivers := data.get("schedule_drivers"):
        text = ("Разложение вклада графика платежей. " + contributions(drivers["contributions"], unit)
                + f" Прочее и округление {money(drivers['other'])} {unit}. Взаимодействие остатка и ставки "
                  f"{money(drivers['interaction'])} {unit} уже распределено между ними.")
        result.append(as_evidence("Остаток долга и договорная ставка", text, ctx))
    if data.get("interactions"):
        result.append(as_evidence("Взаимодействия факторов", "Совместные эффекты уже распределены в значениях "
                                  "Шепли. " + interactions(data["interactions"], unit), ctx))
    if data.get("deals"):
        text = ". ".join(f"ID {r['deal_id']} {money(r['delta'])} {unit}" for r in data["deals"][:5])
        result.append(as_evidence("Сделки с наибольшим вкладом", "По модулю изменения dNPV. " + text + ".", ctx))
    return result


def largest_deals(store, run_id, scenario, stress):
    # json_each matches a bound scenario key, including names containing dots and quotes.
    if scenario:
        section, field = ("$.dnpv", "$.delta") if stress else ("$.scenarios", "$.delta_pv")
        sql = """SELECT d.deal_id, json_extract(s.value, ?) AS change
                 FROM deals d, json_each(d.summary, ?) s WHERE d.run_id = ? AND s.key = ?"""
        params = (field, section, run_id, scenario)
    else:
        sql = "SELECT deal_id, json_extract(summary, '$.delta_pv') AS change FROM deals WHERE run_id = ?"
        params = (run_id,)
    with store.connect() as db:
        rows = db.execute(f"SELECT * FROM ({sql}) WHERE change IS NOT NULL", params)
        return nsmallest(5, rows, key=lambda row: (-abs(Decimal(str(row["change"]))), row["deal_id"]))


def saved_run(store, ctx):
    run = store.get(ctx.run_id) if ctx.run_id else None
    if not run or run["status"] != "completed" or not run["summary"]:
        raise MissingEvidence("На экране нет завершённого расчёта с доступными результатами.")
    summary, params = run["summary"], run["parameters"]
    before, after = params["before_date"], params["after_date"]
    if ((ctx.portfolio_id and ctx.portfolio_id != params.get("portfolio_id"))
            or (ctx.series_id and ctx.series_id != summary.get("history_series"))
            or (ctx.before and str(ctx.before) != before) or (ctx.after and str(ctx.after) != after)):
        raise MissingEvidence("Расчёт не соответствует выбранным портфелю, серии или датам.")
    source = summary.get("market") or summary.get("curve_source") or {}
    names = source.get("scenarios", {})
    if (summary.get("scenarios") and ctx.scenario not in summary["scenarios"]) or (ctx.scenario and ctx.scenario not in names):
        raise MissingEvidence("В этом расчёте нет результата для выбранной кривой.")
    stress = ctx.scenario in (summary.get("dnpv") or {})
    unit = summary["currency"]
    profile = portfolio_name(params.get("portfolio_id")) if params.get("input") == "uploaded" else "Синтетический портфель"
    label = f"{profile}, {names.get(ctx.scenario, 'плоская ставка')}, {before} → {after}"
    obj = summary
    if ctx.view == "deals" and ctx.deal_id:
        obj = store.deal_summary(ctx.run_id, int(ctx.deal_id))
        if not obj:
            raise MissingEvidence("Выбранная сделка отсутствует в этом расчёте.")
        label = f"Сделка ID {ctx.deal_id}, {label}"
    pv = obj["scenarios"][ctx.scenario] if ctx.scenario else (obj["portfolio"] if obj is summary else obj)
    metric = "dNPV" if stress else "PV"
    result = []
    if stress:
        row = obj.get("dnpv", {}).get(ctx.scenario)
        if not row:
            raise MissingEvidence("Для выбранной сделки нет оценки dNPV в этом стрессе.")
        result.append(as_evidence("Изменение dNPV", values(label, metric, row["before"], row["after"], row["delta"], unit), ctx))
        if row.get("factors"):
            result.append(as_evidence("Основные эффекты", "Отдельные эффекты без взаимодействий. "
                                      + contributions(row["factors"], unit), ctx))
        if row.get("interactions"):
            result.append(as_evidence("Взаимодействия факторов", "Совместные эффекты сверх отдельных вкладов. "
                                      + interactions(row["interactions"], unit), ctx))
    if ctx.view == "factors" and not stress:
        raise MissingEvidence("Для выбранной кривой нет разложения dNPV. Выберите стресс в обзоре.")
    result.append(as_evidence("Изменение PV", values(label, "PV", pv["pv_before"], pv["pv_after"], pv["delta_pv"], unit), ctx))
    if not stress:
        effects = {k: pv[k] for k in ("settled_payments_effect", "time_effect", "recalculation_effect", "curve_effect")
                   if k in pv}
        if effects:
            result.append(as_evidence("Факторы изменения PV", contributions(effects, unit), ctx))
    if obj is not summary:
        if ctx.payment_period:
            page = store.deal_payments(ctx.run_id, int(ctx.deal_id), ctx.payment_period, 0, 0)
            day = before if ctx.payment_period == "before" else after
            if page:
                text = "График отсутствует в этом срезе." if page["closed"] else f"Строк в графике платежей {page['total']}."
                result.append(as_evidence("График выбранной сделки", f"ID {ctx.deal_id}, {day}. {text}", ctx))
    else:
        if all(k in summary for k in ("matched_deals", "entered_deals", "exited_deals")):
            result.append(as_evidence("Состав портфеля", f"Совпали по ID {summary['matched_deals']}, "
                                      f"новых {summary['entered_deals']}, выбывших {summary['exited_deals']}.", ctx))
        if ctx.view == "deals" and ctx.payment_period:
            overview = store.payment_overview(run, ctx.payment_period, save_cache=False)
            for group in overview["currencies"][:3]:
                months = group["months"]
                later = group["later"]
                totals = {key: sum(Decimal(item[key]) for item in months)
                          for key in ("principal", "interest", "cashflow")}
                currency = group["currency"]
                text = (f"График платежей портфеля на {overview['report_date']}. С {months[0]['month']} по "
                        f"{months[-1]['month']} тело {money(totals['principal'])} {currency}, проценты "
                        f"{money(totals['interest'])} {currency}, всего {money(totals['cashflow'])} {currency}. "
                        f"Поток последующих месяцев {money(later['cashflow'])} {currency}.")
                result.append(as_evidence("График платежей портфеля", text, ctx))
        rows = largest_deals(store, ctx.run_id, ctx.scenario, stress)
        if rows:
            text = ". ".join(f"ID {r['deal_id']} {money(r['change'])} {unit}" for r in rows)
            result.append(as_evidence("Сделки с наибольшим вкладом", f"По модулю изменения {metric}. {text}.", ctx))
    return result


def history_chart(store, ctx):
    if not all((ctx.portfolio_id, ctx.history_series_id, ctx.history_scenario,
                ctx.history_before, ctx.history_after)):
        raise MissingEvidence("Для точек графика нужны выбранные серия, сценарий и даты.")
    series = next((item for item in store.portfolio_history(ctx.portfolio_id)
                   if item["id"] == ctx.history_series_id), None)
    if not series:
        raise MissingEvidence("Серия графика отсутствует в истории выбранного портфеля.")
    points = {p["report_date"]: p for p in series["points"]}
    days = [str(ctx.history_before), str(ctx.history_after)]
    scenario = ctx.history_scenario
    values = []
    for day in days:
        point = points.get(day)
        value = None if not point else point["base"] if scenario == "base" else point["stresses"].get(scenario)
        if value is None:
            raise MissingEvidence("На одну из отмеченных дат в графике нет оценки выбранного сценария.")
        values.append(value)
    metric = "PV" if scenario == "base" else "dNPV"
    name = series["scenarios"].get(scenario, "Базовый" if scenario == "base" else "Выбранный стресс")
    text = (f"График истории. {portfolio_name(ctx.portfolio_id)}, {curve_series_name(series['id'])}, сценарий «{name}». "
            f"{metric} на {days[0]} равна {money(values[0])} {series['currency']}, "
            f"на {days[1]} равна {money(values[1])} {series['currency']}.")
    return as_evidence("График истории", text, ctx)


def project_sensitivity(result):
    return {"id": result["deal"]["id"], "date": result["deal"]["report_date"], "pv": result["deal"]["pv"],
            "curves": {c["id"]: c["name"] for c in result["curves"]},
            "curve_changes": {c["curve"]: {"delta": c["delta"],
                                          "groups": [(g["name"], g["value"]) for g in c["groups"][:8]]}
                              for c in result.get("curve_changes", [])},
            "scenarios": {s["id"]: {"label": s["label"], "change": s["change"],
                                    "reason": next(iter(s.get("explanation", [])), ""),
                                    "delta": {k: {part: v[part] for part in ("total", "interest", "principal")}
                                              for k, v in s["delta"].items()}}
                          for s in result["scenarios"]}}


@lru_cache(maxsize=1)
def excel_sensitivity():
    with (ROOT / "frontend/src/data/deal-sensitivity.json").open(encoding="utf-8") as f:
        return project_sensitivity(json.load(f))


class SnapshotCache:
    """Bounded, process-local references to exact MOEX results delivered to the UI."""
    def __init__(self):
        self.items = OrderedDict()
        self.lock = Lock()

    def remember(self, result):
        packet, key = project_sensitivity(result), uuid4().hex
        with self.lock:
            self.items[key] = packet
            if len(self.items) > 64:
                self.items.popitem(last=False)
        return key

    def get(self, key):
        with self.lock:
            return self.items.get(key)


def screen_evidence(store, ctx, snapshots):
    if ctx.view in ("data", "generator"):
        return []
    if ctx.view == "deal":
        data = sensitivity_data(ctx, snapshots)
        name = data["curves"][ctx.curve_id]
        src = "MOEX" if ctx.sensitivity_source == "moex" else "Excel"
        text = (f"Это отдельный контрольный пример чувствительности. Совпадение ID не связывает его со сделкой портфеля. "
                f"Сделка ID {data['id']}, {data['date']}, {src}, кривая «{name}». "
                f"Исходная PV {money(data['pv'][ctx.curve_id])} RUB.")
        result = [as_evidence("Чувствительность сделки", text, ctx, focus="deal-summary")]
        if change := data["curve_changes"].get(ctx.curve_id):
            breakdown = ". ".join(f"{group} {money(amount)} RUB" for group, amount in change["groups"])
            text = (f"Смена базовой кривой на «{name}» при исходном графике дала "
                    f"изменение PV {money(change['delta'])} RUB. По срокам платежей. {breakdown}.")
            result.append(as_evidence("Влияние выбора кривой по срокам", text, ctx, focus="curve-chart-title"))
        scenarios = data["scenarios"]
        if ctx.sensitivity_scenario:
            if ctx.sensitivity_scenario not in scenarios:
                raise MissingEvidence("В расчёте нет выбранного сценария изменения сделки.")
            rows = [(ctx.sensitivity_scenario, scenarios[ctx.sensitivity_scenario])]
        else:
            rows = sorted(scenarios.items(), key=lambda row: -abs(row[1]["delta"][ctx.curve_id]["total"]))[:5]
        for scenario_id, s in rows:
            delta = s["delta"][ctx.curve_id]
            text = (f"{s['label']}. {s['change']}. Изменение PV на кривой «{name}» {money(delta['total'])} RUB. "
                    f"Через проценты {money(delta['interest'])} RUB, через основной долг {money(delta['principal'])} RUB.")
            result.append(as_evidence("Сценарий сделки · " + s["label"], text, ctx, focus=f"deal-scenario-{scenario_id}"))
        return result
    if ctx.view == "factors" and ctx.portfolio_id and ctx.method:
        return factor_history(store, ctx)
    if ctx.method == "model":
        raise MissingEvidence("Для модели выберите встроенную историю и период.")
    if ctx.view == "overview" and ctx.history_series_id:
        try:
            history = history_chart(store, ctx)
        except MissingEvidence as error:
            history = as_evidence("График истории", str(error), ctx)
        if not ctx.run_id:
            return [history]
        try:
            return [*saved_run(store, ctx), history]
        except MissingEvidence as error:
            return [as_evidence("Состояние сравнения", str(error), ctx), history]
    return saved_run(store, ctx)


def sensitivity_data(ctx, snapshots):
    if ctx.sensitivity_source == "excel":
        data = excel_sensitivity()
    elif ctx.sensitivity_source == "moex":
        data = snapshots.get(ctx.sensitivity_snapshot)
    else:
        data = None
    if not data or ctx.curve_id not in data["curves"]:
        raise MissingEvidence("Оценка выбранной сделки на этой кривой недоступна. Откройте готовый расчёт чувствительности.")
    return data


def scenario_results(ctx, snapshots, plan):
    """Compare every scenario on one curve, even when the table has a selected row."""
    if ctx.view != "deal":
        raise MissingEvidence("Откройте «Анализ сделки» и выберите кривую для сравнения сценариев.")
    data = sensitivity_data(ctx, snapshots)
    rows = []
    for key, scenario in data["scenarios"].items():
        if plan.scenario_id and key != plan.scenario_id:
            continue
        delta = scenario["delta"][ctx.curve_id]
        amount = Decimal(str(delta["total"]))
        if (plan.direction == "positive" and amount <= 0) or (plan.direction == "negative" and amount >= 0):
            continue
        rows.append((key, scenario, delta, amount))
    if not rows:
        raise MissingEvidence("Для выбранной кривой нет подходящего сценария.")
    rows.sort(key=lambda row: -abs(row[-1]))
    evidence = []
    for key, scenario, delta, amount in rows[:plan.limit]:
        label = scenario["label"]
        sign = "+" if amount > 0 else ""
        title = f"«{label}»"
        if len(rows) > 1 and plan.limit == 1:
            title = {"absolute": "Самое большое изменение PV по модулю",
                     "positive": "Самый большой рост PV", "negative": "Самое большое снижение PV"}[plan.direction] + " — " + title
        text = f"{title}. Изменение PV на кривой «{data['curves'][ctx.curve_id]}» составило {sign}{money(amount)} ₽."
        if plan.limit == 1 or plan.style == "explain":
            text += (f" Вклад основного долга {money(delta['principal'])} ₽, процентов {money(delta['interest'])} ₽."
                     f" {scenario['reason']}")
        row = as_evidence("Сценарий сделки · " + label, text.strip(), ctx, focus=f"deal-scenario-{key}")
        movement = "выросла" if amount > 0 else "снизилась" if amount < 0 else "не изменилась"
        meaning = f"Стоимость сделки {movement}. {scenario['reason']}"
        evidence.append(replace(row, meaning=meaning.strip()))
    return rows[0][0], evidence
