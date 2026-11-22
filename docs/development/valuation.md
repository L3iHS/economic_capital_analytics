# Дисконтирование и чувствительность PV: запуск и API

Модуль `economic_capital.valuation` оценивает график платежей на кривой дисконт-факторов. Он также считает чувствительность PV сделки: меняет входы по одному, остальные фиксирует. Графики платежей строит действующий модуль [расчёта потоков](cashflows.md). Разбор результатов для команды находится в [учебной заметке](../learning/cashflows/sensitivity.md).

Работает на Python 3.11+ без обязательных внешних библиотек. Для чтения Excel нужен `openpyxl`.

## Быстрый запуск

Команды выполняются из корня проекта:

~~~sh
python3 -m venv .venv
.venv/bin/pip install -e ".[excel]"
.venv/bin/python -m economic_capital.valuation sensitivity "/path/to/Расчеты_Analytics_1 сделка.xlsx" \
  --output frontend/src/data/deal-sensitivity.json
python3 -m unittest discover -v
~~~

Команда читает лист «1 сделка»: параметры сделки, бакеты, базовые и стрессовые DF, а также ключевую ставку на дату расчёта с листа «КС ЦБ». Результат записывается в JSON для дашборда. Код завершения равен 0, если сверка с Excel пройдена, и 1, если какая-то проверка не совпала.

Без Excel можно запустить расчёт на сохранённом контрольном примере. Ключевую ставку тогда нужно задать явно:

~~~sh
python3 -m economic_capital.valuation sensitivity tests/fixtures/reference_ann.json --key-rate 0.08
~~~

Исходный Excel в репозиторий не добавляем. Сгенерированный `frontend/src/data/deal-sensitivity.json` хранится в Git: дашборд показывает его без Python. После изменения расчёта или входного файла JSON нужно перегенерировать.

## Вызов из Python

~~~python
from datetime import date
from economic_capital.cashflows import CalculationOptions, calculate_record
from economic_capital.cashflows.workbooks import read_reference
from economic_capital.valuation import DiscountCurve, STANDARD_BUCKETS, analyse, present_value

reference = read_reference("Расчеты_Analytics_1 сделка.xlsx")
result = analyse(reference, key_rate="0.08", source="Расчеты_Analytics_1 сделка.xlsx")

curve = DiscountCurve.flat("flat", "Плоская 8%", "0.08")
schedule = calculate_record(reference["record"], options=CalculationOptions(**reference["options"]))
value = present_value(schedule, date(2022, 8, 31), curve)
print(value.total, value.interest, value.principal)
~~~

`present_value` возвращает PV, его процентную и основную части и PV по бакетам. `analyse` возвращает словарь, который сохраняется в JSON.

## Правила расчёта

| Правило | Поведение |
| --- | --- |
| Бакет платежа | Первый бакет сетки, конец которого не раньше даты платежа. Конец бакета — дата расчёта плюс его срок: 1m → 30.09.2022, 1.5y → 29.02.2024. Совпадает с Excel в 334 из 334 строк |
| Метод `bucket` | Платёж умножается на DF своего бакета, как в Excel. DF относится к середине бакета (строка «тенор» листа) |
| Метод `exact` | Платёж дисконтируется на свой срок, ACT/365. Непрерывная ставка интерполируется линейно между тенорами и постоянна за пределами сетки |
| Сдвиг кривой | `shifted(shift)`: $DF'=DF\cdot e^{-shift\cdot t}$ на теноре бакета; `0.01` = +100 б.п. |
| Плоская кривая | `flat(rate)`: $DF=(1+rate)^{-t}$; по умолчанию метод `exact` |
| Показ ставок | В JSON и на графике — годовая эффективная ставка $(1/DF)^{1/t}-1$ |
| Платёж после последнего бакета | Ошибка: экстраполировать DF за 30 лет без правила не будем |
| Разложение ΔPV | ΔPV сценария = Δ PV процентов + Δ PV тела; ΔPV смены кривой разложено по пяти группам сроков. Обе суммы точные, остатка нет |

## Сценарии

`standard_scenarios` описывает 11 изменений одного входа. Остальные входы и параметры расчёта берутся из Excel: ACT/365, без доплаты остатка в конце.

| id | Что меняется |
| --- | --- |
| `principal-up` / `principal-down` | `current_principal_amt` × 1,1 / × 0,9 |
| `rate-up` / `rate-down` | `interest_rate` ± 0,01 |
| `maturity-longer` / `maturity-shorter` | `maturity_dttm` ± 24 месяца |
| `kind-rgm` / `kind-simple` | `discriminator` |
| `frequency-quarterly` | `regular_payment_rule_period_cd` = `3M` |
| `day-count` | Параметр расчёта `day_count_override` = `ACT/ACT ISDA` |
| `settle-maturity` | Параметр расчёта `settle_maturity` = `True` |

Срок нельзя увеличить больше чем на 2 года: платежи вышли бы за бакет 30y, для которого в Excel нет продолжения кривой.

Текст объяснений формируется по шаблону из тех же чисел, что и таблицы. Шаблон добавляет фразы о взаимодействии, если знак эффекта меняется между кривыми или величина отличается больше чем в 2 раза. О влиянии метода дисконтирования он пишет, если результаты `bucket` и `exact` расходятся больше чем на 25%.

## Формат результата

| Поле | Содержимое |
| --- | --- |
| `deal` | Параметры сделки, сводка потоков (`flows`), PV на каждой кривой (`pv`), предупреждения расчёта |
| `curves[]` | `id`, `name`, `description`, `method`, точки: бакет, тенор, DF, ставка |
| `scenarios[]` | `label`, `change`, сводка потоков, `pv` и `delta` (`total`, `interest`, `principal`) по каждой кривой, `explanation[]`, новые предупреждения |
| `curve_changes[]` | ΔPV смены кривой и его разложение по группам сроков |
| `checks[]` | Сверка бакетов и PV базы и стресса с Excel |
| `assumptions[]` | Допущения расчёта |

Денежные суммы округлены до копеек, ставки и DF записаны долями. Типы для интерфейса описаны в [frontend/src/domain/sensitivity.ts](../../frontend/src/domain/sensitivity.ts).

### Построчные платежи

В раскрываемом блоке под графиком чувствительности показываются `deal.payments`
для исходной сделки или `scenarios[].payments` для выбранного сценария. В Excel-режиме
и в режиме MOEX Python записывает сюда строки рассчитанного графика. Для синтетических
данных применяется тот же формат.

```json
{
  "payments": [
    {
      "date": "2027-01-31",
      "accrual_start": "2026-12-31",
      "accrual_days": 31,
      "accrual_fraction": 0.08493150684931507,
      "days_to_payment": 31,
      "opening_balance": "10000.00",
      "principal": "1000.00",
      "interest": "125.00",
      "cashflow": "1125.00",
      "balance": "9000.00",
      "pv": { "base": "1113.75000000" }
    }
  ]
}
```

Строки передаются в порядке графика. `balance` — остаток основного долга после
платежа, `cashflow` — его полная сумма. Денежные поля передаются десятичными
строками и отображаются до копеек. Округление строк применяется при формировании
результата для экрана. Итоги и PV рассчитываются по графику с исходной точностью.
Пустой массив означает, что будущих платежей нет. Если поля `payments` нет,
интерфейс сообщает, что построчные данные для этого графика недоступны.

Дни начисления относятся к периоду купона, а дни от оценки — к сроку платежа.
Например, в контрольной первой строке это 31 и 22 дня соответственно.
`accrual_fraction` использует конвенцию `day_count` самого графика. Если
источник передал сумму начисленных процентов без даты начала периода,
график оставляет эту дату и длительность первого начисления пустыми.

`payment_discounting[curve_id][date]` хранит `bucket`, `tenor` в годах,
`factor` десятичной строкой и годовую эффективную `rate` в долях. Эти данные
общие для исходной сделки и сценариев. В бакетном режиме ставка и DF относятся
к тенору бакета. В режиме точного срока ставка и DF относятся к фактическому
сроку платежа по ACT/365. Сервер передаёт рассчитанную PV каждой строки в
`pv[curve_id]`. При выборе стрессовой кривой шторка также показывает PV на
базовой кривой и разницу для того же платежа. Сумма видимых округлённых значений
может отличаться от итоговой PV из-за округления каждой строки.

Поля детализации в JSON результата опциональны. Для готовых синтетических
данных без этих полей соответствующие ячейки отображаются как «—».

Если синтетический генератор выпускает параметры сделки, сохраните в исходном
JSON поля `record`, `options` и `discount_factors`. Чтобы загрузить такой
пример как локальный результат дашборда, выполните команду из корня проекта.

```powershell
python -m economic_capital.valuation sensitivity synthetic-reference.json --output frontend/src/data/deal-sensitivity.json
```

Команда заполнит оба массива платежей. Генератор готового результата для
дашборда может записать построчные платежи сразу в `deal.payments` и
`scenarios[].payments`.

## Где находится код

| Файл | Назначение |
| --- | --- |
| [valuation/curves.py](../../economic_capital/valuation/curves.py) | Сетка бакетов, кривая, методы `bucket` и `exact`, сдвиг и плоская ставка |
| [valuation/present_value.py](../../economic_capital/valuation/present_value.py) | PV графика с разделением на проценты, тело и бакеты |
| [valuation/sensitivity.py](../../economic_capital/valuation/sensitivity.py) | Сценарии, набор кривых, объяснения, сверка с Excel |
| [valuation/__main__.py](../../economic_capital/valuation/__main__.py) | Запуск из терминала |
| [tests/test_valuation.py](../../tests/test_valuation.py) | Бакеты всех 334 строк, PV базы и стресса, баланс разложений, интерполяция |
| [frontend/src/DealSensitivity.tsx](../../frontend/src/DealSensitivity.tsx) | Экран «Сделка: факторы» |

[Карта документации](../README.md)
