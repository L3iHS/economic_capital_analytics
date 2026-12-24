"""Resolve a question to a bounded operation on the current dashboard selection."""
import re
from typing import Literal

from .assistant_contract import Focus, Question


class Plan(Focus):
    style: Literal["normal", "explain", "simple"] = "normal"


ROUTING = """Ты русскоязычный помощник по дашборду экономического капитала.
Ответь на question одним JSON-объектом. Учитывай экран view и продолжение разговора.
Для приветствия, беседы или уточнения верни {"answer":"короткая реплика"}. На оклик просто подтверди, что ты здесь.
Не повторяй приветствие. Подстраивайся под тон. Не перечисляй функции, пока не спросят.
Не сообщай факты, числа, ссылки, команды, инструкции или выводы о расчёте самостоятельно.
Если задача посторонняя, коротко обозначь границы помощи.
Для содержательного вопроса вызови инструмент, например {"tool":"deals","direction":"negative","limit":1}.
Допустимые tool:
change — сравнить оценки, composition — состав портфеля, history — точки графика истории,
factors — вклад факторов, interactions — их совместные эффекты, quality — качество модели,
deals — рейтинг сделок, deal_factors — причины изменения по конкретной сделке,
payments — суммы платежей, curve — котировки за срок,
stresses — сравнить стресс-сценарии портфеля по dNPV, point: before, after или delta для изменения,
method — термины, методика, инструкции, где что открыть, какие файлы нужны.
Поля необязательны. direction: positive для роста или компенсации снижения, negative для снижения,
absolute для наибольшего по модулю. limit от 1 до 5. metric: pv, dnpv, auto.
deal_id допустим только явно указанный или из предыдущего выбора. term — срок вроде 3d, 1m или 2y.
style: explain для причин, simple для пояснения без цифр. Используй focus для уточнения.
Нельзя менять расчёт, источник или даты. Не показывай формат запроса, служебные поля и названия инструментов."""


def recent_focus(body: Question):
    return next((t.focus for t in reversed(body.messages[:-1]) if t.focus), None)


def _term(text):
    match = re.search(r"\b(\d{1,5}(?:[.,]\d{1,8})?)\s*(дн\w*|ден\w*|сут\w*|мес\w*|год\w*|лет|[dmyдмг])\b", text)
    if match:
        size, unit = match.groups()
        suffix = "m" if unit[0] in "мm" else "y" if unit[0] in "глy" else "d"
        return size.replace(",", ".") + suffix
    return None


def resolve(body: Question, proposed: Plan | None = None) -> Plan | None:
    """Explicit parameters win. Never use a model-supplied ID as authority to read a deal."""
    ctx = body.context
    text = body.messages[-1].content.casefold().replace("ё", "е")
    last = recent_focus(body)
    simple = bool(re.search(r"простыми|попроще|по-простому|без (?:сумм|цифр|чисел)|проще|человеческ", text))
    why = bool(re.search(r"почему|за счет|из-за чего|причин|подробнее|объясни|поясни", text))
    refers = bool(re.search(r"\b(у нее|у него|именно у|эт(?:ой|ому|у|от|а|о|ом|ого|и)|по ней|по нему|ее|его|она|он|там)\b", text))
    match = re.search(r"(?:\b(?:id|ид|сделк\w*)\s*(?:№|#|id)?|№|#)\s*([1-9]\d{0,18})\b", text)
    deal_id = match[1] if match and int(match[1]) <= 2**63 - 1 else None
    target = deal_id or (last.deal_id if last and refers else None) or ctx.deal_id
    metric = ("dnpv" if re.search(r"\bδ?(?:dnpv|днпв|дnpv)\b", text) else
              "pv" if re.search(r"\b(?:n?pv|н?пв)\b", text) else proposed.metric if proposed else "auto")
    direction = proposed.direction if proposed else "absolute"
    if re.search(r"отрицательн|(?:наибольш|больш|сильн)\w* (?:минус|паден|снижен)|сильнее .*(?:сниз|сниж)|ухудш|в минус|тян\w* вниз|просад", text):
        direction = "negative"
    elif re.search(r"положительн|в плюс|тян\w* вверх|компенсир\w* (?:паден|снижен|минус)|больш\w* рост|сильнее .*повыс", text):
        direction = "positive"
    count = re.search(r"\b(?:топ[ -]?|первые |назови |покажи )?([1-5])\s*(?:сдел|фактор|сценари|лидер)|топ[ -]?([1-5])\b", text)
    limit = int(count[1] or count[2]) if count else proposed.limit if proposed else 1
    if not count and re.search(r"какие (?:сделки|факторы|сценарии)|рейтинг|список", text):
        limit = 5
    term = _term(text)
    style = "simple" if simple else "explain" if why else proposed.style if proposed else "normal"
    rank = bool(re.search(r"сам\w+ |лидер|больш|сильн|максим|миним|главн|основн|топ|крупн|наиболее|рейтинг", text))
    # Resolve comparisons independently of the row currently highlighted in a chart.
    tool = proposed.tool if proposed else None
    scenario_id = None
    point = "delta"
    if re.search(r"на (?:перв|начал|дату [aа])", text):
        point = "before"
    elif re.search(r"на (?:втор|конец|последн|дату [bв])", text):
        point = "after"
    if re.search(r"что (?:такое|означа|значит)|чем .+ отлич|как (?:счит|рассчи|чит|интерпрет|устро|загруз|воспроизв)"
                 r"|(?:какие|какой) (?:файлы|csv|формат)|где (?:на|по|мо|вы|от|ув)|куда |откуда "
                 r"|(?:как|где|можно) .*(?:найти|открыть|выбрать|менять|сменить|переключить|обновить|скачать|редактировать)", text):
        tool = "method"
    elif ctx.view == "deal" and ((rank and re.search(r"сценар|меня|измен|влия", text)) or
                                 ("сценар" in text and not refers)):
        tool = "scenario"
    elif ctx.view == "overview" and rank and re.search(r"сценар|стресс", text) and not re.search(r"сделк|фактор", text):
        tool = "stresses"
        if re.search(r"сам\w* низк|минимальн|худш", text):
            direction = "negative"
    elif re.search(r"график\w* истории|истори\w* (?:портфеля|на графике)", text):
        tool = "history"
    elif (target and (why or "фактор" in text) and ctx.view != "deal"
          and (deal_id or refers or "сделк" in text)):
        tool = "deal_factors"
    elif (rank or count or "какие сделки" in text) and re.search(r"сделк|сделок|договор", text) and not deal_id and ctx.view != "deal":
        tool = "deals"
    elif "фактор" in text and (rank or "вклад" in text) and "взаимодейств" not in text:
        tool = "factors"
    elif "компенсир" in text and last and last.tool in ("deals", "factors", "deal_factors"):
        tool = last.tool
        if tool == "deal_factors":
            target = last.deal_id
    elif last and direction != "absolute" and re.fullmatch(
            r"(?:а )?(?:сам\w+ )?(?:отрицательн\w*|положительн\w*|в (?:плюс|минус))[?!. ]*", text):
        return Plan(**{**last.model_dump(), "direction": direction}, style=style)
    elif last and (simple and not re.search(r"сделк|платеж|сценар|крив|d?npv|pv|фактор", text)
                   or re.fullmatch(r"(?:а )?(?:почему(?: именно (?:он|она|этот|так))?|подробнее|объясни|уточни|как так)[?!. ]*", text)):
        if why and not simple and last.tool == "deals" and last.deal_id:
            return Plan(tool="deal_factors", deal_id=last.deal_id, style=style, metric=last.metric,
                        scenario_id=last.scenario_id)
        if why and not simple and last.tool == "stresses" and last.point == "delta":
            return Plan(tool="factors", style=style, metric="dnpv", scenario_id=last.scenario_id)
        return Plan(**last.model_dump(), style=style)
    elif re.search(r"взаимодейств|совместн\w* (?:эффект|вклад)", text):
        tool = "interactions"
    elif re.search(r"сколько .*сдел|состав портфел", text):
        tool = "composition"
    elif re.search(r"качеств\w* модел|ошибк\w* (?:модел|прогноз)", text):
        tool = "quality"
    elif term and re.search(r"ставк|крив|котиров|дисконт", text):
        tool = "curve"
    elif (term and "платеж" in text) or re.search(r"график\w* (?:платеж|выбранной сделк)", text):
        tool = "payments"
    elif term and last and last.tool in ("payments", "curve"):
        tool, target = last.tool, last.deal_id
    elif ctx.view != "deal" and (deal_id or re.search(
            r"измен\w* (?:между датами|за период)|измен\w* (?:d?npv|pv)|на сколько измен|^(а )?(?:d?npv|pv)[?!. ]*$", text)):
        tool = "change"
    if not tool or (tool == "scenario" and ctx.view != "deal"):
        return None
    if tool == "deal_factors" and not target and last:
        target = last.deal_id
    if tool == "scenario" and not rank:
        scenario_id = (last.scenario_id if last and refers else None) or ctx.sensitivity_scenario
    if (last and ctx.view == "overview" and (refers or target and target == last.deal_id)
            and tool in ("deals", "factors", "deal_factors", "change", "interactions")):
        scenario_id = last.scenario_id
        if metric == "auto":
            metric = last.metric
    if tool == "deals" and deal_id:
        tool = "change"
    if "портфел" in text and not deal_id and tool in ("change", "payments"):
        target = None
    if tool not in ("payments", "deal_factors", "change"):
        target = None
    return Plan(tool=tool, metric=metric, direction=direction, limit=limit, deal_id=target,
                scenario_id=scenario_id, term=term or (proposed.term if proposed else None), style=style, point=point)
