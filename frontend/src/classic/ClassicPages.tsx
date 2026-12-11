import type { ComponentProps } from 'react';
import { ArrowLeft } from 'lucide-react';
import '@fontsource-variable/manrope';
import './classic.css';
import DealSensitivity from './DealSensitivity';
import DnpvAnalysis from './DnpvAnalysis';
import PortfolioData from './PortfolioData';
import PortfolioDeals from './PortfolioDeals';
import PortfolioDynamics from './PortfolioDynamics';
import Generator from './SyntheticPortfolio';
import s from './App.module.css';

type OverviewProps = ComponentProps<typeof PortfolioDynamics>;
type FactorProps = ComponentProps<typeof DnpvAnalysis>;

export interface ClassicPagesProps {
  page: string;
  hash: string;
  params: URLSearchParams;
  context: OverviewProps['context'];
  dataHref: string;
  generatorHref: string;
  onOverviewContext: OverviewProps['onContext'];
  onDealsContext: ComponentProps<typeof PortfolioDeals>['onContext'];
  onOpenDeals: OverviewProps['onOpenDeals'];
  onOpenRun: (id: string, portfolio?: string) => void;
  onApplyAnalysis: FactorProps['onApply'];
  onAnalysisPortfolio: FactorProps['onPortfolio'];
  reportAssistantContext: OverviewProps['reportAssistantContext'];
  sourceVisit: number;
}

export default function ClassicPages({
  page, hash, params, context, dataHref, generatorHref, onOverviewContext, onDealsContext,
  onOpenDeals, onOpenRun, onApplyAnalysis, onAnalysisPortfolio, reportAssistantContext, sourceVisit,
}: ClassicPagesProps) {
  switch (page) {
    case 'dnpv-factors':
      return <DnpvAnalysis key={hash} context={context} method={params.get('method')}
        onApply={onApplyAnalysis} onPortfolio={onAnalysisPortfolio} reportAssistantContext={reportAssistantContext} />;
    case 'portfolio-deals':
      return <PortfolioDeals context={context} deal={params.get('deal')}
        onContext={onDealsContext} reportAssistantContext={reportAssistantContext} />;
    case 'data':
      return <PortfolioData runId={context.run} portfolio={context.portfolio}
        generatorHref={generatorHref} onOpenRun={onOpenRun} />;
    case 'portfolio':
      return <><a href={dataHref} className={s.backLink}><ArrowLeft size={15} aria-hidden="true" />К данным</a>
        <Generator onOpenRun={onOpenRun} /></>;
    case 'deal':
      return <DealSensitivity reportAssistantContext={reportAssistantContext}
        sourceFocus={params.get('focus')} sourceVisit={sourceVisit} />;
    default:
      return <PortfolioDynamics context={context} onContext={onOverviewContext}
        dataHref={dataHref} generatorHref={generatorHref} onOpenDeals={onOpenDeals}
        reportAssistantContext={reportAssistantContext} />;
  }
}
