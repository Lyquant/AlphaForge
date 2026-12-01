import { t } from '../i18n'

/**
 * English labels for the assistant tools. The backend catalog carries Chinese
 * labels for its own admin surface; the chat UI uses these keys so the tool
 * name follows the interface language instead of leaking one locale.
 */
const LABELS: Record<string, string> = {
  get_strategy: 'Read strategy',
  list_versions: 'List versions',
  get_version: 'Read version',
  read_source: 'Read source',
  edit_source: 'Edit source',
  save_source: 'Save version',
  run_backtest: 'Run backtest',
  run_sweep: 'Parameter sweep',
  list_runs: 'List backtests',
  get_run: 'Read backtest',
  get_batch: 'Read sweep',
  compare_runs: 'Compare runs',
  job_status: 'Job status',
  wait_job: 'Wait for job',
  preview_holdings: 'Preview holdings',
  list_markets: 'List markets',
  search_instruments: 'Search instruments',
  note: 'Write note',
  read_contract: 'Code contract',
  list_templates: 'Strategy templates',
  check_code: 'Check code',
  get_bars: 'Read bars',
  get_indicator: 'Compute indicator',
  list_indicators: 'Indicator library',
  get_quote: 'Realtime quote',
  get_coverage: 'Data coverage',
  analyze_series: 'Analyze series',
  search_knowledge: 'Search knowledge',
  list_skills: 'List skills',
  use_skill: 'Load skill',
  web_search: 'Web search',
  fetch_url: 'Fetch page',
  remember: 'Remember',
  recall: 'Recall memory',
  forget: 'Forget memory',
}

export function toolLabel(name: string, fallback = ''): string {
  const english = LABELS[name]
  if (!english) return fallback || name
  return t(english)
}
