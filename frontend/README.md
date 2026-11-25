# Клиент дашборда

Клиент дашборда на React, TypeScript и Vite. Для запуска рекомендован Node.js 24; в `package.json` также указана совместимость с Node.js 22.12 и новее в ветке 22.

```sh
cd frontend
npm ci
npm run dev
```

Vite выведет адрес приложения; сценарий запуска ограничивает сервер адресом `127.0.0.1:5173`.

Доступные проверки из `package.json`:

```sh
npm run typecheck
npm run lint
npm test
npm run build
npm run check
```

`check` последовательно запускает проверку типов, ESLint, тесты и production-сборку.

## Динамика NPV

Для расчёта портфеля запустите [стек Docker Compose](../README.md#docker-compose). В «Генераторе портфеля» можно подготовить пример с плоской ставкой. После завершения нажмите «Открыть в динамике NPV» и выберите сделку в результатах сравнения.

Для истории нескольких дат загрузите пары CSV с одним идентификатором портфеля. Срезы можно оценить на контрольных кривых Excel. Откройте историю, выберите стресс и сравните две даты. [Формат загрузки и API истории](../docs/development/portfolio-dnpv.md#история-отчётных-срезов).

## Анализ сделки

Вкладка «Сделка: факторы» (`#deal`) по умолчанию показывает расчёт по Excel из `src/data/deal-sensitivity.json`. Файл создаёт `python -m economic_capital.valuation sensitivity`. Типы описаны в `src/domain/sensitivity.ts`. Подробнее в [инструкции к расчёту](../docs/development/valuation.md).

## Кривые MOEX

Для запуска всей связки одной командой см. [Docker Compose](../README.md#docker-compose).
Для разработки можно запустить сервисы отдельно.

1. Запустите API команды 2 из `yield-curves-project` по инструкции в его README. По умолчанию наш сервер обращается к `http://127.0.0.1:8000/curves/processed`.
2. Из корня этого репозитория запустите API расчёта:

   ```powershell
   python -m pip install -e ".[dashboard]"
   python -m uvicorn economic_capital.dashboard_api:create_app --factory --host 127.0.0.1 --port 8001
   ```

3. Запустите Vite и на вкладке «Сделка: факторы» выберите источник «MOEX · команда 2». Сервер запрашивает последний снимок за дату оценки сделки. Холодная загрузка может занять несколько минут.

По умолчанию для MOEX используется контрольная сделка из `tests/fixtures/reference_ann.json` с датой оценки 31.08.2022. Если источник не вернёт снимок за эту дату, интерфейс сообщит об этом. Для своей рублёвой сделки задайте `ECON_CAP_DEAL_REFERENCE` с путём к JSON с полями `record` и `options` в том же формате. Дата котировки привязана к `record.report_dttm`.

Адрес API команды 2 настраивается через `ECON_CAP_CURVE_API_URL`, тайм-аут ожидания через `ECON_CAP_CURVE_TIMEOUT_SECONDS` (по умолчанию 390 секунд). Для Vite адрес API расчёта задаётся через `ECON_CAP_DASHBOARD_API_URL`. При публикации статической сборки проксируйте `/api/` на сервер расчёта.

Визуальный ориентир выбранного макета: [dashboard-reference.png](../docs/development/assets/dashboard-reference.png). Решения по экрану и демонстрационным состояниям описаны в [плане дашборда](../docs/development/dashboard.md) и [сценариях данных](../docs/development/plan.md#3-выбор-пути-по-доступным-данным).
