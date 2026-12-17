// Conviction (investments) API: /api/conviction/*
import { request } from '../api'

export type SearchHit = { ticker: string; name: string; kind: string; exchange: string; held_id: string | null; watch: boolean }
export type StockProfile = {
  ticker: string; name: string; kind: string; exchange: string; currency: string
  price: number | null; previous_close: number | null; change_pct: number | null; market_cap: number | null
  pe: number | null; forward_pe: number | null; eps: number | null; peg: number | null; price_to_book: number | null; beta: number | null
  dividend_yield: number | null; dividend_rate: number | null; payout_ratio: number | null; five_year_avg_yield: number | null
  ex_dividend: string | null; dividend_date: string | null; next_earnings: string | null
  high_52w: number | null; low_52w: number | null; avg_50d: number | null; avg_200d: number | null
  profit_margin: number | null; operating_margin: number | null; roe: number | null; revenue_growth: number | null; earnings_growth: number | null
  debt_to_equity: number | null; free_cash_flow: number | null; revenue: number | null; total_cash: number | null; total_debt: number | null
  expense_ratio: number | null; target_mean: number | null; analyst_rating: string
  sector: string; industry: string; category: string; fund_family: string; country: string; employees: number | null; website: string; summary: string
  prices: { date: string; price: number }[]; dividends_by_year: { year: number; per_share: number }[]
  fundamentals: { fiscal_end: string; revenue: number | null; net_income: number | null; fcf: number | null; dividends_paid: number | null; shares: number | null }[]
  held_id: string | null; watch: boolean; watch_source: string
}
export type CvSettings = {
  tax_pct: number; goal_kind: 'value' | 'income'; goal_value_cents: number; goal_income_cents: number
  monthly_topup_cents: number; div_growth_pct: number; price_growth_pct: number; reinvest: boolean
}
export type CvAccount = { id: string; item_id: string; name: string; mask: string; subtype: string; institution: string; balance_cents: number | null; hidden: boolean }
export type CvStatus = {
  plaid_keys: boolean; plaid_items_used: number; plaid_item_limit: number
  links: { item_id: string; institution: string; error: string; last_sync_at: string | null }[]
  accounts: CvAccount[]; has_assets: boolean
  syncing: boolean; last_sync_at: string | null; last_error: string; settings: CvSettings
  decisions_overdue: number
  categories: { id: number; name: string }[]
}
export type Totals = {
  value_cents: number; invested_cents: number; cash_cents: number; unrealized_cents: number; unrealized_pct: number | null
  dividends_cents: number; fees_cents: number; realized_cents: number; put_in_cents: number; profit_cents: number; profit_pct: number | null; irr_pct: number | null; since: string | null
  annual_income_cents: number; monthly_income_cents: number; yield_pct: number; day_change_cents: number
}
export type Position = {
  id: string; ticker: string; name: string; kind: string; is_cash: boolean; quantity: number; value_cents: number; cost_cents: number
  has_cost: boolean; accounts: string[]; price: number; avg_cost: number | null; weight_pct: number
  gain_cents: number | null; gain_pct: number | null; dividends_cents: number; annual_income_cents: number
  realized_cents: number; put_in_cents: number; profit_cents: number; profit_pct: number | null
  yield_pct: number; yield_on_cost_pct: number; frequency: string; day_change_pct: number | null; day_change_cents: number | null
  /** Snowball's categories: which one, the target share of the portfolio, and the target and share inside the category */
  category_id: number | null; category: string; target_pct: number | null; target_in_category_pct: number | null; category_share_pct: number | null
}
export type Slice = { label: string; cents: number; to?: string; onPick?: () => void }
export type MonthCents = { month: string; cents: number }
export type YearCents = { year: number; cents: number }
export type HistoryPoint = { day: string; value_cents: number; invested_cents: number }
export type Goal = {
  kind: 'value' | 'income'; goal_cents: number; current_cents: number; reach_year: number | null; progress_pct: number | null
  years: { year: number; income_cents: number; value_cents: number; safe_income_cents: number; safe_value_cents: number }[]
  ten_years_cents: number
}
export type Group = { id: number | null; name: string; target_pct: number | null; items: number; ids: string[]; value_cents: number; cost_cents: number; gain_cents: number; gain_pct: number | null; now_pct: number }
export type Overview = {
  groups: Group[]; positions: Position[]; upcoming: Payment[]
  totals: Totals; composition: { holdings: Slice[]; kinds: Slice[]; accounts: Slice[]; categories: Slice[] }
  gainers: Position[]; losers: Position[]; income_months: MonthCents[]; income_months_all: MonthCents[]; income_years: YearCents[]; future_months: MonthCents[]
  goal: Goal; history: HistoryPoint[]
}
export type Payment = { date: string; security_id: string; ticker: string; name: string; cents: number; status: string; frequency?: string; per_share?: number | null }
export type Dividends = {
  totals: Totals; payers: Position[]; received: { id: string; date: string; ticker: string; name: string; kind: string; cents: number }[]
  income_months: MonthCents[]; income_years: YearCents[]; future_months: MonthCents[]; calendar: Payment[]; avg_growth_pct: number | null
}
export type CvTxn = {
  id: string; date: string; account: string; name: string; type: string; subtype: string; ticker: string
  quantity: number; price: number; cents: number; fees_cents: number
}
export type Asset = { id: number; name: string; kind: string; value_cents: number; invested_cents: number; annual_income_cents: number }
export type AssetInput = Omit<Asset, 'id'>
export type Category = Group & { id: number; target_pct: number }
export type TargetRow = {
  id: string; ticker: string; name: string; kind: string; is_cash: boolean; value_cents: number; cost_cents: number; price: number; now_pct: number
  category_id: number | null; target_pct: number | null; target_in_category_pct: number; category_share_pct: number | null
}
export type PlanRow = {
  id: string; ticker: string; name: string; category: string; value_cents: number; price: number; target_pct: number; now_pct: number
  target_cents: number; buy_cents: number; shares: number | null; after_pct: number
}
export type TradeEvent = {
  id: string; date: string; kind: 'buy' | 'sell' | 'transfer'; account: string; quantity: number; price: number
  cents: number; fees_cents: number; shares_after: number; avg_cost_after: number | null; realized_cents: number | null; note: string
}
export type HoldingDetail = {
  security: { id: string; ticker: string; name: string; kind: string; price: number | null }
  position: Position | null; events: TradeEvent[]
  avg: { date: string; shares: number; cost_cents: number; avg_cost: number | null }[]
  prices: { date: string; price: number }[]
  income: { id: string; date: string; cents: number; account: string; kind: string; note: string }[]
  realized_cents: number; daily: boolean
  accounts: HoldingAccount[]
  dividends: { annual_cents: number; frequency: string; per_share: number | null; next: Payment | null }
  notes: { id: number; text: string; created_at: string }[]
  category: { id: number | null; target_in_category_pct: number; target_pct: number | null; choices: { id: number; name: string }[] }
}
export type HoldingAccount = {
  account: string; quantity: number; value_cents: number; cost_cents: number | null; avg_cost: number | null; share_pct: number | null
  next_12m_cents: number; yield_on_cost_pct: number | null; received_cents: number; tax_pct: number
  gain_cents: number | null; gain_pct: number | null; profit_cents: number; profit_pct: number | null
}
export type PrinciplesVersion = { version: number | null; id: number | null; text: string; saved_at: string | null; rules: string[]; background: string; goals: string }
export type Principles = { current: PrinciplesVersion; history: { version: number; id: number; saved_at: string; rules: number }[] }
export type DecisionAction = 'buy' | 'add' | 'trim' | 'sell' | 'hold' | 'pass'
export type Decision = {
  id: number; security_id: string; ticker: string; action: DecisionAction; decided_on: string; rationale: string; verdict: string
  checks: { rule: number; ok: boolean; note: string }[]; principles_version: number | null; principles_id: number | null; rules: string[]
  override: boolean; broken_rules: number[]; override_reason: string; source: 'manual' | 'consultation' | 'after_the_fact'
  consultation_id: number | null; standing: boolean; ended_on: string | null; trades: string[]; created_at: string; updated_at: string
}
export type DecisionInput = {
  security_id: string; ticker: string; action: DecisionAction; decided_on: string; rationale: string
  broken_rules: number[]; override_reason: string; source: Decision['source']; standing: boolean; ended_on: string | null; trades: string[]
  verdict?: string; checks?: { rule: number; ok: boolean; note: string }[]; consultation_id?: number
}
export type NeedsGroup = {
  security_id: string; ticker: string; name: string; side: 'buy' | 'sell'; first: string; last: string; overdue: boolean
  trades: { id: string; date: string; quantity: number; price: number; cents: number; account: string }[]
}
export type Decisions = { decisions: Decision[]; needs: NeedsGroup[]; overdue: number }
export type Sentiment = 'positive' | 'neutral' | 'negative'
export type Importance = 'not_important' | 'normal' | 'important' | 'imminent_threat'
export type NewsItem = {
  id: number; ticker: string; security_id: string; published_at: string; provider: string; source: string; headline: string; summary: string; url: string
  sentiment: Sentiment | ''; importance: Importance | ''; sentiment_by: string; importance_by: string; reason: string
}
export type NewsStatus = {
  finnhub: boolean; massive: boolean; running: boolean; step: string; last_error: string; last_run_at: string | null
  last_labeled_at: string | null; backfilling: boolean; unlabeled: number; sold: string[]
  tickers: { ticker: string; held: boolean; watch: boolean; watch_source: string; since: string | null; coin: boolean }[]
}
export type NewsList = { items: NewsItem[]; more: boolean; counts: Record<string, number>; status: NewsStatus }
export type NewsMarker = { id: number; date: string; importance: 'important' | 'imminent_threat'; sentiment: Sentiment | ''; headline: string; source: string; url: string }
export type NewsFilter = { ticker?: string; importance?: string; sentiment?: string; q?: string; before?: string; limit?: number }
export type DipRow = { id: string; ticker: string; name: string; kind: string; category: string; price: number; weight_pct: number; target_pct: number; vs_sma: Record<string, number | null>; excluded: boolean }
export type Targets = { categories: Category[]; holdings: TargetRow[]; total_cents: number; plan: PlanRow[] }

const q = (account: string, category = '') => {
  const p = new URLSearchParams()
  if (account) p.set('account', account)
  if (category) p.set('category', category)
  return p.size ? `?${p}` : ''
}

export const cv = {
  status: () => request<CvStatus>('GET', '/conviction/status'),
  overview: (a: string, category = '') => request<Overview>('GET', `/conviction/overview${q(a, category)}`),
  holdings: (a: string) => request<{ holdings: Position[]; totals: Totals }>('GET', `/conviction/holdings${q(a)}`),
  holding: (id: string, a: string) => request<HoldingDetail>('GET', `/conviction/holding/${encodeURIComponent(id)}${q(a)}`),
  addNote: (id: string, text: string) => request('POST', `/conviction/holding/${encodeURIComponent(id)}/notes`, { text }),
  deleteNote: (id: string, note: number) => request('DELETE', `/conviction/holding/${encodeURIComponent(id)}/notes/${note}`),
  dividends: (a: string, category = '') => request<Dividends>('GET', `/conviction/dividends${q(a, category)}`),
  growth: (a: string, category = '') => request<{ history: HistoryPoint[]; holdings: Position[]; totals: Totals }>('GET', `/conviction/growth${q(a, category)}`),
  transactions: (a: string) => request<{ transactions: CvTxn[] }>('GET', `/conviction/transactions${q(a)}`),
  linkToken: (item_id = '') => request<{ link_token: string }>('POST', '/conviction/link-token', { item_id }),
  exchange: (public_token: string, institution: string, reconnected_item = '') =>
    request('POST', '/conviction/exchange', { public_token, institution, reconnected_item }),
  sync: () => request('POST', '/conviction/sync'),
  removeLink: (item_id: string) => request('DELETE', `/conviction/links/${item_id}`),
  hideAccount: (id: string, hidden: boolean) => request('PATCH', `/conviction/accounts/${id}`, { hidden }),
  saveSettings: (s: Partial<CvSettings>) => request<CvSettings>('POST', '/conviction/settings', s),
  assets: () => request<{ assets: Asset[] }>('GET', '/conviction/assets'),
  addAsset: (a: AssetInput) => request('POST', '/conviction/assets', a),
  changeAsset: (id: number, a: AssetInput) => request('PUT', `/conviction/assets/${id}`, a),
  deleteAsset: (id: number) => request('DELETE', `/conviction/assets/${id}`),
  dip: (a: string) => request<{ holdings: DipRow[]; windows: number[] }>('GET', `/conviction/dip${q(a)}`),
  setDipExcluded: (ids: string[], excluded: boolean) => request<{ ids: string[] }>('PUT', '/conviction/dip/excluded', { ids, excluded }),
  targets: (a: string, amount_cents = 0) => request<Targets>('GET', `/conviction/targets?account=${encodeURIComponent(a)}&amount_cents=${amount_cents}`),
  addCategory: (name: string, target_pct: number) => request('POST', '/conviction/categories', { name, target_pct }),
  changeCategory: (id: number, name: string, target_pct: number) => request('PUT', `/conviction/categories/${id}`, { name, target_pct }),
  deleteCategory: (id: number) => request('DELETE', `/conviction/categories/${id}`),
  categoriesByKind: () => request('POST', '/conviction/categories/by-kind'),
  principles: () => request<Principles>('GET', '/conviction/principles'),
  principlesVersion: (id: number) => request<PrinciplesVersion>('GET', `/conviction/principles/${id}`),
  savePrinciples: (text: string) => request<Principles>('PUT', '/conviction/principles', { text }),
  decisions: (security_id = '') => request<Decisions>('GET', `/conviction/decisions${security_id ? `?security_id=${encodeURIComponent(security_id)}` : ''}`),
  addDecision: (d: DecisionInput) => request<{ id: number }>('POST', '/conviction/decisions', d),
  changeDecision: (id: number, d: DecisionInput) => request<{ id: number }>('PUT', `/conviction/decisions/${id}`, d),
  deleteDecision: (id: number) => request('DELETE', `/conviction/decisions/${id}`),
  news: (f: NewsFilter) => request<NewsList>('GET', `/conviction/news?${new URLSearchParams(Object.entries(f).filter(([, v]) => v !== undefined && v !== '').map(([k, v]) => [k, String(v)])).toString()}`),
  newsMarkers: (ticker: string) => request<{ markers: NewsMarker[] }>('GET', `/conviction/news/markers?ticker=${encodeURIComponent(ticker)}`),
  relabel: (id: number, body: { sentiment?: Sentiment; importance?: Importance }) => request<NewsItem>('PATCH', `/conviction/news/${id}`, body),
  watch: (ticker: string) => request<NewsStatus>('POST', '/conviction/news/watchlist', { ticker }),
  search: (q: string) => request<{ results: SearchHit[] }>('GET', `/conviction/search?q=${encodeURIComponent(q)}`),
  stock: (ticker: string) => request<StockProfile>('GET', `/conviction/stock/${encodeURIComponent(ticker)}`),
  unwatch: (ticker: string) => request<NewsStatus>('DELETE', `/conviction/news/watchlist/${encodeURIComponent(ticker)}`),
  newsSettings: () => request<{ finnhub_key: string; massive_key: string }>('GET', '/conviction/news/settings'),
  saveNewsSettings: (k: { finnhub_key?: string; massive_key?: string }) => request<{ finnhub_key: string; massive_key: string }>('PUT', '/conviction/news/settings', k),
  runNews: () => request<NewsStatus>('POST', '/conviction/news/run'),
  setTarget: (security_id: string, category_id: number | null, target_pct: number) =>
    request('PUT', `/conviction/targets/${encodeURIComponent(security_id)}`, { category_id, target_pct }),
}

/** $1,234 without cents for big figures, with cents under $1,000. */
export function usd(cents: number, opts: { sign?: boolean; whole?: boolean } = {}) {
  const v = Math.abs(cents) / 100
  const whole = opts.whole ?? v >= 1000
  const s = v.toLocaleString(undefined, { style: 'currency', currency: 'USD', maximumFractionDigits: whole ? 0 : 2, minimumFractionDigits: whole ? 0 : 2 })
  if (opts.sign) return cents > 0 ? `+${s}` : cents < 0 ? `−${s}` : s
  return cents < 0 ? `−${s}` : s
}

export function compact(cents: number) {
  return (cents / 100).toLocaleString(undefined, { style: 'currency', currency: 'USD', notation: 'compact', maximumFractionDigits: 1 })
}

export function pct(v: number | null | undefined, sign = false) {
  if (v === null || v === undefined) return '—'
  const s = `${Math.abs(v).toLocaleString(undefined, { maximumFractionDigits: 2 })}%`
  if (!sign) return v < 0 ? `−${s}` : s
  return v > 0 ? `+${s}` : v < 0 ? `−${s}` : s
}

export function tone(v: number | null | undefined) {
  return v === null || v === undefined || v === 0 ? '' : v > 0 ? 'cv-up' : 'cv-down'
}

export function monthLabel(m: string, withYear = false) {
  const d = new Date(m + '-15T12:00:00')
  return d.toLocaleDateString(undefined, withYear ? { month: 'short', year: '2-digit' } : { month: 'short' })
}

export function qty(n: number) {
  return n.toLocaleString(undefined, { maximumFractionDigits: n < 1 ? 6 : 4 })
}
