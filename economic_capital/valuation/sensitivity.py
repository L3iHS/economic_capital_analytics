"""One-factor-at-a-time sensitivity of one deal's PV on several discount curves.

Every scenario changes exactly one input of the reference deal and keeps the
others as in the workbook. The change of PV is then attributed entirely to that
input; the split into principal and interest legs is exact, not a model.
"""
from dataclasses import dataclass, field, replace
from datetime import date
from decimal import Decimal, localcontext

from ..cashflows.dates import shift_date, year_fraction
from ..cashflows.models import CalculationOptions, ScheduleResult
from ..cashflows.records import as_date, calculate_record
from .curves import STANDARD_BUCKETS, DiscountCurve
from .present_value import Valuation, present_value

D = Decimal
TOLERANCE = D("0.01")
TERM_GROUPS = (("до 1 года", 1), ("1–5 лет", 5), ("5–10 лет", 10), ("10–20 лет", 20), ("20–30 лет", 30))


@dataclass(frozen=True)
class Scenario:
    id: str
    factor: str
    label: str
    change: str
    mechanism: str
    record: dict = field(default_factory=dict)
    options: dict = field(default_factory=dict)


def _percent(value) -> str:
    return f"{D(str(value)) * 100:.2f}".rstrip("0").rstrip(".").replace(".", ",") + "%"


def _russian_date(value: date) -> str:
    return value.strftime("%d.%m.%Y")


def standard_scenarios(record: dict, options: CalculationOptions) -> tuple[Scenario, ...]:
    principal = D(str(record["current_principal_amt"]))
    rate = D(str(record["interest_rate"]))
    maturity = as_date(record["maturity_dttm"])
    period = str(record.get("regular_payment_rule_period_cd", "1M"))
    kind = str(record["discriminator"]).upper()
    longer, shorter = shift_date(maturity, "24M"), shift_date(maturity, "-24M")
    return (
        Scenario("principal-up", "Остаток долга", "Остаток +10%",
                 f"{fmt_money(float(principal))} → {fmt_money(float(principal * D('1.1')))}",
                 "Все платежи масштабируются пропорционально остатку, поэтому PV меняется на те же 10%.",
                 {"current_principal_amt": principal * D("1.1")}),
        Scenario("principal-down", "Остаток долга", "Остаток −10%",
                 f"{fmt_money(float(principal))} → {fmt_money(float(principal * D('0.9')))}",
                 "Меньший долг даёт пропорционально меньшие тело и проценты.",
                 {"current_principal_amt": principal * D("0.9")}),
        Scenario("rate-up", "Кредитная ставка", "Ставка +1 п.п.", f"{_percent(rate)} → {_percent(rate + D('0.01'))}",
                 "Клиент платит больше процентов; тело и даты остаются прежними, поэтому растут только процентные потоки.",
                 {"interest_rate": rate + D("0.01")}),
        Scenario("rate-down", "Кредитная ставка", "Ставка −1 п.п.", f"{_percent(rate)} → {_percent(rate - D('0.01'))}",
                 "Процентные поступления уменьшаются; погашение тела по-прежнему возвращает весь долг.",
                 {"interest_rate": rate - D("0.01")}),
        Scenario("maturity-longer", "Срок", "Срок +2 года",
                 f"{_russian_date(maturity)} → {_russian_date(longer)}",
                 "Долг гасится медленнее: проценты начисляются дольше, но часть тела приходит позже и сильнее дисконтируется.",
                 {"maturity_dttm": longer.isoformat()}),
        Scenario("maturity-shorter", "Срок", "Срок −2 года",
                 f"{_russian_date(maturity)} → {_russian_date(shorter)}",
                 "Долг возвращается быстрее: процентов меньше, но деньги приходят раньше и дисконтируются слабее.",
                 {"maturity_dttm": shorter.isoformat()}),
        Scenario("kind-rgm", "Тип погашения", f"{kind} → RGM", f"{kind} → RGM (равные доли тела)",
                 "Тело возвращается равными частями с начала срока, поэтому долг и проценты на него падают быстрее, чем в аннуитете.",
                 {"discriminator": "RGM"}),
        Scenario("kind-simple", "Тип погашения", f"{kind} → SIMPLE", f"{kind} → SIMPLE (тело в конце)",
                 "Всё тело приходит в последнюю дату: процентов за срок намного больше, но крупный поток в конце почти обнуляется дисконтированием.",
                 {"discriminator": "SIMPLE"}),
        Scenario("frequency-quarterly", "Периодичность", "Платежи раз в квартал", f"{period} → 3M",
                 "Остаток долга зафиксирован, а предыдущая квартальная дата — раньше даты расчёта, поэтому первый "
                 "платёж уже содержит проценты за весь квартал. Дальше деньги приходят реже, крупными суммами.",
                 {"regular_payment_rule_period_cd": "3M"}),
        Scenario("day-count", "Конвенция дней", "ACT/365 → ACT/ACT ISDA",
                 f"{options.day_count_override or record.get('day_convention_cd')} → ACT/ACT ISDA",
                 "В високосные годы день процентов делится на 366, а не на 365. Платёж аннуитета фиксирован, поэтому меняется "
                 "только его деление на проценты и тело и непогашенный остаток в конце; поступления и PV почти те же.",
                 options={"day_count_override": "ACT/ACT ISDA"}),
        Scenario("settle-maturity", "Последний платёж", "Закрыть остаток в конце",
                 "остаток после графика → 0 ₽",
                 "В Excel после последнего платежа остаётся непогашенное тело; здесь оно доплачивается в дату окончания.",
                 options={"settle_maturity": True}),
    )


@dataclass(frozen=True)
class Calculated:
    schedule: ScheduleResult
    valuations: dict[str, Valuation]


def _average_life(schedule: ScheduleResult, report: date) -> Decimal:
    total = schedule.cashflow_total
    if not total:
        return D(0)
    return sum(((r.date - report).days / D(365) * r.cashflow for r in schedule.rows), D(0)) / total


def _money(value: Decimal) -> float:
    # Adding 0.0 turns a rounded negative zero into 0.0.
    return float(value.quantize(D("0.01"))) + 0.0


def _calculate(record, options, curves, report) -> Calculated:
    schedule = calculate_record(record, options=options)
    return Calculated(schedule, {c.id: present_value(schedule, report, c, include_payments=True) for c in curves})


def _payment_rows(calc: Calculated, curves: tuple[DiscountCurve, ...], report: date, discounting: dict) -> list[dict]:
    schedule = calc.schedule
    records: list[dict] = schedule.payment_records(round_to_cents=True)
    for index, (row, record) in enumerate(zip(schedule.rows, records, strict=True)):
        days = (row.date - report).days
        record["days_to_payment"] = days
        record["opening_balance"] = format(row.balance + row.principal, ".2f")
        if row.accrual_start is not None:
            record["accrual_start"] = row.accrual_start.isoformat()
            record["accrual_days"] = (row.date - row.accrual_start).days
            record["accrual_fraction"] = float(year_fraction(row.accrual_start, row.date, schedule.day_count))

        pv = {}
        for curve in curves:
            value = calc.valuations[curve.id].payments[index]
            pv[curve.id] = format(value.total, ".8f")
            by_date = discounting[curve.id]
            if record["date"] not in by_date:
                bucket = curve.buckets[value.bucket_index]
                tenor = bucket.tenor if curve.method == "bucket" else D(days) / 365
                by_date[record["date"]] = dict(
                    bucket=bucket.label, tenor=float(tenor), factor=format(value.factor, ".15g"),
                    rate=float((-value.factor.ln() / tenor).exp() - 1),
                )
        record["pv"] = pv
    return records


def _flows(calc: Calculated, report: date) -> dict:
    s = calc.schedule
    return dict(
        payments=len(s.rows), first_payment=_money(s.rows[0].cashflow) if s.rows else 0.0,
        principal_total=_money(s.principal_total), interest_total=_money(s.interest_total),
        cashflow_total=_money(s.cashflow_total), ending_balance=_money(s.ending_balance),
        average_life=float(_average_life(s, report).quantize(D("0.01"))),
    )


def fmt_money(value: float, signed: bool = False) -> str:
    text = f"{abs(value):,.2f}".replace(",", " ").replace(".", ",")
    if signed:
        return ("+" if value > 0 else "−" if value < 0 else "") + text + " ₽"
    return ("−" if value < 0 else "") + text + " ₽"


def _years(value: float) -> str:
    return f"{value:.1f}".replace(".", ",")


def curve_set(base: DiscountCurve, stress: DiscountCurve, key_rate: Decimal | None) -> tuple[DiscountCurve, ...]:
    curves = [
        base, stress,
        base.shifted("base-plus-100", "Базовая +100 б.п.", D("0.01"),
                     "Все безрисковые ставки базовой кривой выше на 1 п.п. (параллельный сдвиг)."),
        base.shifted("base-minus-100", "Базовая −100 б.п.", D("-0.01"),
                     "Все ставки базовой кривой ниже на 1 п.п. (параллельный сдвиг)."),
    ]
    curves.append(base.with_method(
        "base-exact", "Базовая, точный срок", "exact",
        "Те же дисконт-факторы, но платёж дисконтируется на свой срок, а не на середину бакета: "
        "ставки интерполируются между сроками сетки."))
    if key_rate is not None:
        curves.append(DiscountCurve.flat(
            "flat-key-rate", f"Плоская {_percent(key_rate)} (ключевая ставка ЦБ)", key_rate, base.buckets,
            "Одна ставка для всех сроков: ключевая ставка ЦБ на дату расчёта с листа «КС ЦБ»; "
            "каждый платёж дисконтируется на свой точный срок."))
    return tuple(curves)


def _curve_payload(curve: DiscountCurve) -> dict:
    return dict(id=curve.id, name=curve.name, description=curve.description, method=curve.method, points=[
        dict(bucket=b.label, tenor=float(b.tenor), factor=float(f),
             zero_rate=float((z.exp() - 1).quantize(D("0.000001"))))
        for b, f, z in zip(curve.buckets, curve.factors, curve.zero_rates())])


def _term_groups(curve: DiscountCurve, base_v: Valuation, other_v: Valuation, report: date) -> list[dict]:
    groups = {name: D(0) for name, _ in TERM_GROUPS}
    for bucket, before, after in zip(curve.buckets, base_v.by_bucket, other_v.by_bucket):
        years = (bucket.end(report) - report).days / D("365.25")
        name = next((n for n, limit in TERM_GROUPS if years <= limit + D("0.01")), TERM_GROUPS[-1][0])
        groups[name] += after - before
    return [dict(id=f"term-{i}", name=name, value=_money(value)) for i, (name, value) in enumerate(groups.items())]


def _scenario_explanation(scenario, base_flows, flows, deltas, curves, base_pv) -> list[str]:
    base_id = curves[0].id
    main = deltas[base_id]
    lines = [scenario.mechanism]
    lines.append(
        f"Сумма платежей за срок {fmt_money(base_flows['cashflow_total'])} → {fmt_money(flows['cashflow_total'])}"
        f" ({fmt_money(flows['cashflow_total'] - base_flows['cashflow_total'], True)}), из них проценты "
        f"{fmt_money(flows['interest_total'] - base_flows['interest_total'], True)}. Средний срок поступлений "
        f"{_years(base_flows['average_life'])} → {_years(flows['average_life'])} лет.")
    lines.append(
        f"PV на кривой «{curves[0].name}»: {fmt_money(base_pv)} → {fmt_money(base_pv + main['total'])}, "
        f"ΔPV {fmt_money(main['total'], True)} (через проценты {fmt_money(main['interest'], True)}, "
        f"через тело {fmt_money(main['principal'], True)}).")
    ordered = sorted(curves, key=lambda c: deltas[c.id]["total"])
    low, high = ordered[0], ordered[-1]
    if max(abs(deltas[c.id]["total"]) for c in curves) < 0.01:
        lines.append("На всех кривых ΔPV округляется до нуля.")
        return lines
    lines.append(f"На других дисконт-факторах ΔPV от {fmt_money(deltas[low.id]['total'], True)} («{low.name}») "
                 f"до {fmt_money(deltas[high.id]['total'], True)} («{high.name}»).")
    low_value, high_value = deltas[low.id]["total"], deltas[high.id]["total"]
    if low_value < 0 < high_value:
        lines.append("Знак эффекта зависит от кривой: это взаимодействие фактора со ставками дисконтирования, "
                     "поэтому одной постоянной поправки для него не существует.")
    elif min(abs(low_value), abs(high_value)) >= 1 and max(abs(low_value), abs(high_value)) / min(abs(low_value), abs(high_value)) >= 2:
        ratio = max(abs(low_value), abs(high_value)) / min(abs(low_value), abs(high_value))
        lines.append(f"Знак один, но величина эффекта на разных кривых отличается в {_years(ratio)} раза: "
                     "фактор взаимодействует со ставками дисконтирования.")
    exact = deltas.get("base-exact")
    if exact and abs(exact["total"] - main["total"]) >= max(1000, abs(main["total"]) * 0.25):
        lines.append(f"Способ дисконтирования существенен: если дисконтировать каждый платёж на его точный срок, "
                     f"ΔPV {fmt_money(exact['total'], True)} вместо {fmt_money(main['total'], True)}.")
    return lines


def _curve_explanation(curve, base_curve, base_pv, valuation, groups) -> list[str]:
    delta = _money(valuation.total) - base_pv
    largest = max(groups, key=lambda g: abs(g["value"]))
    return [
        curve.description,
        f"График платежей не меняется; PV {fmt_money(base_pv)} → {fmt_money(_money(valuation.total))}, "
        f"ΔPV {fmt_money(delta, True)} к кривой «{base_curve.name}».",
        f"Больше всего изменилась оценка потоков сроком {largest['name']}: {fmt_money(largest['value'], True)}.",
    ]


def _analyse_curves(
    record: dict, options: CalculationOptions, curves: tuple[DiscountCurve, ...],
) -> tuple[dict, Calculated]:
    """Value the original and perturbed schedules on one common grid of curves."""
    with localcontext() as context:
        context.prec = 50
        report = as_date(record["report_dttm"])
        base = curves[0]
        base_calc = _calculate(record, options, curves, report)
        base_flows = _flows(base_calc, report)
        base_pv = {c.id: _money(base_calc.valuations[c.id].total) for c in curves}
        payment_discounting = {curve.id: {} for curve in curves}
        base_payments = _payment_rows(base_calc, curves, report, payment_discounting)

        scenarios = []
        for scenario in standard_scenarios(record, options):
            calc = _calculate({**record, **scenario.record}, replace(options, **scenario.options), curves, report)
            deltas = {}
            for c in curves:
                before, after = base_calc.valuations[c.id], calc.valuations[c.id]
                deltas[c.id] = dict(total=_money(after.total - before.total),
                                    interest=_money(after.interest - before.interest),
                                    principal=_money(after.principal - before.principal))
            flows = _flows(calc, report)
            scenarios.append(dict(
                id=scenario.id, factor=scenario.factor, label=scenario.label, change=scenario.change,
                flows=flows, pv={c.id: _money(calc.valuations[c.id].total) for c in curves}, delta=deltas,
                day_count=calc.schedule.day_count,
                payments=_payment_rows(calc, curves, report, payment_discounting),
                explanation=_scenario_explanation(scenario, base_flows, flows, deltas, curves, base_pv[base.id]),
                warnings=[w for w in calc.schedule.warnings if w not in base_calc.schedule.warnings]))

        curve_changes = []
        for c in curves[1:]:
            groups = _term_groups(base, base_calc.valuations[base.id], base_calc.valuations[c.id], report)
            curve_changes.append(dict(
                curve=c.id, pv=base_pv[c.id], delta=_money(base_calc.valuations[c.id].total) - base_pv[base.id],
                groups=groups, explanation=_curve_explanation(c, base, base_pv[base.id], base_calc.valuations[c.id], groups)))

        return dict(
            deal=dict(
                id=str(record.get("deal_id", "")), kind=str(record["discriminator"]).upper(),
                principal=_money(D(str(record["current_principal_amt"]))),
                rate=float(D(str(record["interest_rate"]))), report_date=report.isoformat(),
                maturity=as_date(record["maturity_dttm"]).isoformat(),
                period=str(record.get("regular_payment_rule_period_cd", "")),
                day_count=base_calc.schedule.day_count,
                settle_maturity=options.settle_maturity, flows=base_flows, pv=base_pv,
                payments=base_payments,
                warnings=list(base_calc.schedule.warnings)),
            curves=[_curve_payload(c) for c in curves],
            payment_discounting=payment_discounting,
            scenarios=scenarios, curve_changes=curve_changes,
        ), base_calc


def reference_curves(reference: dict) -> tuple[DiscountCurve, DiscountCurve]:
    """Return the workbook's base and stress curves in baseline-first order."""
    factors = reference["discount_factors"]
    buckets = tuple(b for b in STANDARD_BUCKETS if b.label in factors)
    base = DiscountCurve("base", "Базовая (Excel)", buckets,
                         tuple(D(factors[b.label]["base"]) for b in buckets),
                         "Дисконт-факторы базового сценария, лист «1 сделка», строка 9.")
    stress = DiscountCurve("stress", "Стресс (Excel)", buckets,
                           tuple(D(factors[b.label]["stress"]) for b in buckets),
                           "Дисконт-факторы стрессового сценария, строка 11: короткие ставки ниже, длинные выше базовых.")
    return base, stress


def analyse(reference: dict, *, key_rate=None, source: str = "") -> dict:
    """Build the original workbook-based sensitivity result and Excel checks."""
    record, options = reference["record"], CalculationOptions(**reference["options"])
    base, stress = reference_curves(reference)
    curves = curve_set(base, stress, D(str(key_rate)) if key_rate is not None else None)
    result, base_calc = _analyse_curves(record, options, curves)
    checks = _reference_checks(reference, base_calc, base, as_date(record["report_dttm"]))
    options_description = (
        "Базовый график рассчитан по конвенции процентов "
        f"{options.day_count_override or record.get('day_convention_cd') or 'ACT/ACT ISDA'}. "
        + ("Остаток основного долга погашается на дату окончания."
           if options.settle_maturity else "Остаток основного долга в конце не доплачивается.")
    )
    return dict(
        source=dict(file=source, sheet="1 сделка") if checks else dict(file=source),
        **result,
        checks=checks,
        assumptions=[
            "Меняется ровно один вход сделки; остальные сохраняют исходные значения.",
            "Кривые из Excel и их сдвиги дисконтируют платёж фактором его бакета, как в Excel: бакет — первый срок сетки, "
            "конец которого не раньше даты платежа, а фактор относится к середине бакета.",
            "Кривые «точный срок» и плоская ставка дисконтируют платёж на его собственный срок (ACT/365); "
            "между сроками сетки непрерывная ставка интерполируется линейно, за пределами сетки — постоянна.",
            options_description,
            "Сдвиг ±100 б.п. применяется к непрерывной ставке на сроке бакета: DF' = DF·exp(∓0,01·t). "
            "Ставки кривых показаны как годовые эффективные: (1/DF)^(1/t) − 1.",
            "PV — приведённая стоимость будущих платежей клиента. Фондирование, расходы, досрочные погашения и дефолты не учитываются.",
        ],
    )


def analyse_market(reference: dict, curves: tuple[DiscountCurve, ...], *, market: dict, source: str) -> dict:
    """Revalue the same deal and its scenarios on a MOEX snapshot."""
    record = reference["record"]
    if (record.get("currency_id") or "RUB").upper() != "RUB":
        raise ValueError("Кривые MOEX доступны для сделок в RUB.")
    if as_date(record["report_dttm"]).isoformat() != market["curve_date"]:
        raise ValueError("Дата снимка MOEX должна совпадать с датой оценки сделки.")

    options = CalculationOptions(**reference["options"])
    result, _ = _analyse_curves(record, options, curves)
    base_id = curves[0].id
    for scenario in result["scenarios"]:
        base_delta = D(str(scenario["delta"][base_id]["total"]))
        scenario["curve_interaction"] = {
            curve_id: float(D(str(delta["total"])) - base_delta)
            for curve_id, delta in scenario["delta"].items()
        }

    scenario_balanced = all(
        abs(round(delta["total"] - delta["interest"] - delta["principal"], 2)) <= 0.01
        for scenario in result["scenarios"] for delta in scenario["delta"].values()
    )
    curve_balanced = all(
        abs(round(change["delta"] - sum(group["value"] for group in change["groups"]), 2)) <= 0.03
        for change in result["curve_changes"]
    )
    return dict(
        source=dict(file=source, sheet="1 сделка"),
        market=market,
        **result,
        checks=[
            dict(id="scenario-legs", label="Разложение ΔPV на тело и проценты",
                 status="passed" if scenario_balanced else "warning",
                 detail="Сумма вкладов тела и процентов сверяется с ΔPV каждого сценария. Допуск округления — 1 копейка."),
            dict(id="curve-terms", label="Разложение ΔPV по срокам",
                 status="passed" if curve_balanced else "warning",
                 detail="Сумма вкладов групп сроков сверяется с ΔPV смены кривой. Допуск округления — 3 копейки."),
        ],
        assumptions=[
            "В каждом сценарии меняется один вход сделки, а кривая остаётся фиксированной. "
            "При сравнении кривых фиксируется исходный график платежей.",
            "В узлах используются дисконт-факторы MOEX. Между узлами линейно интерполируется непрерывная ставка. "
            "Каждый платёж дисконтируется на точный срок ACT/365, группировка по срокам используется в разложении.",
            "До первого узла действует ближайшая непрерывная ставка. Последняя дата платежа в пределах сетки — "
            f"{curves[0].buckets[-1].end(as_date(record['report_dttm'])):%d.%m.%Y}.",
        ],
    )


def _reference_checks(reference, base_calc, base_curve, report) -> list[dict]:
    rows = reference.get("payments") or []
    checks = []
    if rows:
        same = sum(1 for row, payment in zip(rows, base_calc.schedule.rows)
                   if base_curve.buckets[base_curve.bucket_index(report, payment.date)].label == row["bucket"])
        checks.append(dict(id="buckets", label="Назначение бакетов",
                           status="passed" if same == len(rows) == len(base_calc.schedule.rows) else "warning",
                           detail=f"Правило бакетов совпало с Excel в {same} из {len(rows)} платежей."))
    for key, curve_id, label in (("base_pv", "base", "PV базового сценария"), ("stress_pv", "stress", "PV стрессового сценария")):
        if key in reference:
            expected, actual = D(reference[key]), base_calc.valuations[curve_id].total
            difference = abs(actual - expected)
            checks.append(dict(id=key, label=label, status="passed" if difference <= TOLERANCE else "warning",
                               detail=f"Расчёт {fmt_money(_money(actual))}, Excel {fmt_money(_money(expected))}, "
                                      f"расхождение {difference:.6f} ₽.".replace(".", ",", 1)))
    return checks
