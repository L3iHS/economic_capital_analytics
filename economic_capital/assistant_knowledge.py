"""Retrieve small passages from the project's versioned methodology, with stable source IDs."""
from collections import Counter
from dataclasses import dataclass
from functools import lru_cache
from math import fsum, log
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]

_EXAMPLES = {
    "overview": "Как изменился PV между датами?",
    "factors": "Какой фактор сильнее всего повлиял на изменение dNPV?",
    "deals": "Какие сделки дали наибольший вклад в изменение портфеля?",
    "data": "Какие файлы нужны для сравнения двух дат?",
    "deal": "Какой сценарий сильнее всего меняет PV сделки?",
    "generator": "Как повторно создать такой же тестовый портфель?",
}


CAPABILITIES = (
    "сравнение двух дат", "объяснение PV и dNPV", "вклад факторов и сделок",
    "помощь с загрузкой данных и генератором", "пояснения к кривым и графикам платежей",
)


def guidance(view: str, *, clarify: bool = False) -> str:
    if clarify:
        return "Что именно на дашборде разберём?"
    return ("Я помощник по дашборду. Могу сравнить даты, объяснить показатели и показать вклад сделок."
            f"\n\nНапример, «{_EXAMPLES[view]}»")


def conversation_reply(question: str, view: str) -> str | None:
    """Return a fallback only for standalone turns that need no calculation."""
    text = " ".join(re.findall(r"\w+", question.casefold().replace("ё", "е")))
    greeting = re.match(r"^(?:привет|здравствуй(?:те)?|добрый (?:день|вечер)|доброе утро|приветствую)\b", text)
    if greeting:
        text = text[greeting.end():].strip()
        if text in {"", "брат", "друг", "помощник", "бот"}:
            return "Привет! Я помощник по дашборду. Что разберём?"
    if re.fullmatch(r"(?:а+л+о+|эй|брат|ты (?:тут|здесь|на связи))", text):
        return "Я здесь, слушаю."
    if text in {"спасибо", "большое спасибо", "спасибо большое", "благодарю"}:
        return "Пожалуйста!"
    if re.fullmatch(r"(?:(?:а|скажи|расскажи|подскажи|пожалуйста) )*(?:кто ты(?: такой)?|что (?:ты )?(?:умеешь|можешь)(?: делать)?|"
                    r"чем (?:ты )?можешь (?:мне )?помочь|какие (?:у тебя|твои) (?:возможности|функции)|"
                    r"расскажи о себе|помощь)", text):
        return guidance(view)
    return None


# Only index user-facing sections. Sections about deployment and worked examples
# can otherwise supply internal URLs or figures unrelated to the selected run.
_GUIDE = "docs/development/assistant-guide.md"
DOCUMENTS = {
    "dnpv": ("docs/development/portfolio-dnpv.md", "Расчёт dNPV", {"PV и dNPV"}),
    "inputs": (_GUIDE, "Загрузка срезов", {
        "Загрузка данных портфеля и сравнение файлов", "Срез и идентификатор портфеля",
        "Формат CSV, типы сделок и обязательные поля",
    }),
    "generator": (_GUIDE, "Генератор портфеля", {"Генератор и воспроизводимость",
                                               "Состав и параметры генератора кредитов и депозитов"}),
    "curves": (_GUIDE, "Кривые и ставки", {
        "Источники кривых дисконтирования MOEX и Excel", "Просмотр кривых MOEX и ставок по тенорам",
        "Базовая кривая, стресс-сценарии и ставка дисконтирования", "Почему нет котировок",
        "Как добавить и менять теноры, сетку бакетов и ставки в конструкторе",
        "Как задать свои бакеты и рассчитать пользовательскую кривую",
        "Как загрузить и сохранить пользовательский сценарий в IRRBB Monitor",
        "Применение пользовательской кривой к портфелю и обновление котировок",
    }),
    "overview": (_GUIDE, "Обзор портфеля", {"Как переключить кривую дисконтирования или стресс-сценарий",
                                          "Выбор дат для сравнения и история портфеля", "Почему dNPV отрицательный"}),
    "terms": (_GUIDE, "Сроки и графики", {
        "Тенор, бакет и границы интервалов", "Платежи по срокам кривой",
        "Тело долга, проценты и сумма в таблице платежей", "Найти сделку и скачать график",
    }),
    "factors": (_GUIDE, "Факторы dNPV", {
        "Методы разложения dNPV", "Откуда берутся факторы в таблице", "Взаимодействия факторов и совместные эффекты",
        "Почему сумма вкладов факторов не сходится с итогом", "Новые и выбывшие сделки", "Как найти вклад по сделке",
    }),
    "schedule": ("docs/development/portfolio-dnpv.md", "Как читать график платежей", {"Как читать график платежей"}),
    "valuation": (_GUIDE, "Правила расчёта PV", {"Разложение изменения PV по сделке",
                                               "Коэффициент дисконтирования DF", "Интерполяция между узлами"}),
    "discounting": ("docs/learning/cashflows/discounting.md", "Дисконтирование", {"Дисконтирование: сколько стоят будущие платежи"}),
    "payments": ("docs/learning/cashflows/payments.md", "Графики платежей", {"Три способа погашения"}),
}


@dataclass(frozen=True)
class Evidence:
    label: str
    text: str
    href: str | None = None
    deal_id: str | None = None
    meaning: str | None = None


@lru_cache
def document(slug: str) -> tuple[Evidence, ...]:
    path, _, sections = DOCUMENTS[slug]
    body = (ROOT / path).read_text(encoding="utf-8")
    entries = []
    for header, section in re.findall(r"^#{1,6} ([^\n]+)\n(.*?)(?=^#|\Z)", body, re.M | re.S):
        if header not in sections:
            continue
        section = re.sub(r"```.*?```", "", section, flags=re.S)
        for paragraph in re.split(r"\n\s*\n", section.strip()):
            if not paragraph or paragraph.startswith(("Например,", "Это пример")):
                continue
            rows = [paragraph]
            if paragraph.startswith("|"):
                rows = [" — ".join(cell.strip() for cell in row.strip("|").split("|"))
                        for row in paragraph.splitlines()[2:]]
            for row in rows:
                row = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", row)
                row = row.replace("`", "").replace("**", "")
                label = header
                if paragraph.startswith("|"):
                    label = row.split(" — ", 1)[0]
                entries.append(Evidence(label, " ".join(row.split())[:900], f"/api/assistant/documents/{slug}"))
    return tuple(entries)


_STOP = set("""
    что как какой какие какая каких каком какую какое когда меня такое это чем или для вот при этой этом есть
    мне про почему объясни покажи пожалуйста привет здравствуйте расскажи подскажи скажи можешь можно
    мой мои наша наш моего здесь означают означает значит нужно нужные нужны надо нужен
    самый всего сильнее такой без куда сейчас цифры только свой интересует тебя экран где другие другую
    эту тоже подробнее проще словами коротко просто простому его ответа всем между себе
""".split())

# Shared vocabulary for Russian inflections, UI labels and financial abbreviations.
# Keep distinct concepts (PV, NPV, dNPV and their changes) separate.
_FAMILIES = {
    "csv": ("файл", "цсв"), "excel": ("эксел",), "moex": ("мосбирж", "моекс"),
    "dnpv": ("днпв", "днпув"), "npv": ("нпв",), "pv": ("пв",),
    "shapley": ("шепл", "шэпл", "шапл"), "treeshap": ("тришап",),
    "catboost": ("катбуст", "кэтбуст"), "id": ("идентификатор", "номер"),
    "загруз": ("загруж", "импорт", "закач", "закину"), "выгруз": ("скач", "экспорт"),
    "ставк": ("ставок", "ставоч"), "крив": (), "котировк": ("котировок",),
    "платеж": ("выплат",), "сделк": ("сделок", "договор"),
    "вклад": ("влияни", "повлиял"), "взаимодейств": ("совместн", "парны"), "сход": ("совпада",),
    "переключ": ("изменить", "поменя", "сменить", "смена", "выбор", "выбира", "выбрать", "менять"),
    "источник": ("откуда", "поставщик"), "обнов": (), "редакт": ("добавить", "задать", "задав", "настроить"), "просмотр": ("посмотр", "увидеть"),
    "найт": ("отфильтр", "фильтр", "поиск"),
    "пользовательск": ("кастомн", "собственн"),
    "бакет": ("интервал", "bucket", "корзин"), "тенор": ("tenor", "узел", "узл"),
    "генератор": ("сгенер", "генерир", "генерац"), "синтет": ("тестов",),
    "воспроизв": ("повтор", "seed", "сид"), "график": ("расписани", "диаграмм"),
    "колонк": ("столбц", "полей", "поля"), "отрицат": ("минус",),
    "стресс": (), "интерполя": ("интерполир",), "сравн": ("сопостав",), "портфел": (),
    "время": ("времен",), "сценар": (),
}
_ALIASES = tuple((prefix, key) for key, prefixes in _FAMILIES.items()
                 for prefix in (prefixes if key.isascii() else (key, *prefixes)))
_ABBREVIATIONS = {"pv", "npv", "dnpv", "id", "df", "ann", "rgm", "simple", "catboost", "treeshap", "shapley", "csv", "moex"}
_ACTIONS = {"переключ", "загруз", "выгруз", "обнов", "редакт", "найт", "просмотр"}
_ENDINGS = re.compile(r"(?<=[а-я]{3})(?:иями|ами|ями|ому|ыми|его|ого|ой|ая|ые|ый|ам|ях|ов|ах|ям|ом|ей|ы|а|у|е|и|я)$")


def _normalize(word: str) -> str:
    if word in ("шап", "shap"):
        return "treeshap"
    if word in _ABBREVIATIONS or word.startswith("вкладк"):
        return word
    for prefix, root in _ALIASES:
        if word.startswith(prefix):
            return root
    return _ENDINGS.sub("", word)


def terms(text: str) -> set[str]:
    words = re.findall(r"[a-zа-я]+", text.casefold().replace("ё", "е").replace("δ", "изменение "))
    return {_normalize(word) for word in words if word not in _STOP and
            (len(word) >= 3 or word in _ABBREVIATIONS or word == "пв")}


_RELEVANT = {
    "data": {"inputs", "curves"}, "generator": {"generator", "curves"},
    "overview": {"overview", "dnpv"}, "factors": {"dnpv", "factors"},
    "deals": {"terms", "schedule", "payments", "valuation"}, "deal": {"valuation", "payments", "discounting"},
}


@lru_cache(maxsize=1)
def _index():
    # Binary term frequency avoids bias towards long or repetitive paragraphs.
    entries = []
    frequency = Counter()
    for slug in DOCUMENTS:
        for passage in document(slug):
            heading = terms(passage.label)
            words = terms(passage.text) | heading
            entries.append((slug, passage, heading, words))
            frequency.update(words)
    weights = {word: log(1 + len(entries) / count) for word, count in frequency.items()}
    return entries, weights


def retrieve(question: str, view: str) -> list[Evidence]:
    query = terms(question)
    if not query:
        return []
    entries, weights = _index()
    ranked = []
    for slug, passage, heading, words in entries:
        shared = query & words
        if not shared or (len(query) > 1 and shared <= _ACTIONS):
            continue
        if len(shared) == 1 and len(query) > 1 and not shared & (heading | _ABBREVIATIONS):
            continue
        score = fsum(weights[word] * (1.8 if word in heading else 1) for word in shared)
        if len(query) > 1 and query <= heading:
            score *= 1.2
        # A short glossary entry usually begins with the term it defines.
        if len(query) == 1 and shared & heading & terms(passage.text.partition(" ")[0]):
            score *= 1.4
        if query & _ACTIONS and not shared & _ACTIONS:
            score *= 0.6
        elif not query & _ACTIONS and heading & _ACTIONS:
            score *= 0.7
        if slug in _RELEVANT.get(view, ()):
            score *= 1.2
        ranked.append((score, passage))
    ranked.sort(key=lambda row: -row[0])
    return [p for score, p in ranked[:3] if score >= 0.7 * ranked[0][0]]
