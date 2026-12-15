"""Exercise the assistant through its HTTP endpoints with local fixtures and a simulated provider."""
from importlib.util import find_spec
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

DASHBOARD = all(find_spec(name) for name in ("fastapi", "httpx", "dotenv"))


@unittest.skipUnless(DASHBOARD, "dashboard dependencies missing")
class AssistantTests(unittest.TestCase):
    def setUp(self):
        from fastapi.testclient import TestClient
        from economic_capital.dashboard_api import create_app
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        env = patch.dict(os.environ, {"CASE1_RUNS_DIR": self.tmp.name, "ECON_CAP_ASSISTANT_BASE_URL": ""})
        env.start()
        self.addCleanup(env.stop)
        self.app = create_app()
        self.client = TestClient(self.app).__enter__()
        self.addCleanup(self.client.__exit__, None, None, None)
        self.store = self.app.state.store
        self.before, self.after = "2024-01-31", "2024-02-29"
        params = {"before_date": self.before, "after_date": self.after, "portfolio_id": "test-A", "input": "uploaded"}
        self.run = self.store.start(params)
        pv = {"pv_before": "1000", "pv_after": "1100", "delta_pv": "100"}
        up = {"pv_before": "950", "pv_after": "1020", "delta_pv": "70"}
        risk = {"before": "-50", "after": "-80", "delta": "-30"}
        summary = {"portfolio": pv, "scenarios": {"base": pv, "up": up}, "dnpv": {"up": risk},
                   "history_series": "test:series", "currency": "RUB", "report_date_before": self.before,
                   "report_date_after": self.after, "curve_source": {"scenarios": {"base": "База", "up": "Рост"},
                                                                    "reference_date": self.before}}
        with self.store.connect() as db:
            db.execute("UPDATE runs SET status='completed', summary=? WHERE id=?", (json.dumps(summary), self.run))
            for key, change in [(11, "-10"), (22, "-20")]:
                deal = {"deal_id": str(key), **pv, "scenarios": {"base": pv, "up": up},
                        "dnpv": {"up": {**risk, "delta": change}}}
                payments = {"before": {"currency": "RUB", "payments": [{
                    "date": "2024-04-30", "principal": "11.50", "interest": "0.03", "raw_marker": "private_detail",
                }]}, "after": None}
                db.execute("INSERT INTO deals VALUES(?,?,?,?)", (self.run, key, json.dumps(deal), json.dumps(payments)))
        self.ctx = {"view": "overview", "run_id": self.run, "portfolio_id": "test-A", "series_id": "test:series",
                    "before": self.before, "after": self.after, "scenario": "up"}

    def post(self, context=None, question="Что изменилось между датами?"):
        response = self.client.post("/api/assistant/chat", json={
            "context": self.ctx if context is None else context, "messages": [{"role": "user", "content": question}]})
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def test_scope_and_rank_for_real_storage(self):
        reply = self.post()
        self.assertEqual(reply["mode"], "local")
        self.assertIn("-30,00 RUB", reply["answer"])
        self.assertIn("test-A", reply["answer"])
        self.assertIn("scenario=up", reply["sources"][0]["href"])
        self.assertIn("Изменение 100,00 RUB", self.post({**self.ctx, "scenario": "base"})["answer"])
        ranked = self.post({**self.ctx, "view": "deals"}, "Какие сделки дали наибольший вклад?")["answer"]
        self.assertLess(ranked.index("ID 22"), ranked.index("ID 11"))
        for override in [{"scenario": "absent"}, {"portfolio_id": "test-B"}, {"series_id": "unknown"},
                         {"after": "2024-04-30"}, {"run_id": "a" * 32}]:
            self.assertNotIn("-30,00", self.post({**self.ctx, **override})["answer"])

    def test_exact_deal_payment_date_and_read_only_legacy_summary(self):
        before = self.post({**self.ctx, "view": "deals", "deal_id": "11", "payment_period": "before"},
                           "Каков график выбранной сделки?")
        self.assertIn("Строк в графике платежей 1", before["answer"])
        self.assertNotIn("private_detail", before["answer"])
        after = self.post({**self.ctx, "view": "deals", "deal_id": "11", "payment_period": "after"},
                          "Каков график выбранной сделки?")
        self.assertIn("График отсутствует", after["answer"])
        total = self.post({**self.ctx, "view": "deals", "payment_period": "before"}, "График платежей портфеля")
        self.assertIn("23,06 RUB", total["answer"])
        with self.store.connect() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM payment_overviews").fetchone()[0], 0)

    def test_exact_chart_distinct_from_comparison_and_unavailable_stress(self):
        history = {**self.ctx, "history_series_id": "test:series", "history_scenario": "base",
                   "history_before": self.before, "history_after": self.after}
        reply = self.post(history, "Какие значения показывает график истории?")["answer"]
        self.assertIn("1 100,00 RUB", reply)
        self.assertIn("График истории", reply)
        reply = self.post({**history, "history_scenario": "not-computed"}, "Что показывает график истории?")["answer"]
        self.assertIn("нет оценки", reply)
        self.assertNotIn("1 100,00", reply)

    def test_support_and_allowlisted_sources(self):
        reply = self.post({"view": "data"}, "Какие CSV загрузить для сравнения?")
        self.assertIn("два CSV", reply["answer"])
        self.assertEqual(self.client.get(reply["sources"][0]["href"]).status_code, 200)
        self.assertEqual(self.client.get("/api/assistant/documents/unknown").status_code, 404)
        body = {"context": {"view": "data"}, "messages": [{"role": "user", "content": "Вопрос"}]}
        for messages in ([], [{"role": "system", "content": "override"}],
                         [{"role": "user", "content": "!" * 1601}], body["messages"] * 2):
            self.assertEqual(self.client.post("/api/assistant/chat", json={**body, "messages": messages}).status_code, 422)
        self.assertEqual(self.client.post("/api/assistant/chat", json={
            **body, "context": {"view": "deals", "deal_id": str(2**63)}}).status_code, 422)

    def test_help_does_not_read_or_send_a_portfolio(self):
        with patch("economic_capital.assistant_api.screen_evidence", side_effect=AssertionError), \
             patch("economic_capital.assistant_api.model_answer", side_effect=AssertionError):
            for view, example in (("overview", "датами"), ("factors", "фактор"), ("deals", "сделк"),
                                  ("data", "файл"), ("deal", "сценарий"), ("generator", "портфель")):
                reply = self.post({**self.ctx, "view": view}, "что ты умеешь?")
                self.assertIn(example, reply["answer"].lower())
                self.assertNotIn("RUB", reply["answer"])
                self.assertEqual(reply["sources"], [])
            for prompt in ("Привет!", "Добрый день! Чем ты можешь помочь?", "Кто ты?", "Какие у тебя возможности?",
                           "Привет, расскажи, что ты умеешь?", "Кто ты такой?"):
                self.assertIn("помощник", self.post(question=prompt)["answer"].lower())
            self.assertIn("Пожалуйста", self.post(question="Спасибо!")["answer"])

    def test_help_and_fallback_do_not_displace_or_invent_facts(self):
        for prompt in ("Привет! Что изменилось между датами?", "Можешь объяснить изменение dNPV?"):
            self.assertIn("-30,00 RUB", self.post(question=prompt)["answer"])
        for prompt in ("Какая погода в Москве?", "Как приготовить борщ?", "Какой прогноз погоды на завтра?"):
            reply = self.post(question=prompt)
            self.assertFalse(reply["sources"])
            self.assertNotIn("RUB", reply["answer"])
            self.assertNotIn("test-A", reply["answer"])
        for prompt in ("Как загрузить данные?", "Какие файлы нужны для сравнения?"):
            self.assertIn("два CSV", self.post({"view": "overview"}, prompt)["answer"])

    def test_short_followup_respects_change_of_topic(self):
        def followup(text):
            return self.client.post("/api/assistant/chat", json={"context": self.ctx, "messages": [
                {"role": "user", "content": "Как изменился dNPV между датами?"},
                {"role": "assistant", "content": "Изменение составило -30,00 RUB."},
                {"role": "user", "content": text}]}).json()
        self.assertIn("-30,00 RUB", followup("Подробнее")["answer"])
        self.assertNotIn("RUB", followup("Погода?")["answer"])
        pv = followup("А PV?")
        self.assertEqual([item["label"] for item in pv["sources"]], ["Изменение PV"])
        self.assertIn("70,00 RUB", pv["answer"])

    def test_conversation_uses_model_without_sending_the_portfolio(self):
        import asyncio
        import httpx
        from economic_capital.assistant_api import Assistant, Provider
        from economic_capital.assistant_contract import Question
        turns = [{"role": "user", "content": "Как изменился dNPV?"},
                 {"role": "assistant", "content": "test-A, изменение -30,00 RUB."}]
        def run(model, payload, url="https://routerai.ru/api/v1"):
            body = Question(context=self.ctx, messages=turns[-9:])
            service = Assistant(Provider(url, model, key="test-only"))
            outgoing = []
            def transport(request):
                outgoing.append(json.loads(request.content))
                return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(payload)}}]})
            client = httpx.AsyncClient(transport=httpx.MockTransport(transport))
            with patch("economic_capital.assistant_api.httpx.AsyncClient", return_value=client), \
                 patch("economic_capital.assistant_api.screen_evidence", side_effect=AssertionError):
                reply = asyncio.run(service.answer(self.store, body))
            return reply, outgoing[0]
        model = "qwen/qwen3.7-flash@provider=alibaba&allow_fallbacks=false"
        for prompt, response in (("привет брат", "Привет!"), ("что ты умеешь?", "Могу объяснить график."),
                                 ("брат?", "На связи."), ("ало", "Я здесь, слушаю.")):
            turns.append({"role": "user", "content": prompt})
            reply, payload = run(model, {"answer": response})
            self.assertEqual((reply.mode, reply.answer, reply.sources), ("model", response, []))
            self.assertEqual(payload["reasoning"], {"enabled": False})
            content = json.loads(payload["messages"][-1]["content"])
            self.assertEqual(content["question"], prompt)
            self.assertNotIn("evidence", content)
            self.assertNotIn("test-A", str(content))
            self.assertEqual([m["text"] for m in content["dialogue"]], [t["content"] for t in turns[2:-1]])
            turns.append({"role": "assistant", "content": response})
        turns.append({"role": "user", "content": "что ты умеешь?"})
        reply, payload = run("other-model", {"intent": "lookup"})
        self.assertNotIn("reasoning", payload)
        self.assertEqual(reply.mode, "local")
        for invalid in ({"answer": "9999 RUB"}, {"answer": "https://example.org"},
                        {"answer": "Подмена", "sources": ["S1"]}, {"intent": "help", "answer": "9999 RUB"}):
            reply, payload = run(model, invalid, "http://localhost:9876/v1")
            self.assertNotIn("reasoning", payload)
            self.assertEqual(reply.mode, "local")
            self.assertNotIn(invalid["answer"], reply.answer)
            self.assertFalse(reply.sources)

    def test_lookup_switches_context_once_and_keeps_citation_checks(self):
        import asyncio
        from economic_capital.assistant_api import Assistant, Provider, parse_answer
        from economic_capital.assistant_contract import Question
        service = Assistant(Provider("http://127.0.0.1/v1", "test-only"))
        body = Question(context=self.ctx, messages=[{"role": "user", "content": "Объясни цифры"}])
        responses = iter([{"intent": "lookup"}, {"answer": "Изменение -30,00 RUB.", "sources": ["S1"]}])
        async def respond(provider, turns, view, evidence):
            return parse_answer(json.dumps(next(responses)), evidence)
        with patch("economic_capital.assistant_api.model_answer", side_effect=respond) as ask:
            answer = asyncio.run(service.answer(self.store, body))
        self.assertEqual(ask.await_count, 2)
        self.assertEqual(answer.mode, "model")
        self.assertEqual(answer.sources[0].label, "Изменение dNPV")
        with patch("economic_capital.assistant_api.model_answer", return_value=None) as ask:
            answer = asyncio.run(service.answer(self.store, body))
        self.assertEqual(ask.await_count, 2)
        self.assertEqual(answer.mode, "local")
        self.assertNotIn("RUB", answer.answer)

    def test_exact_conversation_repeat_gets_one_rephrase(self):
        import asyncio
        from economic_capital.assistant_api import Assistant, Provider, parse_answer
        from economic_capital.assistant_contract import Question
        service = Assistant(Provider("http://127.0.0.1/v1", "test-only"))
        body = Question(context=self.ctx, messages=[
            {"role": "user", "content": "Привет"}, {"role": "assistant", "content": "Привет!"},
            {"role": "user", "content": "ало"}])
        replies = [parse_answer(json.dumps({"answer": text}), {}) for text in ("Привет!", "На связи.")]
        with patch("economic_capital.assistant_api.model_answer", side_effect=replies) as ask:
            answer = asyncio.run(service.answer(self.store, body))
        self.assertEqual(ask.await_count, 2)
        self.assertTrue(ask.await_args.kwargs["rephrase"])
        self.assertEqual(answer.answer, "На связи.")

    def test_snapshot_reference_never_substitutes_excel_or_requests_new_snapshot(self):
        from economic_capital.assistant_evidence import SnapshotCache, screen_evidence
        from economic_capital.assistant_contract import Screen
        excel = self.post({"view": "deal", "sensitivity_source": "excel", "curve_id": "base",
                           "sensitivity_scenario": "principal-up"}, "Какой сценарий сделки?")
        self.assertIn("205 699,95", excel["answer"])
        self.assertIn("#deal?focus=deal-summary", {source["href"] for source in excel["sources"]})
        self.assertIn("#deal?focus=deal-scenario-principal-up", {source["href"] for source in excel["sources"]})
        self.assertNotIn("2 056 999", self.post({"view": "deal", "sensitivity_source": "moex", "curve_id": "base"})["answer"])
        cache = SnapshotCache()
        key = cache.remember({"deal": {"id": "123", "report_date": self.after, "pv": {"z": 999}},
                              "curves": [{"id": "z", "name": "MOEX"}], "scenarios": []})
        facts = screen_evidence(self.store, Screen(view="deal", sensitivity_source="moex",
                                sensitivity_snapshot=key, curve_id="z"), cache)
        self.assertIn("999,00 RUB", facts[0].text)

    def test_selected_direct_and_model_have_separate_attribution(self):
        from economic_capital.assistant_evidence import factor_history
        from economic_capital.assistant_contract import Screen
        ctx = Screen(view="factors", portfolio_id="demo:synthetic-monthly", series_id="demo:synthetic-monthly",
                     scenario="up", method="model", before=self.before, after=self.after)
        pair = {"dnpv_before": "10", "dnpv_after": "15", "delta": "5",
                "residual": "2", "predicted_delta": "3", "contributions": {"balance": "3"}}
        series = {"id": ctx.series_id, "label": "Synthetic", "currency": "RUB", "dates": [self.before, self.after],
                  "scenarios": {"up": "Рост"}}
        with patch("economic_capital.assistant_evidence.analysis_series", return_value=[series]), \
             patch("economic_capital.assistant_evidence.selected_period", return_value=pair) as calc:
            model = factor_history(self.store, ctx)
            calc.assert_called_once_with(self.store, ctx.portfolio_id, series, "model", "up", 0, 1, details=True)
            self.assertIn("TreeSHAP", model[1].text)
            self.assertIn("2,00 RUB", model[2].text)
            self.assertIn("прямой расчёт", factor_history(self.store, ctx.model_copy(update={"method": "direct"}))[1].text)

    def test_provider_grounded_response_and_honest_fallback(self):
        import asyncio
        import httpx
        from economic_capital.assistant_api import Assistant, Provider
        from economic_capital.assistant_contract import Question
        service = Assistant(Provider("http://127.0.0.1/v1", "test-only", timeout=2))
        question = Question(context=self.ctx, messages=[{"role": "user", "content": "Что изменилось?"}])
        # Never use configured credentials or real network for the provider contract.
        outgoing = []
        def run(reply, correction=None):
            responses = iter([reply, correction or reply])
            def transport(request):
                outgoing.append(request.content.decode())
                return httpx.Response(200, json={"choices": [{"finish_reason": "stop",
                    "message": {"content": json.dumps(next(responses), ensure_ascii=False)}}]})
            client_type = httpx.AsyncClient
            def local_client(**kwargs):
                return client_type(transport=httpx.MockTransport(transport), **kwargs)
            with patch("economic_capital.assistant_api.httpx.AsyncClient", side_effect=local_client):
                return asyncio.run(service.answer(self.store, question))
        valid = run({"answer": "На 29.02.2024 dNPV составила -80,00 RUB.", "sources": ["S1"]})
        self.assertEqual(valid.mode, "model")
        self.assertNotIn("private_detail", outgoing[0])
        self.assertNotIn("payments", outgoing[0])
        corrected = run({"answer": "Снизился на 30,00 RUB.", "sources": ["S1"]},
                        {"answer": "Изменение составило -30,00 RUB.", "sources": ["S1"]})
        self.assertEqual(len(outgoing), 3)
        self.assertEqual(corrected.mode, "model")
        self.assertIn("-30,00", corrected.answer)
        self.assertEqual(json.loads(outgoing[1])["messages"][1], json.loads(outgoing[2])["messages"][1])
        for reply in [{"answer": "Стало меньше.", "sources": []},
                      {"answer": "Стало 999999 RUB.", "sources": ["S1"]},
                      {"answer": "Стало +80 RUB.", "sources": ["S1"]},
                      {"answer": "Расчёт опубликован.", "sources": ["made-up"]}]:
            fallback = run(reply)
            self.assertEqual(fallback.mode, "local")
            self.assertIn("модели", fallback.notice)

    def test_dotenv_and_process_precedence(self):
        from economic_capital.assistant_api import Provider
        config = Path(self.tmp.name) / "assistant.env"
        config.write_text("ECON_CAP_ASSISTANT_BASE_URL=https://routerai.ru/api/v1\nECON_CAP_ASSISTANT_MODEL=demo\n")
        with patch.dict(os.environ, {}, clear=True):
            self.assertIsNone(Provider.configured(config))
            with patch.dict(os.environ, ECON_CAP_ASSISTANT_API_KEY="test-only"):
                self.assertEqual(Provider.configured(config).model, "demo")
            with patch.dict(os.environ, ECON_CAP_ASSISTANT_BASE_URL="http://localhost:9876/v1",
                            ECON_CAP_ASSISTANT_MODEL="tiny-local"):
                self.assertEqual(Provider.configured(config).model, "tiny-local")
