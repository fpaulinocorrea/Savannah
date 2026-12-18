// Small helper for talking to the Savannah server.

export type Status = { set_up: boolean; signed_in: boolean; name: string; version: string }
export type SystemInfo = {
  version: string
  phone_urls: string[]
  data_folder: string
  conversations_folder: string
}

export type KeyInfo = { saved: boolean; ending: string }
export type Connections = { hospitable: KeyInfo; claude: KeyInfo; plaid?: KeyInfo }
export type TestResult = { ok: boolean; message: string; homes?: string[] }

export type Draft = {
  id: number
  reservation_id: string
  guest_name: string
  property_name: string
  platform: string
  arrival: string
  departure: string
  guest_message: string
  draft_text: string
  status: 'drafting' | 'ready' | 'error' | 'sent'
  error: string
  created_at: string
  sent_at: string | null
}

export type BookGuest = {
  id: number; first_name: string; last_name: string; email: string; phone: string; location: string; language: string; photo: string
  platforms: string[]; first_stay: string; last_stay: string; stays: number; nights: number; cancelled: number
  contact_ok: '' | 'yes' | 'no'; note: string
}
export type BookStay = {
  reservation_id: string; property_name: string; platform: string; arrival: string; departure: string
  nights: number; party: number; status: string; booked: boolean; booking_date: string
}
export type BookGuestFull = BookGuest & { history: BookStay[] }
export type GuestBookList = {
  guests: BookGuest[]; running: boolean; last_at: string | null; error: string
  counts: { all: number; stayed: number; repeat: number; email: number; phone: number; contact_ok: number }
}

export type PastVisit = { arrival: string; departure: string; nights: number; party: number; property_name: string; platform: string; reservation_id: string }
export type PastGuest = BookGuest & { visits: PastVisit[]; times: number; past_nights: number; upcoming: number }
export type PastGuestList = { guests: PastGuest[]; last_at: string | null; running: boolean; error: string }

export type GuestsInfo = {
  hospitable_connected: boolean
  claude_connected: boolean
  mode: 'suggest' | 'auto'
  last_check_at: string | null
  checking: boolean
  last_error: string
  import: { running: boolean; done: number; total: number; finished_at: string | null; error: string }
  memory: { conversations: number; examples: number }
  waiting: Draft[]
  sent: Draft[]
}

export type HooksInfo = { host: string; link: string; last_at: string | null; last_action: string; count: number }
export type Message = { id: string; role: 'guest' | 'host'; body: string; at: string; images?: string[] }

/** Booking-site group, as the server sorts conversations for the inbox filter. */
export type Channel = 'airbnb' | 'vrbo' | 'direct' | 'other'
export type InboxRow = {
  reservation_id: string; guest_name: string; property_name: string; platform: string; channel?: Channel; photo?: string
  arrival: string; departure: string; last_role: 'guest' | 'host'; last_body: string; last_at: string
  needs_reply: boolean; archived: boolean; draft_status: '' | 'drafting' | 'ready' | 'error'; kind?: 'stay' | 'inquiry'
  scheduled?: SchedBrief | null
  early_ok?: boolean  // early check-in was (or is) possible for this stay
}
/** The scheduled message that matters most for one stay (error > waiting for OK > lined up > sent). */
export type SchedBrief = { state: 'planned' | 'waiting' | 'error' | 'sent'; name: string; early_checkin: boolean; mode: 'auto' | 'suggest'; at: string }
export type SchedStatus = SchedBrief & { send_id: number | null; text: string; error: string; rule_id?: number; key?: string; ready?: SchedReady[] }
/** A message you can put in your reply now: one waiting for you, or an early check-in offer the stay qualifies for. */
export type SchedReady = { key: string; rule_id: number; name: string; early_checkin: boolean; state: SchedBrief['state']; send_id: number | null }
/** A message lined up to go out: Hospitable's own, or one of Savannah's automatic messages. */
export type UpcomingMsg = {
  source: 'hospitable' | 'savannah'; id: string; rule_id?: number; title: string; text: string; due_at: string; cancelled: boolean
  reservation_id: string; guest_name: string; property_name: string; arrival: string; departure: string; mode: 'auto' | 'suggest'
}
export type ConvoAction = 'archive' | 'unarchive' | 'replied' | 'unreplied'
export type Conversation = {
  reservation: { id: string; guest_name: string; property_name: string; platform: string; arrival: string; departure: string; status: string; kind?: 'stay' | 'inquiry'; photo?: string; phone?: string }
  messages: Message[]
  draft: Draft | null
  needs_reply: boolean
  archived: boolean
  scheduled?: SchedStatus | null
  early_ok?: boolean
}

export function whenShort(iso: string) {
  if (!iso) return ''
  const d = new Date(iso)
  const mins = (Date.now() - d.getTime()) / 60000
  if (mins < 1) return 'now'
  if (mins < 60) return `${Math.round(mins)}m`
  if (mins < 60 * 24) return `${Math.round(mins / 60)}h`
  if (mins < 60 * 24 * 6) return d.toLocaleDateString(undefined, { weekday: 'short' })
  return d.toLocaleDateString(undefined, { month: 'short', day: 'numeric' })
}

export function messageTime(iso: string) {
  if (!iso) return ''
  return new Date(iso).toLocaleString(undefined, { month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' })
}

export type Bank = {
  id: string; name: string; mask: string; type: string; balance_cents: number | null
  ledger_account_id: number | null; ledger_name: string; institution: string; error: string; item_id: string
}
export type BooksSummary = {
  chart_count: number; chart_from_quickbooks: boolean; quickbooks_history: number
  plaid_keys: boolean; plaid_items_used: number; plaid_item_limit: number; plaid_institutions: string[]; claude_connected: boolean; start_date: string | null; review_count: number
  month: { label: string; in_cents: number; out_cents: number }
  banks: Bank[]; syncing: boolean; last_sync_at: string | null; last_error: string
  last_result: { new: number; rule: number; learned: number; ai: number; unsure: number } | null
}
export type LedgerAccount = { id: number; name: string; type: string; kind: 'income' | 'expense' | 'transfer' | 'owner'; active: boolean; source: string }
export type Txn = {
  id: number; date: string; description: string; merchant: string; amount_cents: number; source: string
  account: string; category_id: number | null; category: string; category_source: string
  needs_review: boolean; suggested_rule: string
  splits: { category_id: number | null; category: string; amount_cents: number; memo: string }[]
}
export type ChartSide = 'own' | 'owe' | 'yours' | 'income' | 'expense'
export type ChartAccount = {
  id: number; name: string; short: string; parent: string; type_key: string; type_label: string; side: ChartSide
  cents: number; entries: number; active: boolean; description: string; source: string; linked: string; linked_short: string; protected: string
}
export type ChartInfo = {
  accounts: ChartAccount[]; totals: Record<ChartSide, number>; profit_so_far: number; year: number
  types: { key: string; label: string; side: ChartSide }[]
}
export type ChartEntry = { txn_id: number; date: string; description: string; other: string; cents: number; can_undo: boolean }
export type ChartDetail = {
  id: number; name: string; side: ChartSide; type_key: string; cents: number
  months: { label: string; cents: number }[]; entries: ChartEntry[]; total_entries: number
  can_delete: boolean; children: number; linked: string
}
export type NewChartAccount = {
  name: string; type_key: string; parent_id: number | null; description: string; opening_cents: number | null; opening_date: string
}
export type ChartChange = { name?: string; parent_id?: number | null; move?: boolean; type_key?: string; description?: string; active?: boolean }
export type ImportFile = { name: string; size: number; kind: '' | 'accounts' | 'transactions' | 'journal' | 'vendors' }
export type JournalPreview = {
  blocks: number; splits_filled: number; splits_still_missing: number; journal_entries: number
  unknown_accounts: string[]; pl_effect: { name: string; cents: number; label: string }[]
  samples: { date: string; name: string; parts: { category: string; cents: number }[] }[]
}
export type Preview = {
  count: number; first: string; last: string; money_in_cents: number; money_out_cents: number
  accounts: { name: string; count: number }[]; skipped: number; skipped_reasons: Record<string, number>
  samples: { date: string; description: string; amount_cents: number; account: string; category: string }[]
}
export type EscrowCmp = { statement_cents: number; savannah_cents: number; difference_cents: number; matches: boolean; note: string; hint: string }
export type EscrowStatement = {
  id: number; statement_date: string; lender: string; file_name: string
  escrow: EscrowCmp | null; loan: EscrowCmp | null
  disbursements: { date: string; label: string; cents: number }[]
}
export type EscrowItem = { date: string; label: string; cents: number; category?: string; fixed_date?: boolean }
export type EscrowResult = { added: EscrowItem[]; found: EscrowItem[]; notes: string[]; escrow_account: string; check: EscrowStatement | null }
export type EscrowInfo = {
  escrow_account: string; loan_account: string; escrow_now_cents: number; loan_now_cents: number | null
  statements: EscrowStatement[]; claude_connected: boolean
}
export type StatementSplit = {
  lines: { part: string; label: string; category_id: number | null; amount_cents: number }[]
  where: string; statement_date: string; lender: string; warning: string
  escrow?: EscrowResult | null
}
export type RuleMode = 'auto' | 'suggest'
export type Rule = { id: number; match: string; direction: string; category: string; times_used: number; mode: RuleMode; split: boolean }

export type ReportRow = { path: string; name: string; depth: number; values: number[]; parent: boolean }
export type ReportSection = { key: string; title: string; rows: ReportRow[]; total: number[] }
export type PL = {
  columns: string[]; ranges: [string, string][]; has_prev: boolean; prev_label: string; range_label: string
  sections: ReportSection[]
  lines: { total_income: number[]; gross_profit: number[] | null; net_operating_income: number[]; net_income: number[] }
  unsorted: { in_cents: number; out_cents: number }
}
export type CashFlow = { columns: string[]; ranges: [string, string][]; range_label: string; sections: ReportSection[]; net_change: number[]; bank_accounts: string[] }
export type Booking = {
  id: string; guest_name: string; property_name: string; platform: string; arrival: string; departure: string
  status: string; payout_cents: number | null; nights: number | null
}
export type Upcoming = {
  saved_at: string | null; error: string; bookings: Booking[]
  months: { month: string; count: number; payout_cents: number; missing: number }[]
  total_cents: number; missing: number
}
export type Stay = Booking & { photo?: string; guests?: number | null }
export type CalendarData = { saved_at: string | null; from: string; today: string; homes: string[]; stays: Stay[]; error: string }
export type ForecastKind = 'income' | 'card' | 'fixed' | 'cost'
export type ForecastEvent = { date: string; kind: ForecastKind; label: string; cents: number }
export type Forecast = {
  today: string; end: string; weeks: number; as_of: string | null; start_cents: number; accounts: string[]
  history: { date: string; cents: number }[]
  events: ForecastEvent[]
  last_year_range: [string, string]
  min_cents: number
  bookings_saved_at: string | null; bookings_error: string; hospitable_connected: boolean
  sources: {
    income: { count: number; cents: number }
    cards: {
      id: string; item_id: string; name: string; balance_cents: number | null; mode: CardMode
      average_cents: number | null; day: number | null
      bill: { statement_cents: number | null; minimum_cents: number | null; due_date: string | null; statement_date: string | null } | null
      bill_problem: { kind: 'permission' | 'plaid' | 'bank' | 'wait' | 'other'; message: string } | null
      last_payments: { date: string; cents: number }[]
      schedule: { date: string; cents: number; why: string }[]
    }[]
    fixed: { label: string; cents: number; day: number }[]
    costs: { id: number; name: string; cents: number; mode: CostMode; new: boolean; count: number }[]
    cleaning: { property: string; cents: number | null; count: number; total_cents: number }[]
    moved_to_card: string[]
  }
}
export type CardMode = 'statement' | 'minimum' | 'average'
export type CostMode = 'last_year' | 'recent' | 'off'
export type ForecastChoices = { cards?: Record<string, CardMode>; categories?: Record<string, CostMode>; cleaning?: Record<string, number | null> }
export type BalanceSheet = {
  dates: string[]; columns: string[]; sections: (ReportSection & { side: 'assets' | 'liabilities' | 'equity' })[]
  totals: { assets: number[]; liabilities: number[]; equity: number[] }; balanced: boolean; liabilities_and_equity: number[]
}
export type Detail = {
  count: number; total_cents: number
  items: { id: number; date: string; description: string; account: string; source: string; cents: number }[]
}
export type Contractor = {
  id: number; name: string; company: string; email: string; phone: string
  street: string; city: string; state: string; zip: string
  tax_last4: string; tin_type: '' | 'SSN' | 'EIN'; qb_name: string; qb_track_1099: boolean; notes: string
  w9_missing: string[]; total_cents: number; card_cents: number; count: number; needs_1099: boolean; near: boolean
  aliases: { id: number; text: string }[]
}
export type PossibleContractor = { key: string; label: string; company: string; total_cents: number; count: number; last: string; sample: string }
export type ContractorsOverview = {
  year: number; years: number[]; threshold_cents: number; contractors: Contractor[]
  possible: PossibleContractor[]; ignored: { id: number; name: string }[]; has_import: boolean
}
export type ContractorPayment = {
  id: number; date: string; description: string; amount_cents: number; method: 'zelle' | 'check' | 'bank' | 'card'
  counts: boolean; skipped: boolean; account: string; category: string
}
export type ContractorFields = Partial<Pick<Contractor, 'name' | 'company' | 'email' | 'phone' | 'street' | 'city' | 'state' | 'zip' | 'notes'>> & { tax_id?: string }
export type BalanceCheck = {
  bank_account_id: string; name: string; card: boolean; ledger_name: string
  chase_cents: number; savannah_cents: number; difference_cents: number; matches: boolean
  balance_at: string | null; suggestion: { id: number; name: string; why?: string } | null; left_out: boolean; full_history: boolean
  waiting?: { id: number; date: string; description: string; amount_cents: number; other: string }[]
  counted_twice?: boolean; in_quickbooks?: boolean
}
export type ReportConfig = {
  preset: string; start: string; end: string
  breakdown: '' | 'month' | 'quarter' | 'year'
  compare: '' | 'prev_period' | 'prev_year'
  show: { total: boolean; pct: boolean; prev: boolean; change: boolean }
  expand: boolean
  view?: 'table' | 'flow'
}
export type SavedView = { id: number; name: string; report: 'pl' | 'cashflow' | 'upcoming' | 'bs'; config: ReportConfig }

export class ApiError extends Error {
  status: number
  constructor(status: number, message: string) {
    super(message)
    this.status = status
  }
}

export interface SiteInfo {
  host: string
  brand: string
  tax_percent: number
  tax_confirmed: boolean
  cleaning_cents: Record<string, number>
  vrbo: Record<string, { rating: number; count: number }>
  stripe: boolean
  stripe_test: boolean
  email: boolean
  mail_from: string
  homes: Record<string, string>
  recent: { id: string; kind: string; status: string; name: string; home: string; arrival: string; departure: string; amount_cents: number; blocked: string; hospitable_code?: string; at: string }[]
  google: boolean
  google_client_id: string
  invoice: { business: string; address: string }
  accounts: { total: number; recent: { name: string; email: string; verified: boolean; ways: string[]; stays: number; since: string }[] }
}

export async function request<T>(method: string, path: string, body?: unknown): Promise<T> {
  let res: Response
  try {
    res = await fetch(`/api${path}`, {
      method,
      credentials: 'same-origin',
      headers: body ? { 'Content-Type': 'application/json' } : undefined,
      body: body ? JSON.stringify(body) : undefined,
    })
  } catch {
    throw new ApiError(0, "Can't reach Savannah. Check that your computer is on and Savannah is running.")
  }
  const data = await res.json().catch(() => ({}))
  if (!res.ok) {
    const detail = typeof data.detail === 'string' ? data.detail : 'Something went wrong. Try again.'
    throw new ApiError(res.status, detail)
  }
  return data as T
}

export type SchedTrigger = {
  timing: string; amount: number; unit: 'minutes' | 'hours' | 'days'; at: string; condition: string; weekday?: number
}
export type SchedAi = { instructions: string; tone: string; max_words: number; must: string[]; never: string[]; fallback: 'hold' | 'template'; weather?: boolean }
export type SchedRule = {
  id: number; name: string; body: string; triggers: SchedTrigger[]; early_checkin: boolean
  homes: string[]; mode: 'auto' | 'suggest'; active: boolean
  kind?: 'template' | 'ai'; ai?: Partial<SchedAi>; images?: string[]
  soon?: { hours: number; body: string } | null
  hospitable?: { title?: string; match?: string[] }; switch?: { previewed?: boolean; hosp_off?: boolean }
  note?: string; group?: string; needs_text?: boolean
}
export type SchedSend = {
  id: number; rule_id: number; rule_name: string; reservation_id: string; guest_name: string; property_name: string
  arrival: string; departure: string; due_at: string | null; text: string; status: 'waiting' | 'sent' | 'skipped' | 'error'
  error: string; sent_at: string | null; notes?: string; target?: string
}
export type SchedUpcoming = {
  rule_id: number; rule_name: string; trigger: number; mode: 'auto' | 'suggest'; due_at: string; kind?: string
  guest_name: string; property_name: string; arrival: string; departure: string
}
export type SchedStay = { id: string; guest_name: string; property_name: string; arrival: string; departure: string }
export type ScheduledInfo = {
  rules: SchedRule[]; waiting: SchedSend[]; recent: SchedSend[]; upcoming: SchedUpcoming[]; homes: string[]
  checkin_time: string; checkout_time: string; timings: Record<string, string>; conditions: Record<string, string>
  stays?: SchedStay[]; groups?: { key: string; label: string }[]; fields?: Record<string, string>; weekdays?: string[]
}
export type Property = {
  id: string; home: string; short_name: string; picture: string; city: string; state: string; address: string
  bedrooms: number | null; checkin: string; checkout: string
  messages_on: number; messages_off: number; to_switch: number
}
export type HomeField = { key: string; label: string; value: string }
export type HospSchedule = { ok: boolean; counts: Record<string, number>; rows: { title: string; due_at: string; guest_name: string; reservation_id: string }[]; error: string }
export type SchedRuleBody = Omit<SchedRule, 'id'>

export const api = {
  status: () => request<Status>('GET', '/status'),
  setup: (name: string, password: string) => request('POST', '/setup', { name, password }),
  login: (password: string) => request('POST', '/login', { password }),
  logout: () => request('POST', '/logout'),
  system: () => request<SystemInfo>('GET', '/system'),
  changePassword: (current: string, next: string) => request('POST', '/password', { current, new: next }),

  connections: () => request<Connections>('GET', '/connections'),
  hooks: () => request<HooksInfo>('GET', '/hooks'),
  site: () => request<SiteInfo>('GET', '/site'),
  confirmSiteBooking: (id: string) => request<{ status: string; blocked: string; hospitable_code: string; email: string }>('POST', `/site/booking/${encodeURIComponent(id)}/confirm`),
  saveSite: (body: Partial<{ host: string; brand: string; tax_percent: number; cleaning_cents: Record<string, number>; stripe_key: string; vrbo: Record<string, { rating: number; count: number }>; resend_key: string; mail_from: string; google_client_id: string; google_client_secret: string; invoice_business: string; invoice_address: string }>) => request<SiteInfo>('POST', '/site', body),
  cancelSiteBooking: (id: string) => request<{ status: string; refunded_cents: number }>('POST', `/site/booking/${encodeURIComponent(id)}/cancel`),
  testSiteEmail: (to: string) => request<{ ok: boolean }>('POST', '/site/test-email', { to }),
  setHookHost: (host: string) => request<HooksInfo>('POST', '/hooks', { host }),
  testHooks: () => request<{ ok: boolean; message: string }>('POST', '/hooks/test'),
  saveKey: (name: 'hospitable' | 'claude', key: string) => request<TestResult>('POST', `/connections/${name}`, { key }),
  testKey: (name: 'hospitable' | 'claude') => request<TestResult>('POST', `/connections/${name}/test`),
  removeKey: (name: 'hospitable' | 'claude') => request('DELETE', `/connections/${name}`),

  guests: () => request<GuestsInfo>('GET', '/guests'),
  guestBook: () => request<GuestBookList>('GET', '/guestbook'),
  pastGuests: () => request<PastGuestList>('GET', '/guestbook/past'),
  guestBookOne: (id: number) => request<BookGuestFull>('GET', `/guestbook/${id}`),
  guestBookEdit: (id: number, change: { contact_ok?: string; note?: string }) => request<BookGuest>('PATCH', `/guestbook/${id}`, change),
  guestBookRefresh: () => request<{ ok: boolean; error?: string }>('POST', '/guestbook/refresh'),
  checkNow: () => request('POST', '/guests/check'),
  learn: () => request('POST', '/guests/learn'),
  inbox: (view: 'inbox' | 'archived', q = '', offset = 0, channel: Channel | '' = '', early = false) =>
    request<{ total: number; waiting: number; archived: number; early: number; items: InboxRow[] }>(
      'GET', `/guests/inbox?view=${view}&q=${encodeURIComponent(q)}&offset=${offset}${channel ? `&channel=${channel}` : ''}${early ? '&early=true' : ''}`,
    ),
  convoState: (ids: string[], action: ConvoAction) => request<{ ok: boolean; changed: number }>('POST', '/guests/state', { ids, action }),
  conversation: (reservationId: string, fresh = false) =>
    request<Conversation>('GET', `/guests/conversation/${encodeURIComponent(reservationId)}${fresh ? '?fresh=true' : ''}`),
  reply: (reservationId: string, text: string) =>
    request<Conversation>('POST', `/guests/conversation/${encodeURIComponent(reservationId)}/send`, { text }),
  suggest: (reservationId: string) =>
    request('POST', `/guests/conversation/${encodeURIComponent(reservationId)}/suggest`),
  send: (id: number, text: string) => request('POST', `/drafts/${id}/send`, { text }),
  rewrite: (id: number, adjust = '') => request('POST', `/drafts/${id}/rewrite`, { adjust }),
  improve: (reservationId: string, text: string, adjust = '') => request<{ text: string }>('POST', `/guests/conversation/${reservationId}/improve`, { text, adjust }),
  skip: (id: number) => request('POST', `/drafts/${id}/skip`),

  scheduled: () => request<ScheduledInfo>('GET', '/scheduled'),
  addSchedRule: (b: SchedRuleBody) => request<SchedRule>('POST', '/scheduled/rules', b),
  saveSchedRule: (id: number, b: SchedRuleBody) => request<SchedRule>('PUT', `/scheduled/rules/${id}`, b),
  deleteSchedRule: (id: number) => request('DELETE', `/scheduled/rules/${id}`),
  schedTimes: (checkin_time: string, checkout_time: string) => request('POST', '/scheduled/times', { checkin_time, checkout_time }),
  schedPreview: (body: string, reservation_id = '', home = '', soon_hours = 0) =>
    request<{ text: string; missing: string[]; later: string[]; sample: boolean; gets_soon: boolean | null; stay: Partial<SchedStay> }>('POST', '/scheduled/preview', { body, reservation_id, home, soon_hours }),
  schedSend: (id: number, text: string, force = false) => request('POST', `/scheduled/sends/${id}/send`, { text, force }),
  schedActive: (id: number, active: boolean) => request<SchedRule>('POST', `/scheduled/rules/${id}/active`, { active }),
  schedSwitch: (id: number, previewed: boolean, hosp_off: boolean) => request<SchedRule>('POST', `/scheduled/rules/${id}/switch`, { previewed, hosp_off }),
  aiSample: (ai: SchedAi, reservation_id: string) => request<{ text: string; ok: boolean; checks: string }>('POST', '/scheduled/ai-sample', { ai, reservation_id }),
  hospSchedule: (home: string) => request<HospSchedule>('GET', `/scheduled/hospitable?home=${encodeURIComponent(home)}`),
  homeFields: (home: string) => request<{ home: string; fields: HomeField[] }>('GET', `/scheduled/home-fields?home=${encodeURIComponent(home)}`),
  saveHomeFields: (home: string, fields: { label: string; value: string; key?: string }[]) =>
    request<{ home: string; fields: HomeField[] }>('PUT', '/scheduled/home-fields', { home, fields }),
  properties: (refresh = false) => request<{ properties: Property[]; error: string }>('GET', `/properties${refresh ? '?refresh=true' : ''}`),
  schedCompose: (r: SchedReady, reservation_id: string) =>
    request<{ text: string; notes: string }>('POST', '/scheduled/compose', { key: r.key, rule_id: r.rule_id, reservation_id }),
  schedHandled: (r: SchedReady, reservation_id: string, status: 'sent' | 'skipped', text = '') =>
    request('POST', '/scheduled/handled', { key: r.key, rule_id: r.rule_id, reservation_id, status, text }),
  lined: (refresh = false) => request<{ ok: boolean; items: UpcomingMsg[]; error: string }>('GET', `/scheduled/upcoming${refresh ? '?refresh=true' : ''}`),
  upcomingAct: (m: UpcomingMsg, action: 'cancel' | 'restore') =>
    request('POST', `/scheduled/upcoming/${action}`, { source: m.source, id: m.id, reservation_id: m.reservation_id, rule_id: m.rule_id ?? 0 }),
  schedSkip: (id: number) => request('POST', `/scheduled/sends/${id}/skip`),

  books: () => request<BooksSummary>('GET', '/books/summary'),
  accounts: () => request<LedgerAccount[]>('GET', '/books/accounts'),
  addAccount: (name: string, type: string) => request<LedgerAccount>('POST', '/books/accounts', { name, type }),
  chart: () => request<ChartInfo>('GET', '/books/chart'),
  chartAccount: (id: number, offset = 0) => request<ChartDetail>('GET', `/books/chart/${id}?offset=${offset}`),
  addChartAccount: (body: NewChartAccount) => request<{ id: number; name: string }>('POST', '/books/chart', body),
  changeChartAccount: (id: number, body: ChartChange) => request<{ ok: boolean; name: string }>('PATCH', `/books/chart/${id}`, body),
  deleteChartAccount: (id: number) => request('DELETE', `/books/chart/${id}`),
  mergeChartAccount: (id: number, into_id: number) => request<{ ok: boolean; moved: number; into: string }>('POST', `/books/chart/${id}/merge`, { into_id }),
  balanceOn: (id: number, date: string) => request<{ cents: number }>('GET', `/books/chart/${id}/balance-on?date=${date}`),
  setBalance: (id: number, cents: number, date: string, other_id: number | null) =>
    request<{ ok: boolean; difference_cents: number }>('POST', `/books/chart/${id}/set-balance`, { cents, date, other_id }),
  undoChartEntry: (txnId: number) => request('DELETE', `/books/chart/entries/${txnId}`),
  starterChart: () => request<{ added: number }>('POST', '/books/starter-chart'),
  importFiles: () => request<{ folder: string; files: ImportFile[] }>('GET', '/books/imports'),
  importAccounts: (file: string) => request<{ added: number; updated: number }>('POST', '/books/import/accounts', { file }),
  previewHistory: (file: string, flip: boolean) => request<Preview>('POST', '/books/import/transactions/preview', { file, flip }),
  importHistory: (file: string, flip: boolean) =>
    request<{ added: number; already_there: number; start_date: string }>('POST', '/books/import/transactions', { file, flip }),
  setStartDate: (date: string) => request('POST', '/books/start-date', { date }),
  transactions: (view: 'review' | 'all', q = '', month = '', offset = 0) =>
    request<{ total: number; items: Txn[] }>(
      'GET', `/books/transactions?view=${view}&q=${encodeURIComponent(q)}&month=${month}&offset=${offset}`,
    ),
  setCategory: (id: number, category_id: number, always = false, match = '', mode: RuleMode = 'auto') =>
    request<{ ok: boolean; also_sorted: number }>('POST', `/books/transactions/${id}/category`, { category_id, always, match, mode }),
  contractors: (year: number) => request<ContractorsOverview>('GET', `/contractors?year=${year}`),
  contractorPayments: (id: number, year: number) => request<ContractorPayment[]>('GET', `/contractors/${id}/payments?year=${year}`),
  addContractor: (f: ContractorFields) => request<{ id: number }>('POST', '/contractors', f),
  editContractor: (id: number, f: ContractorFields) => request('PATCH', `/contractors/${id}`, f),
  removeContractor: (id: number) => request('DELETE', `/contractors/${id}`),
  restoreContractor: (id: number) => request('POST', `/contractors/${id}/restore`),
  addAlias: (id: number, text: string) => request('POST', `/contractors/${id}/aliases`, { text }),
  removeAlias: (id: number, aid: number) => request('DELETE', `/contractors/${id}/aliases/${aid}`),
  sortPossible: (key: string, action: 'add' | 'merge' | 'ignore', into?: number) => request('POST', '/contractors/possible', { key, action, into }),
  skipPayment: (txn: number, skip: boolean) => request('POST', `/contractors/payments/${txn}/skip`, { skip }),
  importVendors: (file: string) => request<{ added: number; updated: number; tracked: number }>('POST', '/contractors/import', { file }),
  backToReview: (id: number) => request<{ ok: boolean }>('POST', `/books/transactions/${id}/review`),
  setRuleMode: (id: number, mode: RuleMode) => request<{ ok: boolean; filed: number }>('POST', `/books/rules/${id}/mode`, { mode }),
  rules: () => request<Rule[]>('GET', '/books/rules'),
  splitTxn: (id: number, lines: { category_id: number; amount_cents: number; memo: string }[], remember: boolean, match: string) =>
    request('POST', `/books/transactions/${id}/split`, { lines, remember, match }),
  previewJournal: (file: string) => request<JournalPreview>('POST', '/books/import/journal/preview', { file }),
  importJournal: (file: string) => request<{ splits_filled: number; journal_entries: number }>('POST', '/books/import/journal', { file }),
  deleteRule: (id: number) => request('DELETE', `/books/rules/${id}`),
  runRules: () => request<{ sorted: number }>('POST', '/books/rules/run'),

  pl: (c: ReportConfig) =>
    request<PL>('GET', `/reports/pl?start=${c.start}&end=${c.end}&breakdown=${c.breakdown}&compare=${c.compare}`),
  cashflow: (c: ReportConfig) => request<CashFlow>('GET', `/reports/cashflow?start=${c.start}&end=${c.end}&breakdown=${c.breakdown}`),
  upcoming: (refresh = false) => request<Upcoming>('GET', `/reports/upcoming${refresh ? '?refresh=true' : ''}`),
  calendar: async (refresh = false): Promise<CalendarData> => {
    try {
      return await request<CalendarData>('GET', `/calendar${refresh ? '?refresh=true' : ''}`)
    } catch (e) {
      // Before Savannah restarts with the calendar engine: use the upcoming bookings it already has.
      if (!(e instanceof ApiError) || e.status !== 404) throw e
      const u = await request<Upcoming>('GET', `/reports/upcoming${refresh ? '?refresh=true' : ''}`)
      const today = new Date().toLocaleDateString('en-CA')
      return { saved_at: u.saved_at, from: today, today, homes: [...new Set(u.bookings.map((b) => b.property_name).filter(Boolean))].sort(), stays: u.bookings, error: u.error }
    }
  },
  forecast: (refresh = false) => request<Forecast>('GET', `/reports/forecast${refresh ? '?refresh=true' : ''}`),
  setForecastChoices: (c: ForecastChoices) => request('POST', '/reports/forecast/choices', c),
  setForecastMin: (cents: number) => request<{ min_cents: number }>('POST', '/reports/forecast/minimum', { cents }),
  sankeyArt: (diagram: unknown) => request<{ editor_url: string }>('POST', '/reports/sankeyart', { diagram }),
  balanceSheet: (asOf: string, compare: string) => request<BalanceSheet>('GET', `/reports/balance-sheet?as_of=${asOf}&compare=${compare}`),
  detail: (report: 'pl' | 'cashflow' | 'bs', path: string, start: string, end: string) =>
    request<Detail>('GET', `/reports/detail?report=${report}&path=${encodeURIComponent(path)}&start=${start}&end=${end}`),
  balanceCheck: () => request<BalanceCheck[]>('GET', '/books/balance-check'),
  leaveOut: (id: string, leave_out: boolean) => request('POST', `/books/bank-accounts/${id}/leave-out`, { leave_out }),
  useHistory: (id: string) => request<{ transactions: number; starting_balance_cents: number }>('POST', `/books/bank-accounts/${id}/use-history`),
  dataRange: () => request<{ first: string | null; last: string | null }>('GET', '/reports/range'),
  views: () => request<SavedView[]>('GET', '/reports/views'),
  saveView: (name: string, report: SavedView['report'], config: ReportConfig) =>
    request<SavedView>('POST', '/reports/views', { name, report, config }),
  deleteView: (id: number) => request('DELETE', `/reports/views/${id}`),
  syncBank: () => request('POST', '/books/sync'),
  mapBank: (id: string, ledger_account_id: number) => request('POST', `/books/bank-accounts/${id}`, { ledger_account_id }),
  savePlaid: (client_id: string, secret: string) => request<TestResult>('POST', '/connections/plaid', { client_id, secret }),
  removePlaid: () => request('DELETE', '/connections/plaid'),
  plaidLinkToken: (item_id = '', products: string[] = []) => request<{ link_token: string }>('POST', '/plaid/link-token', { item_id, products }),
  plaidExchange: (public_token: string, institution: string, reconnected_item = '') =>
    request('POST', '/plaid/exchange', { public_token, institution, reconnected_item }),
  escrow: () => request<EscrowInfo>('GET', '/books/escrow'),
  readMortgageStatement: async (file: File) => {
    const body = new FormData()
    body.append('file', file)
    const res = await fetch('/api/books/escrow/statement', { method: 'POST', body, credentials: 'same-origin' })
    const data = await res.json().catch(() => ({}))
    if (!res.ok) throw new ApiError(res.status, data.detail || 'Could not read that statement.')
    return data as EscrowResult
  },
  readStatement: async (txnId: number, file: File) => {
    const body = new FormData()
    body.append('file', file)
    const res = await fetch(`/api/books/transactions/${txnId}/statement`, { method: 'POST', body, credentials: 'same-origin' })
    const data = await res.json().catch(() => ({}))
    if (!res.ok) throw new ApiError(res.status, data.detail || 'Could not read that statement.')
    return data as StatementSplit
  },
  upload: async (file: File) => {
    const body = new FormData()
    body.append('file', file)
    const res = await fetch('/api/books/imports/upload', { method: 'POST', body, credentials: 'same-origin' })
    const data = await res.json().catch(() => ({}))
    if (!res.ok) throw new ApiError(res.status, typeof data.detail === 'string' ? data.detail : 'Upload failed. Try again.')
    return data as { name: string; kind: string }
  },
}

export function money(cents: number, sign = false) {
  const s = (Math.abs(cents) / 100).toLocaleString(undefined, { style: 'currency', currency: 'USD' })
  if (!sign) return s
  return cents > 0 ? `+${s}` : cents < 0 ? `−${s}` : s
}

export function shortDate(iso: string) {
  return new Date(iso + 'T12:00:00').toLocaleDateString(undefined, { month: 'short', day: 'numeric' })
}

export function longDate(iso: string) {
  return new Date(iso + 'T12:00:00').toLocaleDateString(undefined, { month: 'long', day: 'numeric', year: 'numeric' })
}

// ---------- small display helpers ----------

export function platformName(p: string) {
  const k = p.toLowerCase()
  if (k.includes('airbnb')) return 'Airbnb'
  if (k.includes('homeaway') || k.includes('vrbo')) return 'Vrbo'
  if (k.includes('booking')) return 'Booking.com'
  if (k.includes('website')) return 'Website'
  if (k.includes('direct') || k.includes('manual')) return 'Direct'
  return p || 'Booking'
}

/** The same grouping as the server's, for screens that only have the raw platform. */
export function channelOf(p: string): Channel {
  const k = (p || '').toLowerCase()
  if (k.includes('airbnb')) return 'airbnb'
  if (k.includes('homeaway') || k.includes('vrbo')) return 'vrbo'
  if (k.includes('direct') || k.includes('manual') || k.includes('website')) return 'direct'
  return 'other'
}

export function stayDates(arrival: string, departure: string) {
  const fmt = (s: string) =>
    s ? new Date(s + 'T12:00:00').toLocaleDateString(undefined, { month: 'short', day: 'numeric' }) : ''
  return arrival ? `${fmt(arrival)} – ${fmt(departure)}` : ''
}

export function timeAgo(iso: string | null) {
  if (!iso) return 'not yet'
  const mins = Math.round((Date.now() - new Date(iso).getTime()) / 60000)
  if (mins < 1) return 'just now'
  if (mins < 60) return `${mins} min ago`
  const h = Math.round(mins / 60)
  if (h < 24) return `${h} hr ago`
  return `${Math.round(h / 24)} days ago`
}
