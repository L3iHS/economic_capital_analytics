export interface FactorContribution {
  id: string;
  name: string;
  /** Signed contribution in the same units as the result metric. */
  value: number;
  description: string;
}

export interface ResultCheck {
  id: string;
  label: string;
  status: 'passed' | 'warning' | 'not-evaluated';
  detail: string;
}

export interface AnalysisResult {
  id: string;
  metric: { id: string; name: string; unit: string };
  periods: {
    before: { id: string; label: string };
    after: { id: string; label: string };
  };
  values: { before: number | null; after: number | null };
  /** Contains attributed factors only; residual is always a separate field. */
  factors: FactorContribution[];
  /** null means unknown; 0 means the residual was measured and equals zero. */
  residual: number | null;
  attribution: {
    status: 'available' | 'insufficient-data' | 'unavailable';
    reason: string | null;
  };
  origin: { kind: 'demo'; label: string };
  checks: ResultCheck[];
}

export interface DemoScenarioOption {
  id: string;
  label: string;
  description: string;
}
