"""Check which passages the dashboard assistant can cite before any provider call."""
import unittest

from economic_capital.assistant_knowledge import (
    DOCUMENTS,
    conversation_reply,
    document,
    retrieve,
    terms,
)


class KnowledgeTests(unittest.TestCase):
    def test_workflows_and_definitions_are_distinct(self):
        examples = (
            ("overview", "Как поменять кривые дисконтирования?", "пару столбцов"),
            ("overview", "Что такое кривые?", "срок будущего платежа"),
            ("overview", "Что такое стресс?", "Стрессовая кривая"),
            ("overview", "Как выбрать другие даты?", "Сравнить даты"),
            ("overview", "Чем ПВ отличается от ДНПВ?", "на второй дате вычитают"),
            ("overview", "Почему dNPV отрицательный?", "ниже базовой"),
            ("data", "Где посмотреть ставку на 3 месяца?", "Кривые MOEX"),
            ("data", "Где переключить кривую?", "пару столбцов"),
            ("data", "Как добавить новые теноры?", "Конструктор кривых"),
            ("data", "Где менять теноры?", "Конструктор кривых"),
            ("data", "Как поменять сетку бакетов?", "Срок до"),
            ("generator", "Как сохранить сценарий в IRRBB Monitor?", "Сохранить в IRRBB Monitor"),
            ("data", "Можно применить пользовательскую кривую к портфелю?", "Дополнительный сценарий"),
            ("data", "Откуда кривые MOEX?", "команда 2"),
            ("data", "Почему нет котировок?", "хотя бы одну дату"),
            ("data", "Какие файлы нужны для сравнения?", "два CSV"),
            ("data", "Как заполнить идентификатор портфеля?", "64 символов"),
            ("data", "Какие обязательные столбцы нужны в файле?", "report_dttm"),
            ("deals", "Что такое бакеты?", "границе"),
            ("deals", "Что означает tenor?", "узла кривой"),
            ("deals", "Где посмотреть платежи по срокам?", "нажмите «По срокам»"),
            ("deals", "Как скачать расписание для сделки?", "Скачать график"),
            ("deals", "Что такое тело долга?", "основная сумма"),
            ("deals", "Как читать график платежей?", "проценты и остаток"),
            ("deals", "Поясни RGM", "дифференцированный"),
            ("factors", "Что означают взаимодействия факторов?", "двойной счёт"),
            ("factors", "Почему время влияет на dNPV?", "Течение времени"),
            ("factors", "Как связаны Shapley и SHAP?", "CatBoost + TreeSHAP"),
            ("factors", "Что значит остаток модели?", "Необъяснённый остаток"),
            ("factors", "Почему вклады не сходятся?", "округлённых"),
            ("factors", "Как найти вклад по сделке?", "Вклад по видам сделок"),
            ("generator", "Как воссоздать тестовый портфель?", "seed"),
            ("generator", "Как добавить депозиты?", "доли"),
            ("deals", "Что означает DF?", "Коэффициент дисконтирования"),
            ("deals", "Как интерполируются ставки между точками кривой?", "интерполируются коэффициенты"),
        )
        for view, question, excerpt in examples:
            with self.subTest(view=view, question=question):
                passages = retrieve(question, view)
                self.assertTrue(passages)
                self.assertIn(excerpt, passages[0].text)
                self.assertLessEqual(len(passages), 3)

    def test_screen_disambiguates_short_questions(self):
        self.assertIn("Шепли", retrieve("Что такое разложение?", "factors")[0].text)
        self.assertIn("Сделки и платежи", retrieve("Что такое разложение?", "deals")[0].text)
        self.assertEqual(terms("шепли шэпли Shapley"), {"shapley"})
        self.assertEqual(terms("ΔdNPV"), terms("изменение ДНПВ"))
        self.assertEqual(terms("PV, NPV, dNPV"), {"pv", "npv", "dnpv"})

    def test_incidental_words_and_unrelated_questions_get_no_evidence(self):
        for prompt in ("Как загрузить игру?", "Что значат числа в шапке?", "Прогноз погоды на завтра?",
                       "Объясни по-простому, без цифр", "А почему?", "Расскажи о себе", "Привет, брат"):
            with self.subTest(prompt=prompt):
                self.assertEqual(retrieve(prompt, "overview"), [])

    def test_only_user_documentation_is_indexed(self):
        for slug, (_, _, headings) in DOCUMENTS.items():
            with self.subTest(slug=slug):
                passages = document(slug)
                self.assertTrue(passages)
                if slug != "payments":  # Payment types come from rows of one table.
                    self.assertEqual({p.label for p in passages}, headings)
                for passage in passages:
                    self.assertEqual(passage.href, f"/api/assistant/documents/{slug}")
                    self.assertIsNone(passage.deal_id)
                    self.assertNotRegex(passage.text, r"https?://|/api/|\b(?:\d{1,3}\.){3}\d{1,3}\b|\.env|ECON_CAP_")

    def test_standalone_offline_dialogue_does_not_absorb_questions(self):
        for prompt, expected in (("привет брат", "Привет"), ("ало?", "Я здесь"), ("спасибо", "Пожалуйста"),
                                 ("Что ты умеешь?", "помощник")):
            with self.subTest(prompt=prompt):
                self.assertIn(expected, conversation_reply(prompt, "overview"))
        for question in ("Привет, почему dNPV упал?", "Спасибо, а где посмотреть сроки?", "Что ты можешь сказать о PV?"):
            self.assertIsNone(conversation_reply(question, "overview"))
