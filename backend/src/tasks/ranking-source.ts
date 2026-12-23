/**
 * PRED-23 (KAN-139): what the platform ranks activities by.
 *
 *  'model'  the learned model's risk bands with their SHAP explanation
 *  'rule'   the number of activities that directly depend on each activity
 *           (work-ranking.ts), shown while no model passes the quality gate
 *           (PRED-22). No number of the model leaves the server in this mode.
 *
 * RANKING_SOURCE selects it. The default stays 'model' until the screens can
 * show the rule, so that no screen speaks of risk while another shows the rule.
 */
export type RankingSource = 'model' | 'rule';

export function rankingSource(value = process.env.RANKING_SOURCE): RankingSource {
  if (value === undefined || value === '') return 'model';
  if (value === 'model' || value === 'rule') return value;
  // A typo must not silently bring the model's numbers back.
  throw new Error(`RANKING_SOURCE must be "model" or "rule", got "${value}"`);
}
