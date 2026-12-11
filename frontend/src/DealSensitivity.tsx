import SelectField from './components/SelectField';
import { Component, useEffect, useState } from 'react';
import DeltaBarChart from './components/DeltaBarChart';
import CurveChart from './components/CurveChart';
import type { ReportAssistantContext } from './data/assistant';
import type { ReactNode } from 'react';
import PaymentSchedule from './components/PaymentSchedule';
import { loadMarketSensitivity, loadReferenceSensitivity } from './data/dealSensitivity';
import {
  formatDate, formatMillions, formatPercent, formatRub, formatSignedRub, formatSignedWhole, rankScenarios, rateRange,
} from './domain/sensitivity';
import type { CashFlowSummary, DealSensitivity, SensitivityScenario } from './domain/sensitivity';
import s from './App.module.css';
import d from './DealSensitivity.module.css';
import layout from './PortfolioDynamics.module.css';

type SensitivityResource = Awaited<ReturnType<typeof loadMarketSensitivity>>
  | { status: 'loading' }
  | { status: 'error'; message: string };

class ChartBoundary extends Component<{ children: ReactNode }, { failed: boolean }> {
  state = { failed: false };
  static getDerivedStateFromError() { return { failed: true }; }
  render() {
    return this.state.failed ? <p className={s.notice}>График недоступен; значения показаны в таблице.</p> : this.props.children;
  }
}

function kindOf(value: number) {
  return value > 0 ? 'positive' : value < 0 ? 'negative' : 'neutral';
}

const flowRows: { key: keyof CashFlowSummary; label: string; format: (value: number) => string }[] = [
  { key: 'payments', label: 'Число платежей', format: (value) => String(value) },
  { key: 'first_payment', label: 'Первый платёж, ₽', format: formatRub },
  { key: 'interest_total', label: 'Проценты за срок, ₽', format: formatRub },
  { key: 'principal_total', label: 'Тело за срок, ₽', format: formatRub },
  { key: 'cashflow_total', label: 'Сумма платежей, ₽', format: formatRub },
  { key: 'average_life', label: 'Средний срок поступлений, лет', format: (value) => value.toFixed(2).replace('.', ',') },
  { key: 'ending_balance', label: 'Непогашенный остаток, ₽', format: formatRub },
];

function ScenarioDetail({ result, scenario, onClose }: {
  result: DealSensitivity; scenario: SensitivityScenario; onClose: () => void;
}) {
  return <section id="scenario-details" className={d.detail} aria-label="Объяснение выбранного сценария" aria-live="polite">
    <div className={d.detailHeader}>
      <div>
        <span className={s.detailLabel}>{scenario.factor} · {scenario.change}</span>
        <h3 className={d.detailTitle}>{scenario.label}</h3>
      </div>
      <button className={s.dismissButton} onClick={onClose}>Снять выбор</button>
    </div>
    <div className={d.explanation}>
      {scenario.explanation.map((line) => <p key={line}>{line}</p>)}
      {scenario.warnings.map((line) => <p key={line} className={s.notice}>{line}</p>)}
    </div>
    <div className={d.detailTables}>
      <div className={d.detailTableViewport} role="region" aria-label="Сравнение денежных потоков" tabIndex={0}>
        <table className={d.compareTable}>
          <caption>Денежные потоки</caption>
          <thead><tr><th scope="col">Показатель</th><th scope="col">Исходный график</th><th scope="col">Сценарий</th></tr></thead>
          <tbody>{flowRows.map((row) => <tr key={row.key}>
            <th scope="row">{row.label}</th>
            <td>{row.format(result.deal.flows[row.key])}</td>
            <td data-changed={result.deal.flows[row.key] !== scenario.flows[row.key]}>{row.format(scenario.flows[row.key])}</td>
          </tr>)}</tbody>
        </table>
      </div>
      <div className={d.detailTableViewport} role="region" aria-label="Вклады по кривым" tabIndex={0}>
        <table className={d.compareTable}>
          <caption>ΔPV на разных дисконт-факторах, ₽</caption>
          <thead><tr><th scope="col">Кривая</th><th scope="col">ΔPV</th><th scope="col">через проценты</th><th scope="col">через тело</th>
            {scenario.curve_interaction && <th scope="col">к эффекту на базовой кривой</th>}
          </tr></thead>
          <tbody>{result.curves.map((curve) => {
            const delta = scenario.delta[curve.id]!;
            return <tr key={curve.id}>
              <th scope="row">{curve.name}</th>
              <td data-kind={kindOf(delta.total)}>{formatSignedRub(delta.total)}</td>
              <td>{formatSignedRub(delta.interest)}</td>
              <td>{formatSignedRub(delta.principal)}</td>
              {scenario.curve_interaction && <td>{formatSignedRub(scenario.curve_interaction[curve.id]!)}</td>}
            </tr>;
          })}</tbody>
        </table>
      </div>
    </div>
  </section>;
}

function DealSummary({ result, curveId }: { result: DealSensitivity; curveId: string }) {
  const { deal } = result;
  const curve = result.curves.find((item) => item.id === curveId)!;
  const pv = deal.pv[curveId]!;
  const [low, high] = rateRange(curve);
  const passed = result.checks.every((check) => check.status === 'passed');
  const metrics = [
    { label: 'Остаток долга', value: formatMillions(deal.principal) },
    { label: `PV · ${curve.name}`, value: formatMillions(pv) },
    { label: 'PV к остатку', value: deal.principal === 0 ? '—' : formatPercent(pv / deal.principal), unit: 'от долга' },
  ];
  return <section className={`${s.summaryRow} ${d.sourceTarget}`} id="deal-summary" tabIndex={-1} aria-label="Сделка и её оценка">
    <dl className={`${layout.kpis} ${d.dealKpis}`}>
      {metrics.map((metric, index) => <div key={metric.label} className={index === 2 ? layout.delta : undefined}>
        <dt>{metric.label} <span>{metric.unit ?? 'млн ₽'}</span></dt>
        <dd>{metric.value}</dd>
      </div>)}
    </dl>
    <div className={s.analysis}>
      <h2 className={s.sectionTitle}>Сделка №{deal.id}</h2>
      <p className={s.analysisText}>
        <span>{deal.kind}, {formatPercent(deal.rate)} годовых, {deal.flows.payments} платежей
          с {formatDate(deal.report_date)} до {formatDate(deal.maturity)}.</span><br />
        <span>Ставки кривой «{curve.name}» {formatPercent(low)}–{formatPercent(high)} годовых.</span><br />
        {result.market
          ? <span>Котировка MOEX от {formatDate(result.market.curve_date)}, {result.market.quote_time}.</span>
          : result.checks.length > 0 && <span>{passed ? 'Сверка с Excel пройдена.'
            : 'Расхождения с Excel указаны в разделе проверок.'}</span>}
      </p>
    </div>
  </section>;
}

export default function DealSensitivityPage({ reportAssistantContext, sourceFocus, sourceVisit }: {
  reportAssistantContext: ReportAssistantContext;
  sourceFocus: string | null;
  sourceVisit: number;
}) {
  const [source, setSource] = useState<'excel' | 'moex'>('excel');
  const [resource, setResource] = useState<SensitivityResource>({ status: 'loading' });
  const [attempt, setAttempt] = useState(0);
  const [selectedCurveId, setSelectedCurveId] = useState<string | null>(null);
  const [scenarioId, setScenarioId] = useState<string | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    const request = source === 'excel' ? loadReferenceSensitivity() : loadMarketSensitivity(controller.signal);
    request.then((response) => {
      if (!controller.signal.aborted) setResource(response);
    }).catch(() => {
      if (!controller.signal.aborted) setResource({
        status: 'error',
        message: source === 'moex' ? 'Не удалось загрузить кривые MOEX для расчёта.' : 'Не удалось загрузить расчёт.',
      });
    });
    return () => controller.abort();
  }, [source, attempt]);

  const result = resource.status === 'ready' ? resource.result : null;
  const curve = result?.curves.find((item) => item.id === selectedCurveId) ?? result?.curves[0];
  const curveId = curve?.id;
  const scenario = result?.scenarios.find((item) => item.id === scenarioId);
  useEffect(() => {
    if (!result || !sourceFocus) return;
    const allowed = sourceFocus === 'deal-summary' || sourceFocus === 'curve-chart-title' ||
      result.scenarios.some(({ id }) => sourceFocus === `deal-scenario-${id}`);
    if (!allowed) return;
    const frame = window.requestAnimationFrame(() => {
      const target = document.getElementById(sourceFocus);
      const details = target?.closest('details');
      if (details) details.open = true;
      target?.scrollIntoView({ block: 'center' });
      target?.focus({ preventScroll: true });
    });
    return () => window.cancelAnimationFrame(frame);
  }, [result, sourceFocus, sourceVisit]);
  useEffect(() => {
    reportAssistantContext({
      sensitivity_source: source, sensitivity_snapshot: result?.assistant_snapshot,
      curve_id: curve?.id, sensitivity_scenario: scenario?.id,
    }, scenario?.label);
  }, [source, curve, scenario, result, reportAssistantContext]);
  return <>
    <div className={s.titleRow}>
      <h1 className={s.title}>Чувствительность PV сделки</h1>
      <div className={d.selectionControls}>
        <label className={s.selectorLabel}>
          <span>Источник кривых</span>
          <SelectField value={source} onValueChange={(value) => {
            setResource({ status: 'loading' });
            setSelectedCurveId(null);
            setScenarioId(null);
            setSource(value === 'moex' ? 'moex' : 'excel');
          }}>
            <option value="excel">Excel</option>
            <option value="moex">MOEX</option>
          </SelectField>
        </label>
        <label className={s.selectorLabel}>
          <span>Кривая оценки</span>
          <SelectField disabled={!curve} value={curveId ?? ''} onValueChange={setSelectedCurveId}>
            {!curve && <option value="">—</option>}
            {result?.curves.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}
          </SelectField>
        </label>
      </div>
    </div>
    {result && curveId && <DealSensitivityResult key={source} result={result} curveId={curveId} onCurveSelect={setSelectedCurveId}
      scenarioId={scenarioId} onScenarioSelect={setScenarioId} />}
    {resource.status === 'loading' && <p role="status" className={s.loading}>{source === 'excel'
      ? 'Загружаем расчёт сделки…' : 'Загружаем кривые MOEX и рассчитываем PV. Первый запрос может занять несколько минут.'}</p>}
    {resource.status === 'missing' &&
      <div role="status" className={s.emptyState}><p>{resource.message}</p></div>}
    {resource.status === 'error' && <div role="alert" className={s.errorState}>
      <p>{resource.message}</p>
      <button className={s.retryButton} onClick={() => {
        setResource({ status: 'loading' });
        setAttempt((current) => current + 1);
      }}>Повторить</button>
    </div>}
  </>;
}

function DealSensitivityResult({ result, curveId, onCurveSelect, scenarioId, onScenarioSelect }: {
  result: DealSensitivity; curveId: string; onCurveSelect: (id: string) => void;
  scenarioId: string | null; onScenarioSelect: (id: string | null) => void;
}) {
  const curve = result.curves.find((item) => item.id === curveId)!;
  const ranked = rankScenarios(result, curveId);
  const selected = result.scenarios.find((scenario) => scenario.id === scenarioId);
  const basePv = result.deal.pv[curveId]!;
  const change = result.curve_changes.find((item) => item.curve === curveId);
  const baseCurve = result.curves[0]!;

  function select(id: string) { onScenarioSelect(scenarioId === id ? null : id); }
  function close() {
    const id = scenarioId;
    onScenarioSelect(null);
    if (id) document.querySelector<HTMLButtonElement>(`button[data-scenario="${CSS.escape(id)}"]`)?.focus();
  }

  return <>
    <DealSummary result={result} curveId={curveId} />

    <div className={s.workspace}>
      <section className={s.chartPanel} aria-labelledby="scenario-chart-title">
        <div className={s.panelHeader}>
          <h2 className={s.panelTitle} id="scenario-chart-title">Изменение PV по сценариям</h2>
          <span className={s.panelUnit}>₽ · {curve.name}</span>
        </div>
        <ul className={s.chartLegend} aria-label="Обозначения">
          <li data-kind="positive">PV растёт</li>
          <li data-kind="negative">PV падает</li>
        </ul>
        <div className={`${s.chartFrame} ${d.tallChart}`}>
          <ChartBoundary>
            <DeltaBarChart label={`Изменение PV по сценариям на кривой ${curve.name}. Значения есть в таблице.`}
              items={ranked.map((scenario) => ({ key: scenario.id, label: scenario.label, value: scenario.delta[curveId]!.total }))}
              selectedKey={scenarioId} onSelect={select} />
          </ChartBoundary>
        </div>
      </section>
      <section className={s.tablePanel} aria-labelledby="scenario-table-title">
        <div className={s.panelHeader}><h2 className={s.panelTitle} id="scenario-table-title">Сценарии</h2></div>
        <p className={s.tableHint}>Выберите сценарий, чтобы сравнить эффект на разных кривых.</p>
        <table className={s.factorTable}>
          <caption className={s.srOnly}>Изменение PV по сценариям, ₽</caption>
          <thead><tr><th scope="col">Сценарий</th><th scope="col">ΔPV, ₽</th><th scope="col">к PV</th></tr></thead>
          <tbody>{ranked.map((scenario) => {
            const delta = scenario.delta[curveId]!.total;
            return <tr key={scenario.id} className={scenarioId === scenario.id ? s.rowSelected : undefined} data-kind={kindOf(delta)}>
              <td><button className={`${s.factorButton} ${d.sourceTarget}`} id={`deal-scenario-${scenario.id}`}
                data-scenario={scenario.id} aria-pressed={scenarioId === scenario.id}
                aria-controls="scenario-details" onClick={() => select(scenario.id)}>
                <span className={s.factorMarker} aria-hidden="true" />{scenario.label}
              </button></td>
              <td>{formatSignedRub(delta)}</td>
              <td>{basePv === 0 ? '—' : formatPercent(delta / basePv)}</td>
            </tr>;
          })}</tbody>
        </table>
      </section>
    </div>
    {selected ? <ScenarioDetail result={result} scenario={selected} onClose={close} /> : <div id="scenario-details" />}
    <PaymentSchedule payments={selected ? selected.payments : result.deal.payments}
      label={selected ? selected.label : 'Исходный график'} curve={curve} baseCurveId={baseCurve.id}
      dayCount={selected ? selected.day_count : result.deal.day_count}
      discounts={result.payment_discounting?.[curveId]} />

    <details className={d.paymentDrawer}>
      <summary className={d.paymentSummary}>Кривая дисконтирования
        <span className={d.paymentContext}>{curve.name}</span>
      </summary>
      <div className={s.workspace}>
        <section className={s.chartPanel} aria-labelledby="curve-chart-title">
          <div className={s.panelHeader}>
            <h2 className={`${s.panelTitle} ${d.sourceTarget}`} id="curve-chart-title" tabIndex={-1}>Ставки дисконтирования по срокам</h2>
            <span className={s.panelUnit}>% годовых по сроку платежа</span>
          </div>
          <div className={`${s.chartFrame} ${d.curveChart}`}>
            <ChartBoundary><CurveChart curves={result.curves} selectedId={curveId} dealRate={result.deal.rate} /></ChartBoundary>
          </div>
        </section>
        <section className={s.tablePanel} aria-labelledby="curve-table-title">
          <div className={s.panelHeader}><h2 className={s.panelTitle} id="curve-table-title">PV сделки</h2></div>
          <p className={s.tableHint}>Выберите кривую, чтобы увидеть сценарии на ней.</p>
          <table className={s.factorTable}>
            <caption className={s.srOnly}>PV сделки на разных кривых</caption>
            <thead><tr><th scope="col">Кривая</th><th scope="col">PV, ₽</th><th scope="col">к базовой</th></tr></thead>
            <tbody>{result.curves.map((item) => {
              const delta = result.deal.pv[item.id]! - result.deal.pv[baseCurve.id]!;
              return <tr key={item.id} className={curveId === item.id ? s.rowSelected : undefined} data-kind={kindOf(delta)}>
                <td><button className={s.factorButton} aria-pressed={curveId === item.id} onClick={() => onCurveSelect(item.id)}>
                  <span className={s.factorMarker} aria-hidden="true" />{item.name}
                </button></td>
                <td>{formatRub(result.deal.pv[item.id]!)}</td>
                <td>{item.id === baseCurve.id ? '—' : formatSignedWhole(delta)}</td>
              </tr>;
            })}</tbody>
          </table>
        </section>
      </div>
      {change ? <section className={d.detail} aria-label="Разложение смены кривой по срокам">
        <div className={d.detailHeader}>
          <div>
            <span className={s.detailLabel}>Смена дисконт-факторов</span>
            <h3 className={d.detailTitle}>{baseCurve.name} → {curve.name}: {formatSignedRub(change.delta)} ₽</h3>
          </div>
        </div>
        <div className={d.curveDetail}>
          <div className={d.explanation}>{change.explanation.map((line) => <p key={line}>{line}</p>)}</div>
          <div className={d.groupChart}>
            <ChartBoundary>
              <DeltaBarChart label="Изменение PV по срокам платежей. Сумма столбцов равна общему изменению."
                items={change.groups.map((group) => ({ key: group.id, label: group.name, value: group.value }))} selectedKey={null} />
            </ChartBoundary>
          </div>
        </div>
      </section> : <p className={`${s.notice} ${d.sectionGap}`}>
        Выбрана базовая кривая. Выберите другую, чтобы увидеть, на каких сроках меняется оценка.
      </p>}
    </details>

    <details className={d.paymentDrawer}>
      <summary className={d.paymentSummary}>Проверки и допущения</summary>
      <div className={s.checksGrid}>
        {result.checks.map((check) => <div className={s.checkItem} key={check.id}>
          <span className={s.checkStatus}>{check.status === 'passed' ? 'Пройдено' : 'Внимание'}</span>
          <div><h3 className={s.detailTitle}>{check.label}</h3><p className={s.checkMeta}>{check.detail}</p></div>
        </div>)}
      </div>
      <ul className={d.assumptions}>{result.assumptions.map((line) => <li key={line}>{line}</li>)}</ul>
      <footer className={s.footer}>
        <span className={s.sourceTag}>Входы сделки · {result.source.file}</span>
        {result.source.sheet && <span>Лист «{result.source.sheet}»</span>}
      </footer>
    </details>
  </>;
}
