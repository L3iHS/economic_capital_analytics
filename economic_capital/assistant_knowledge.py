"""Retrieve small passages from the project's versioned methodology, with stable source IDs."""
from dataclasses import dataclass
from functools import lru_cache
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


def guidance(view: str, *, clarify: bool = False) -> str:
    if clarify:
        intro = "Мне не хватает данных, чтобы ответить. Уточните, какой показатель или раздел дашборда вас интересует."
    else:
        intro = ("Я помощник по дашборду. Могу сравнить показатели за две даты, объяснить PV и dNPV, "
                 "разобрать вклад факторов и сделок или подсказать, как загрузить данные.")
    return f"{intro}\n\nНапример, на этом экране можно спросить «{_EXAMPLES[view]}»"


def conversation_reply(question: str, view: str) -> str | None:
    """Only standalone social turns can skip the calculation and provider."""
    text = " ".join(re.findall(r"\w+", question.casefold().replace("ё", "е")))
    greeting = re.match(r"^(?:привет|здравствуй(?:те)?|добрый (?:день|вечер)|доброе утро|приветствую)\b", text)
    if greeting:
        text = text[greeting.end():].strip()
        if not text:
            return "Здравствуйте! " + guidance(view)
    if text in {"спасибо", "большое спасибо", "спасибо большое", "благодарю"}:
        return "Пожалуйста!"
    if re.fullmatch(r"(?:(?:а|скажи|расскажи|подскажи|пожалуйста) )*(?:кто ты(?: такой)?|что (?:ты )?(?:умеешь|можешь)(?: делать)?|"
                    r"чем (?:ты )?можешь (?:мне )?помочь|какие (?:у тебя|твои) (?:возможности|функции)|"
                    r"расскажи о себе|помощь)", text):
        return guidance(view)
    return None


# Section boundaries exclude worked examples and instructions for historical UI versions.
DOCUMENTS = {
    "dnpv": ("docs/development/portfolio-dnpv.md", "Факторы и взаимодействия", {
        "Задача 3. Факторы и взаимодействия", "Прямой расчёт и модель", "PV и dNPV",
    }),
    "inputs": ("docs/development/portfolio-dnpv.md", "Загрузка срезов и генератор", {"Загрузка срезов и генератор", "Источники кривых"}),
    "schedule": ("docs/development/portfolio-dnpv.md", "Как читать график платежей", {"Как читать график платежей"}),
    "valuation": ("docs/development/valuation.md", "Правила расчёта PV", {"Правила расчёта"}),
    "discounting": ("docs/learning/cashflows/discounting.md", "Дисконтирование", {"Дисконтирование: сколько стоят будущие платежи"}),
    "payments": ("docs/learning/cashflows/payments.md", "Графики платежей", {"Три способа погашения"}),
}


@dataclass(frozen=True)
class Evidence:
    label: str
    text: str
    href: str | None = None


@lru_cache
def document(slug: str) -> tuple[Evidence, ...]:
    path, title, sections = DOCUMENTS[slug]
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
                label = title if header.startswith("Задача ") else header
                if paragraph.startswith("|"):
                    label = row.split(" — ", 1)[0]
                entries.append(Evidence(label, " ".join(row.split())[:900], f"/api/assistant/documents/{slug}"))
    return tuple(entries)


_STOP = set(("что как какой какие какая такое это чем для вот при этой этом есть мне про почему объясни "
             "покажи пожалуйста привет здравствуйте расскажи подскажи скажи можешь").split())


def terms(text: str) -> set[str]:
    return {word[:5] for word in re.findall(r"[a-zа-яё]+", text.casefold().replace("ё", "е"))
            if word not in _STOP and (len(word) > 2 or word in ("pv", "id"))}


def retrieve(question: str, view: str) -> list[Evidence]:
    query = terms(question)
    if any(term.startswith("файл") for term in query):
        query.add("csv")
    ranked = []
    for slug in DOCUMENTS:
        for passage in document(slug):
            words = terms(passage.text)
            matches = len(query & words)
            heading = len(query & terms(passage.label))
            if not heading and matches == 1 and len(query) > 2 and "csv" not in query & words:
                # A single incidental word in a paragraph is not a relevant answer.
                continue
            score = matches + 2 * heading
            # Prioritize workflow documentation on the two input screens.
            if score and view in ("data", "generator") and slug == "inputs":
                score += 3
                if view == "generator" and "Генератор создаёт" in passage.text:
                    score += 2
            if score:
                ranked.append((score, passage))
    ranked.sort(key=lambda row: -row[0])
    return [passage for _, passage in ranked[:2]]
