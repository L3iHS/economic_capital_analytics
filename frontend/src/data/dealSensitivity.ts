import type { DealSensitivity } from '../domain/sensitivity';
import generated from './deal-sensitivity.json';

/** Generated from the organiser workbook by
 * `python -m economic_capital.valuation sensitivity <xlsx> --output frontend/src/data/deal-sensitivity.json`.
 * The client only displays these numbers; it never recalculates PV.
 */
export const dealSensitivity = generated as DealSensitivity;
