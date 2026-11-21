# Синтетические сделки для калькулятора команды 1

Кейс 3 генерирует параметры портфеля и передаёт их в `POST /calculate` команды 1. Калькулятор возвращает графики по сделкам. Наш модуль дисконтирования принимает эти платежи через адаптер `economic_capital.case1.client`.

## Запуск

Для локального расчёта проверьте версию Go и запустите [реализацию команды 1](https://github.com/PanfilovaLisa/Economy_Calculator_Analytics/tree/fedb0f4082b4e6bc078938a892ec50a8e33a00dc). Контракт проверен на коммите `fedb0f4` ветки `develop` с Go 1.27.1.

```sh
git clone https://github.com/PanfilovaLisa/Economy_Calculator_Analytics.git
cd Economy_Calculator_Analytics
git switch --detach fedb0f4082b4e6bc078938a892ec50a8e33a00dc
cd backend
DSN=unused go run ./cmd
```

На этом коммите требуется непустая переменная `DSN`. Обработчик `/calculate` работает без подключения к БД. Для размещённого экземпляра укажите его базовый URL в `--calculator-url`.

В другом терминале из корня кейса 3, с Python 3.11+:

```sh
mkdir -p artifacts
python3 -m economic_capital.case1 generate --count 12 --seed 42 \
  --report-date 2026-08-31 --output artifacts/portfolio.csv
python3 -m economic_capital.case1 calculate artifacts/portfolio.csv \
  --calculator-url http://127.0.0.1:8082 --output artifacts/case1-cashflows.json
```

Одинаковые параметры генератора дают одинаковый CSV. В нём есть кредиты ANN, RGM, SIMPLE и депозиты SIMPLE, все в RUB с фиксированной ставкой на одном отчётном срезе. Генератор задаёт сумму, срок, ставку и правила платежей. Дата выдачи совпадает с датой среза, начальные накопленные проценты равны нулю. Набор предназначен для проверки интеграции.

## Данные и проверка ответа

- Вход — CSV с разделителем `;` в multipart-поле `file`. Даты сделок записаны как `DD.MM.YYYY`, ставки долями, остаток депозита со знаком минус.
- Выход — JSON сервиса со списком `cashflows`. Сопоставление идёт по `deal_id`. Строки с переоценкой ставки и техническими событиями не входят в денежные суммы. Досрочное погашение входит в тело, субсидия остаётся отдельным полем в JSON.
- HTTP 200 может содержать ошибки по отдельным строкам или сделкам. При таких ошибках, несовпадающих счётчиках или неполном погашении тела команда завершается с кодом 2.

## Расчёт PV

Адаптер сохраняет дату отчёта и валюту каждой сделки. Для расчёта PV он включает `sub_interest_amt` в процентную часть. Группировка по бакетам выполняется по датам платежей в нашем модуле дисконтирования.

```python
import json
from pathlib import Path

from economic_capital.case1.client import schedules_from_response
from economic_capital.valuation import DiscountCurve, present_value

portfolio = Path("artifacts/portfolio.csv").read_text(encoding="utf-8")
payload = json.loads(Path("artifacts/case1-cashflows.json").read_text(encoding="utf-8"))
schedules = schedules_from_response(portfolio, payload)
curve = DiscountCurve.flat("demo", "Плоская 10%", "0.10")
portfolio_pv = sum(present_value(schedule, report_date, curve).total
                   for report_date, schedule in schedules)
print(round(portfolio_pv, 2))
```

Плоская кривая служит примером вызова. Расчёт EC и факторного изменения между периодами потребует согласованных базовой и стрессовых кривых, правил агрегации и сопоставимых отчётных срезов.

## Покрытие калькулятора

Проверенный коммит команды 1 содержит расписания ANN, RGM и SIMPLE, обычные и субсидируемые проценты, ручное досрочное погашение SIMPLE и поведенческий CPR для ANN/RGM. Значения CPR заданы в коде как временные. Для FLOAT нужны согласованные сценарные траектории индекса, для субсидий и досрочных погашений — контрольные примеры. Основной генератор пока выпускает договорные сделки FIXED.
