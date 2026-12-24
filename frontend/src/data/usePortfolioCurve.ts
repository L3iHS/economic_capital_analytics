import { useState } from 'react';
import type { CustomSelection } from './case1';

export function usePortfolioCurve<Alternative extends 'flat' | 'reference'>() {
  const [valuation, setValuation] = useState<'team2' | Alternative>('team2');
  const [choice, setChoice] = useState<CustomSelection>();
  const [savedId, setSavedId] = useState<string>();

  function selectSaved({ scenario_id, version }: CustomSelection) {
    setSavedId(scenario_id);
    setValuation('team2');
    setChoice({ scenario_id, version });
  }

  return { valuation, setValuation, choice, setChoice, savedId, selectSaved };
}

export type UploadCurve = ReturnType<typeof usePortfolioCurve<'reference'>>;
