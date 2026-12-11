import type { DnpvAttribution, ReportDates } from '../data/case1';
import { signedRub } from '../domain/portfolio';
import { BalanceStatus, DnpvMetrics } from './PortfolioTables';
import s from './App.module.css';
import p from './SyntheticPortfolio.module.css';
import layout from './PortfolioDynamics.module.css';

const dnpvFactorLabels = {
  settled_payments: 'Прошедшие платежи',
  time: 'Течение времени',
  cashflows: 'График платежей',
  curves: 'Изменение кривых',
  entries: 'Новые сделки',
  exits: 'Выбывшие сделки',
} satisfies Record<keyof DnpvAttribution['factors'], string>;

export default function DnpvBreakdown({ change, label, parameters }: {
  change: DnpvAttribution; label: string; parameters: ReportDates;
}) {
  const interactions = [...change.interactions].sort((a, b) =>
    Math.abs(Number(b.contribution)) - Math.abs(Number(a.contribution)));
  return <section className={p.panel} aria-label="Факторы изменения dNPV">
    <h2 className={s.sectionTitle}>Факторы изменения dNPV</h2>
    <p className={layout.context}>Стресс · {label}</p>
    <DnpvMetrics change={change} parameters={parameters} />
    <p className={p.subtle}>На каждой дате dNPV — разница между PV стресса и PV базы.</p>
    <div className={p.breakdown}>
      <div>
        <h3 className={p.effectTitle}>Основные вклады</h3>
        <dl className={p.contributions}>
          {Object.entries(dnpvFactorLabels).map(([key, label]) => <div key={key}>
            <dt>{label}</dt><dd>{signedRub(change.factors[key as keyof typeof dnpvFactorLabels])}</dd>
          </div>)}
        </dl>
      </div>
      {interactions.length > 0 && <div>
        <h3 className={p.effectTitle}>Взаимодействия по величине вклада</h3>
        <dl className={p.contributions}>
          {interactions.map(({ factors, contribution }) => <div key={factors.join('+')}>
            <dt>{factors.map((factor) => dnpvFactorLabels[factor]).join(' + ')}</dt>
            <dd>{signedRub(contribution)}</dd>
          </div>)}
        </dl>
      </div>}
    </div>
    {Number(change.rounding_adjustment) !== 0 && <p className={p.subtle}>
      Поправка на округление {signedRub(change.rounding_adjustment)}
    </p>}
    <BalanceStatus total={change.delta} contributions={[
      ...Object.values(change.factors), ...interactions.map(({ contribution }) => contribution),
      change.rounding_adjustment,
    ]} />
  </section>;
}
