import { runPath } from '../data/case1';
import type { Deal, Run } from '../data/case1';
import { factorLabel } from '../data/dnpvAnalysis';
import { useCase1Resource } from '../data/useCase1Resource';
import { rub, signedRub } from '../domain/portfolio';
import { formatDate } from '../domain/sensitivity';
import { DnpvMetrics, Effects, LoadError } from '../PortfolioTables';
import p from '../SyntheticPortfolio.module.css';

interface Breakdown {
  contributions: Record<string, string>;
  rounding: string;
}

function DealFactors({ runId, dealId, scenario }: {
  runId: string; dealId: string; scenario: string;
}) {
  const { data, error, retry } = useCase1Resource<Breakdown>(
    `${runPath(runId)}/deals/${dealId}/factors?scenario=${encodeURIComponent(scenario)}`,
  );
  if (error) return <LoadError error={error} retry={retry} />;
  if (!data) return <p role="status">Загружаем вклады факторов…</p>;
  const items = Object.entries(data.contributions)
    .filter(([, amount]) => Number(amount) !== 0)
    .sort((a, b) => Math.abs(Number(b[1])) - Math.abs(Number(a[1])));
  if (Number(data.rounding)) items.push(['rounding', data.rounding]);
  if (!items.length) return <p>Все вклады равны нулю.</p>;
  return <dl className={p.contributions} aria-label="Вклад факторов по сделке">
    {items.map(([id, amount]) => <div key={id}>
      <dt>{id === 'rounding' ? 'Округление' : factorLabel(id)}</dt>
      <dd>{signedRub(amount)}</dd>
    </div>)}
  </dl>;
}

export default function DealAssessment({ run, deal, scenario }: { run: Run; deal: Deal; scenario: string }) {
  const change = deal.scenarios?.[scenario] ?? deal;
  const stress = deal.dnpv?.[scenario];
  const pv = <>
    <dl className={p.metrics}>
      <div><dt>PV на {formatDate(run.parameters.before_date)}</dt><dd>{rub(change.pv_before)}</dd></div>
      <div><dt>PV на {formatDate(run.parameters.after_date)}</dt><dd>{rub(change.pv_after)}</dd></div>
      <div><dt>ΔPV</dt><dd>{signedRub(change.delta_pv)}</dd></div>
    </dl>
    <Effects change={change} market={Boolean(run.summary?.market || run.summary?.curve_source)} />
  </>;
  const title = 'Изменение PV по выбранной кривой';
  if (!stress) return <><h3 className={p.effectTitle}>{title}</h3>{pv}</>;
  return <>
    <DnpvMetrics change={stress} parameters={run.parameters} />
    <h3 className={p.effectTitle}>Вклад факторов в ΔdNPV по Шепли</h3>
    <DealFactors runId={run.id} dealId={deal.deal_id} scenario={scenario} />
    <details className={p.factorDetail}>
      <summary className={p.sectionToggle}>{title}</summary>
      {pv}
    </details>
  </>;
}
