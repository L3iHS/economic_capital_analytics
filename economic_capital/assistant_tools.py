"""Read-only portfolio queries scoped to the dashboard selection."""
from dataclasses import replace
from datetime import date
from decimal import Decimal
import re

from .assistant_contract import Screen
from .assistant_evidence import LABELS, MissingEvidence, as_evidence, money, portfolio_name, values
from .assistant_knowledge import Evidence
from .case1.deal_analysis import DealDataError, deal_changes, deal_factors, rank_changes, saved_curves, saved_quotes
from .case1.dnpv_analysis_api import analysis_series, selected_period
from .case1.payment_overview import PaymentOverview

_RANK = {"absolute": "изменение", "negative": "снижение", "positive": "рост"}
_PV_EFFECTS = ("settled_payments_effect", "time_effect", "recalculation_effect", "curve_effect")


def _result(ctx, label, text, deal_id=None, meaning=None):
    if ctx.run_id and deal_id and ctx.view != "factors":
        ctx = ctx.model_copy(update={"view": "deals", "deal_id": deal_id})
    return [replace(as_evidence(label, text, ctx), deal_id=deal_id, meaning=meaning)]


def _movement(metric, delta):
    value = Decimal(delta)
    if not value:
        return f"{metric} не изменился."
    direction = "увеличился" if value > 0 else "уменьшился"
    if metric == "PV":
        return f"Стоимость будущих платежей {'выросла' if value > 0 else 'снизилась'}."
    return (f"dNPV {direction}. Это изменение разности стрессовой и базовой стоимости. "
            "По нему одному нельзя судить о прибыли или убытке.")


def _run(store, ctx):
    run = store.get(ctx.run_id) if ctx.run_id else None
    if not run or run["status"] != "completed" or not run["summary"]:
        raise MissingEvidence("Выберите завершённый расчёт портфеля.")
    params, summary = run["parameters"], run["summary"]
    if ((ctx.portfolio_id and ctx.portfolio_id != params.get("portfolio_id"))
            or (ctx.series_id and ctx.series_id != summary.get("history_series"))
            or (ctx.before and str(ctx.before) != params["before_date"])
            or (ctx.after and str(ctx.after) != params["after_date"])):
        raise MissingEvidence("Расчёт не соответствует выбранным портфелю, серии или датам.")
    if (summary.get("scenarios") or ctx.scenario) and ctx.scenario not in summary.get("scenarios", {}):
        raise MissingEvidence("В этом расчёте нет результата для выбранной кривой.")
    return run


def stress_results(store, ctx, plan):
    """Rank the portfolio's stress results, never the isolated sensitivity example."""
    if ctx.view != "overview" or plan.metric == "pv":
        raise MissingEvidence("Для сравнения стрессов по dNPV откройте «Обзор» и выберите две даты.")
    run = _run(store, ctx)
    summary = run["summary"]
    names = (summary.get("market") or summary.get("curve_source") or {}).get("scenarios", {})
    stresses = summary.get("dnpv") or {}
    if not stresses or not stresses.keys() <= names.keys():
        raise MissingEvidence("В этом расчёте нет полного набора стрессовых оценок.")
    ranked = rank_changes(((key, item[plan.point]) for key, item in stresses.items()), plan.direction, plan.limit)
    if not ranked:
        raise MissingEvidence("Нет ненулевых результатов с таким направлением изменения.")
    a, b = run["parameters"]["before_date"], run["parameters"]["after_date"]
    metric = {"before": f"dNPV на {a}", "after": f"dNPV на {b}", "delta": f"Изменение dNPV с {a} по {b}"}[plan.point]
    rows = []
    for key, value in ranked:
        label = names[key]
        text = f"«{label}». {metric} составило {money(value)} {summary['currency']}."
        target = ctx.model_copy(update={"scenario": key, "deal_id": None})
        rows.append(as_evidence(label, text, target))
    return ranked[0][0], rows


def _analysis(store, ctx, group):
    if not ctx.portfolio_id or not ctx.series_id:
        raise MissingEvidence("Выберите портфель и кривые для анализа.")
    series = next((s for s in analysis_series(store, ctx.portfolio_id) if s["id"] == ctx.series_id), None)
    if (not series or ctx.scenario not in series["scenarios"] or not ctx.before or not ctx.after
            or ctx.before >= ctx.after or str(ctx.before) not in series["dates"] or str(ctx.after) not in series["dates"]):
        raise MissingEvidence("Выберите сопоставимые даты и стресс в одной серии портфеля.")
    dates = series["dates"]
    data = selected_period(store, ctx.portfolio_id, series, ctx.method, ctx.scenario,
                           dates.index(str(ctx.before)), dates.index(str(ctx.after)), unabridged=group)
    return data, series["scenarios"][ctx.scenario], series["currency"]


def _term_text(label):
    unit = {"d": "дн.", "m": "мес.", "y": "г."}[label[-1]]
    return f"{label[:-1].replace('.', ',')} {unit}"


def _curve(store, run, ctx, term):
    period = ctx.payment_period or "after"
    if ctx.scenario and ctx.scenario.startswith("custom-"):
        curve = saved_curves(store, run, period)[ctx.scenario]
        if not term:
            return _result(ctx, "Своя кривая", f"{curve.name}. Верхние границы интервалов в годах — "
                           + ", ".join(str(b.tenor) for b in curve.buckets) + ".")
        if not re.fullmatch(r"\d+(?:\.\d+)?[dmy]", term):
            raise MissingEvidence("Уточните срок в днях, месяцах или годах.")
        years = Decimal(term[:-1]) / {"d": 365, "m": 12, "y": 1}[term[-1]]
        try:
            rate = curve.custom_rate(years)
        except ValueError as exc:
            raise MissingEvidence("Срок выходит за границы сохранённого сценария.") from exc
        df = (1 + rate / 100) ** -years
        return _result(ctx, "Своя кривая", f"{curve.name}, срок {_term_text(term)}. Ставка со сдвигом "
                       + f"{rate:f} %, коэффициент дисконтирования {df:.8f}".replace(".", ",") + ".")
    snapshot = saved_quotes(store, run, period)
    if not snapshot:
        raise MissingEvidence("У этого расчёта нет сохранённых котировок MOEX.")
    data = snapshot.preview()
    labels = [t["label"] for t in data["terms"]]
    if not term:
        return _result(ctx, "Сроки кривой", f"На {data['date']} доступны сроки "
                       + ", ".join(map(_term_text, labels[:40])) + (" Уточните срок." if len(labels) <= 40 else " и другие."))
    if term not in labels:
        raise MissingEvidence(f"На {data['date']} у кривой нет такого срока.")
    index = labels.index(term)
    rows = []
    for c in data["curves"]:
        if c["id"] in ("moex-base", ctx.scenario):
            rate = format(Decimal(c["rates"][index]) * 100, ".4f").replace(".", ",")
            factor = format(Decimal(c["factors"][index]), ".8f").replace(".", ",")
            rows.append(f"{c['name']} — {rate} %, коэффициент дисконтирования {factor}")
    return _result(ctx, "Кривые MOEX", f"На {data['date']}, срок {_term_text(term)}\n" + ". ".join(rows) + ".")


def _payments(store, run, ctx, deal_id, term):
    side = ctx.payment_period or "after"
    day = run["parameters"][f"{side}_date"]
    subject = f"Сделка ID {deal_id}" if deal_id else "Портфель"
    if deal_id:
        page = store.deal_payments(run["id"], int(deal_id), side, 0, None)
        if not page or page["closed"]:
            raise MissingEvidence(f"График отсутствует для сделки ID {deal_id} на {day}.")
        grid = next(iter(saved_curves(store, run, side).values())).buckets if term else ()
        overview = PaymentOverview(date.fromisoformat(day), grid)
        for row in page["items"]:
            overview.add(page["currency"], date.fromisoformat(row["date"]), Decimal(row["principal"]), Decimal(row["interest"]))
        data = overview.to_dict(page["currency"])["currencies"][0]
    else:
        groups = store.payment_overview(run, side, save_cache=False)["currencies"]
        selected = [g for g in groups if not ctx.payment_currency or g["currency"] == ctx.payment_currency]
        if len(selected) != 1:
            raise MissingEvidence("Выберите одну из доступных валют платежей.")
        data = selected[0]
    if term:
        terms = data.get("terms", [])
        index = next((i for i, t in enumerate(terms) if t["label"] == term), None)
        if index is None:
            raise MissingEvidence(f"Для среза на {day} нет такого интервала платежей.")
        rows = [terms[index]]
        start = terms[index - 1]["end"] if index else day
        period = f"срез на {day}. Срок {_term_text(term)}, после {start} по {rows[0]['end']} включительно"
    else:
        rows = [*data["months"], data["later"]]
        period = f"все платежи после {day}"
    currency = data["currency"]
    principal, interest = (sum(Decimal(r[key]) for r in rows) for key in ("principal", "interest"))
    text = (f"{subject}, {period}. Строк в графике платежей {sum(r['payment_count'] for r in rows)}. "
            f"Тело долга {money(principal)} {currency}, проценты {money(interest)} {currency}, "
            f"всего {money(principal + interest)} {currency}.")
    return _result(ctx.model_copy(update={"view": "deals"}), "График платежей", text, deal_id)


def _saved_data(store, run, ctx, metric, deal_id, tool):
    params, summary = run["parameters"], run["summary"]
    source = summary.get("market") or summary.get("curve_source") or {}
    name = source["scenarios"][ctx.scenario] if ctx.scenario else "плоская ставка"
    profile = portfolio_name(params.get("portfolio_id")) if params.get("input") == "uploaded" else "Синтетический портфель"
    title = f"{profile}, {name}, {params['before_date']} → {params['after_date']}"
    data = store.deal_summary(run["id"], int(deal_id)) if deal_id else summary
    if not data:
        raise MissingEvidence(f"Сделки ID {deal_id} нет в выбранном расчёте.")
    if metric == "PV":
        row = data["scenarios"][ctx.scenario] if ctx.scenario else data.get("portfolio", data)
        result = {"pv_before": row["pv_before"], "pv_after": row["pv_after"], "delta": row["delta_pv"],
                  "contributions": {key: row[key] for key in _PV_EFFECTS if key in row}}
    else:
        row = data["dnpv"][ctx.scenario]
        key = "shapley" if deal_id or ctx.view == "factors" else "factors"
        result = {"dnpv_before": row["before"], "dnpv_after": row["after"], "delta": row["delta"],
                  "contributions": row.get(key), "interactions": row.get("interactions")}
        if deal_id and tool in ("deal_factors", "factors", "interactions"):
            result.update(deal_factors(store, run, ctx.scenario, deal_id, row))
    return result, title, summary["currency"]


def _read(store, ctx, tool, deal_id, direction, limit, term, metric):
    analysis = ctx.view == "factors"
    run = _run(store, ctx) if ctx.run_id or not analysis else None
    if analysis and ctx.method == "model" and run:
        raise MissingEvidence("Метод TreeSHAP доступен только для встроенной истории.")
    if tool in ("payments", "curve"):
        if not run:
            raise MissingEvidence("Выберите сохранённый расчёт с нужными датами.")
        return _payments(store, run, ctx, deal_id, term) if tool == "payments" else _curve(store, run, ctx, term)
    stress = not run or ctx.scenario in (run["summary"].get("dnpv") or {})
    if (metric == "dnpv" or analysis) and not stress:
        raise MissingEvidence("Для dNPV выберите стресс-сценарий.")
    metric = "dNPV" if stress and metric != "pv" else "PV"
    if not run:
        if not ctx.method:
            raise MissingEvidence("Для разбора факторов выберите метод расчёта.")
        if metric == "PV":
            raise MissingEvidence("В разделе факторов показан dNPV. Для PV выберите расчёт в обзоре.")
        if deal_id and tool == "interactions":
            raise MissingEvidence("Для отдельной сделки доступны вклады факторов без разбивки взаимодействий.")
        group = "deals" if deal_id or tool == "deals" else "interactions" if tool == "interactions" else None
        data, scenario, currency = _analysis(store, ctx, group)
        title = f"{portfolio_name(ctx.portfolio_id)}, {scenario}, {ctx.before} → {ctx.after}"
        if deal_id:
            data = next((r for r in data["deals"] if str(r["deal_id"]) == deal_id), None)
            if not data:
                raise MissingEvidence(f"Сделки ID {deal_id} нет в выбранных срезах.")
    else:
        data, title, currency = _saved_data(store, run, ctx, metric, deal_id, tool)
    if tool == "change":
        if deal_id:
            title = f"Сделка ID {deal_id}, {title}"
        key = metric.lower()
        text = (values(title, metric, data[key + "_before"], data[key + "_after"], data["delta"], currency)
                if key + "_before" in data else f"{title}. Изменение {metric} {money(data['delta'])} {currency}.")
        return _result(ctx, f"Изменение {metric}", text, deal_id, _movement(metric, data["delta"]))

    model = analysis and ctx.method == "model"
    note = ""
    if tool == "deals":
        label = "Сделки"
        items = (((str(r["deal_id"]), r["delta"]) for r in data["deals"]) if not run else
                 deal_changes(store, run, ctx.scenario, metric))
    elif tool == "interactions":
        label = "Взаимодействия факторов"
        if data.get("interactions") is None:
            raise MissingEvidence("У этой оценки нет разложения на взаимодействия факторов.")
        items = ((" × ".join(LABELS.get(k, k) for k in r["factors"]), r["contribution"]) for r in data["interactions"])
        note = ("Совместные эффекты уже входят во вклады факторов." if analysis or deal_id else
                "Это совместные эффекты сверх отдельных вкладов.")
    else:
        label = "Факторы"
        if not data.get("contributions"):
            raise MissingEvidence("В расчёте нет разложения на факторы для выбранной оценки.")
        items = ((LABELS.get(k, k), v) for k, v in data["contributions"].items())
        if metric == "dNPV":
            note = ("Вклады по Шепли уже включают взаимодействия." if analysis or deal_id else
                    "Вклады показаны без взаимодействий факторов.")
        if deal_id and not model and sum(map(Decimal, data["contributions"].values())) != Decimal(data["delta"]):
            note += " Из-за округления сумма вкладов может отличаться от изменения."
    if model and tool != "deals":
        note = "TreeSHAP объясняет изменение прогноза CatBoost. " + (note if tool == "interactions" else "")
        if not deal_id:
            note += (f"Прогноз изменился на {money(data['predicted_delta'])} {currency}. "
                     f"Разница между фактом и прогнозом {money(data['residual'])} {currency}.")
    ranked = rank_changes(items, direction, limit)
    subject = f"По сделке ID {deal_id}" if deal_id else "По всему портфелю"
    context = f"{subject} изменение {metric} составило {money(data['delta'])} {currency}."
    lines = []
    if not ranked:
        lines.append({"positive": "Положительных", "negative": "Отрицательных",
                      "absolute": "Ненулевых"}[direction] + f" вкладов в группе «{label}» нет.")
    else:
        if tool == "deals":
            deal_id = ranked[0][0]
        if len(ranked) == 1:
            subject = {"Сделки": "сделка", "Факторы": "фактор", "Взаимодействия факторов": "взаимодействие"}[label]
            lines.append(f"Наибольший вклад в {_RANK[direction]} {metric} — {subject}")
        else:
            lines.append(f"{label} с наибольшим вкладом в {_RANK[direction]} {metric}")
        for key, value in ranked:
            name = f"ID {key}" if tool == "deals" else key
            item = f"{name} {'+' if value > 0 else ''}{money(value)} {currency}"
            if len(ranked) == 1:
                lines[0] += f" {item}."
            else:
                lines.append(item)
    lines.append(context)
    meaning = lines[0] if not ranked else ""
    if ranked:
        key, value = ranked[0]
        effect = "снижение" if value < 0 else "рост"
        subject = "эта сделка" if tool == "deals" else f"«{key}»"
        target = "изменение прогноза" if model and tool != "deals" else f"изменение {metric}"
        meaning = f"Из выбранных вкладов сильнее всего на {target} повлияла {subject}. " if tool == "deals" else (
            f"Самый весомый из выбранных вкладов в {target} — {subject}. ")
        meaning += f"Его направление — {effect}."
    if deal_id and tool == "deal_factors":
        for key, why in (("entries", "Сделка появилась во втором срезе."),
                         ("exits", "Во втором срезе этой сделки уже нет.")):
            if Decimal(data["contributions"].get(key, 0)):
                lines.append(why)
                meaning = f"{why} Поэтому её вклад в изменение {metric} связан с изменением состава портфеля. " + (
                    "Он отрицательный." if Decimal(data["delta"]) < 0 else "Он положительный.")
                if model:
                    note = "Изменение состава портфеля учитывается по фактическому dNPV."
    if note:
        lines.append(note.strip())
    lines.append(title + ".")
    return _result(ctx, label, "\n".join(lines), deal_id, meaning)


def portfolio_tool(store, ctx: Screen, tool: str, *, deal_id: str | None = None,
                   direction: str = "absolute", limit: int = 1, term: str | None = None,
                   metric: str = "auto") -> list[Evidence]:
    if (ctx.view not in ("overview", "deals", "factors") or direction not in _RANK
            or tool not in ("change", "factors", "interactions", "deals", "deal_factors", "payments", "curve")
            or metric not in ("auto", "pv", "dnpv") or type(limit) is not int or not 1 <= limit <= 5):
        raise MissingEvidence("Проверьте выбранный экран и параметры вопроса о портфеле.")
    if tool in ("change", "deal_factors", "payments") and deal_id is None:
        deal_id = ctx.deal_id
    if tool == "deal_factors" and not deal_id:
        raise MissingEvidence("Уточните номер сделки.")
    if deal_id is not None and (not isinstance(deal_id, str) or not re.fullmatch(r"[1-9][0-9]{0,18}", deal_id)
                                or int(deal_id) > 2**63 - 1):
        raise MissingEvidence("Проверьте номер сделки.")
    if tool == "deals" and deal_id:
        tool = "change"
    try:
        return _read(store, ctx, tool, deal_id, direction, limit, term, metric)
    except DealDataError as exc:
        raise MissingEvidence(str(exc)) from exc
    except MissingEvidence:
        raise
    except (OSError, ValueError, LookupError, TypeError, ArithmeticError, ImportError) as exc:
        raise MissingEvidence("Для выбранных дат и сценария не удалось подтвердить результат.") from exc
