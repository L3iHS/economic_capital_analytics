export type Unit = 'd' | 'm' | 'y';
export type Row = { term: string; unit: Unit; rate: string; shock: string };
export type Bucket = { lower_years: string; upper_years: string; absolute_rate_pct: string; shock_bps: string };
export type Point = Bucket & { stressed_rate_pct: string; discount_factor: string };
export type Scenario = { scenario_id: string; name: string; curve_date: string; version: number };
export type SavedScenario = Scenario & { buckets: Bucket[] };
export type Snapshot = {
  date: string;
  quote_time: string;
  terms: { label: string; end: string; years: string }[];
  curves: { id: string; name: string; rates: string[]; factors: string[] }[];
};

export const unitNames = { d: 'дн.', m: 'мес.', y: 'лет' };
const divisor = { d: 365, m: 12, y: 1 };
const sixPlaces = (n: number) => Number(n.toFixed(6));
const number = (s: string) => /^-?\d+(?:[.,]\d{1,6})?$/.test(s.trim()) ? Number(s.replace(',', '.')) : NaN;

export function toBuckets(rows: Row[]): Bucket[] {
  let lower = '0';
  if (!rows.length || rows.length > 100) throw Error('Задайте от 1 до 100 интервалов.');
  return rows.map(({ term, unit, rate, shock }, index) => {
    const until = sixPlaces(number(term) / divisor[unit]);
    const pct = number(rate);
    const bps = number(shock);
    const prefix = 'Интервал ' + (index + 1) + '. ';
    if (!(until > Number(lower) && until <= 100)) throw Error(prefix + 'Сроки должны возрастать от нуля до 100 лет.');
    if (!(pct >= -99 && pct <= 100)) throw Error(prefix + 'Укажите ставку от −99 до 100%.');
    if (!(Math.abs(bps) <= 10000)) throw Error(prefix + 'Укажите сдвиг от −10 000 до 10 000 б.п.');
    const stressed = Math.round(pct * 1e6) * 100 + Math.round(bps * 1e6);
    if (stressed <= -1e10 || stressed > 1e10) throw Error(prefix + 'Ставка после сдвига должна быть выше −100% и не выше 100%.');
    const bucket = { lower_years: lower, upper_years: String(until), absolute_rate_pct: String(pct), shock_bps: String(bps) };
    lower = bucket.upper_years;
    return bucket;
  });
}

// Keep fractional years as entered unless converting to a whole month or day is lossless.
function maturity(years: number): Pick<Row, 'term' | 'unit'> {
  for (const unit of ['y', 'm', 'd'] as const) {
    const n = Math.round(years * divisor[unit]);
    if (sixPlaces(n / divisor[unit]) === years) return { term: String(n), unit };
  }
  return { term: String(years), unit: 'y' };
}

export function fromBucket(b: Bucket): Row {
  return { ...maturity(Number(b.upper_years)), rate: String(Number(b.absolute_rate_pct)), shock: String(Number(b.shock_bps)) };
}

export function fromMarket(snapshot: Snapshot, scenario: string): Row[] {
  const base = snapshot.curves[0];
  const stress = snapshot.curves.find(curve => curve.id === scenario);
  if (!base || !stress) throw Error('Выберите кривую для копирования.');
  return snapshot.terms.map(({ years }, i) => {
    const rate = Number(base.rates[i]);
    return { ...maturity(sixPlaces(Number(years))), rate: String(sixPlaces(rate * 100)),
      shock: String(sixPlaces((Number(stress.rates[i]) - rate) * 10000)) };
  });
}
