import SyntheticPortfolio from '../SyntheticPortfolio';
import SelectField from './components/SelectField';
import PortfolioSettings from './PortfolioSettings';
import s from './App.module.css';
import p from './SyntheticPortfolio.module.css';

const classic = { s, p, PortfolioSettings, SelectField };

export default function ClassicGenerator({ onOpenRun }: { onOpenRun: (id: string) => void }) {
  return <SyntheticPortfolio onOpenRun={onOpenRun} appearance={classic} />;
}
