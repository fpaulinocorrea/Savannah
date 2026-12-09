import { useState, type FormEvent, type ReactNode } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { Pencil, Plus, Trash2 } from 'lucide-react'
import { ApiError } from '../api'
import { cv, qty, usd, type Decision, type DecisionAction, type DecisionInput, type NeedsGroup } from './cvApi'
import { Failed, Head, Loading, Panel, Tabs, useLoad } from './Parts'
import { useCv } from './ConvictionApp'

export const ACTION_LABEL: Record<DecisionAction, string> = { buy: 'Buy', add: 'Add', trim: 'Trim', sell: 'Sell', hold: 'Hold', pass: 'Pass' }
const ACTION_HINT: Record<DecisionAction, string> = {
  buy: 'A first purchase', add: 'Buy more of something you own', trim: 'Sell part of a position', sell: 'Sell all of it',
  hold: 'Thought about it and kept it as it is', pass: 'Looked at it and decided not to buy',
}
const today = () => { const d = new Date(); return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}` }

export function dayLabel(d: string) {
  return new Date(d + 'T12:00:00').toLocaleDateString(undefined, { month: 'short', day: 'numeric', year: 'numeric' })
}

type Prefill = Partial<DecisionInput> & { label?: string; tradesNote?: string }

/** Write or change a decision. Used on the Decisions page and on each holding's page. */
export function DecisionForm({ editing, prefill, lockTicker, onDone, onCancel }: {
  editing?: Decision; prefill?: Prefill; lockTicker?: boolean; onDone: (id?: number) => void; onCancel: () => void
}) {
  const principles = useLoad(() => cv.principles(), [])
  const [f, setF] = useState<DecisionInput>(() => ({
    security_id: editing?.security_id ?? prefill?.security_id ?? '', ticker: editing?.ticker ?? prefill?.ticker ?? '',
    action: editing?.action ?? prefill?.action ?? 'buy', decided_on: editing?.decided_on ?? prefill?.decided_on ?? today(),
    rationale: editing?.rationale ?? prefill?.rationale ?? '', broken_rules: editing?.broken_rules ?? prefill?.broken_rules ?? [],
    override_reason: editing?.override_reason ?? prefill?.override_reason ?? '',
    source: editing?.source ?? prefill?.source ?? 'manual', standing: editing?.standing ?? prefill?.standing ?? false, ended_on: editing?.ended_on ?? null,
    trades: editing?.trades ?? prefill?.trades ?? [],
    verdict: prefill?.verdict, checks: prefill?.checks, consultation_id: prefill?.consultation_id,
  }))
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')
  // An old decision keeps the rules it was judged against; a new one uses today's.
  const rules = editing?.principles_id ? editing.rules : principles.data?.current.rules ?? []
  const trades = f.action === 'buy' || f.action === 'add' ? 'buy' : f.action === 'trim' || f.action === 'sell' ? 'sale' : ''

  async function save(e: FormEvent) {
    e.preventDefault()
    setBusy(true)
    setErr('')
    try {
      if (editing) { await cv.changeDecision(editing.id, f); onDone(editing.id) }
      else onDone((await cv.addDecision(f)).id)
    } catch (x) { setErr((x as ApiError).message); setBusy(false) }
  }
  const toggleRule = (n: number) =>
    setF({ ...f, broken_rules: f.broken_rules.includes(n) ? f.broken_rules.filter((x) => x !== n) : [...f.broken_rules, n].sort((a, b) => a - b) })

  return (
    <form className="cv-form cv-decision-form" onSubmit={save}>
      {prefill?.tradesNote && <p className="cv-note">{prefill.tradesNote}</p>}
      {f.verdict && <p className="cv-dec-verdict cv-note"><b>Buffet:</b> {f.verdict}</p>}
      <div className="cv-form-row">
        <label className="field cv-field">
          <span>Ticker</span>
          {lockTicker || editing
            ? <b className="cv-locked">{f.ticker || prefill?.label}</b>
            : <input className="cv-select" value={f.ticker} autoCapitalize="characters" placeholder="NVDA"
                onChange={(e) => setF({ ...f, ticker: e.target.value.toUpperCase(), security_id: '' })} required />}
        </label>
        <label className="field cv-field">
          <span>Date</span>
          <input className="cv-select" type="date" value={f.decided_on} max={today()} onChange={(e) => setF({ ...f, decided_on: e.target.value })} required />
        </label>
      </div>
      <fieldset className="cv-fieldset">
        <legend>What you did</legend>
        <div className="cv-action-pick">
          {(Object.keys(ACTION_LABEL) as DecisionAction[]).map((a) => (
            <label key={a} className={f.action === a ? 'is-on' : ''} title={ACTION_HINT[a]}>
              <input type="radio" name="action" value={a} checked={f.action === a} onChange={() => setF({ ...f, action: a })} />{ACTION_LABEL[a]}
            </label>
          ))}
        </div>
        <small className="muted">{ACTION_HINT[f.action]}.</small>
      </fieldset>
      <label className="field cv-field">
        <span>Why</span>
        <textarea className="cv-textarea" rows={4} value={f.rationale} onChange={(e) => setF({ ...f, rationale: e.target.value })}
          placeholder="What you see in the business, what the price says, what would make you change your mind." required />
      </label>
      {trades && (
        <label className="cv-check">
          <input type="checkbox" checked={f.standing} onChange={(e) => setF({ ...f, standing: e.target.checked })} />
          A standing plan: it covers every {trades} of {f.ticker || 'this ticker'} from this date until I end it
        </label>
      )}
      {f.standing && editing && (
        <label className="field cv-field">
          <span>Plan ended on (leave empty while it runs)</span>
          <input className="cv-select" type="date" value={f.ended_on ?? ''} onChange={(e) => setF({ ...f, ended_on: e.target.value || null })} />
        </label>
      )}
      <fieldset className="cv-fieldset">
        <legend>Does this go against any of your principles?</legend>
        {principles.error ? <p className="error small">{principles.error}</p> : !principles.data ? <Loading rows={1} /> : rules.length === 0 ? (
          <p className="muted small">You haven’t written any yet. <Link to="/conviction/principles">Write your principles</Link>.</p>
        ) : (
          <ul className="cv-rule-pick">
            {rules.map((r, i) => (
              <li key={i}>
                <label className={f.broken_rules.includes(i + 1) ? 'is-broken' : ''}>
                  <input type="checkbox" checked={f.broken_rules.includes(i + 1)} onChange={() => toggleRule(i + 1)} />
                  <b>{i + 1}</b><span>{r}</span>
                </label>
              </li>
            ))}
          </ul>
        )}
        {f.broken_rules.length > 0 && (
          <label className="field cv-field cv-override-why">
            <span>Override: in one line, why are you doing it anyway?</span>
            <input className="cv-select" value={f.override_reason} onChange={(e) => setF({ ...f, override_reason: e.target.value })} required />
          </label>
        )}
      </fieldset>
      <div className="cv-form-actions">
        <button className="btn cv-btn-primary" disabled={busy}>{busy ? 'Saving…' : editing ? 'Save changes' : 'Save the decision'}</button>
        <button type="button" className="btn btn-small" onClick={onCancel}>Cancel</button>
        {err && <span className="error small" role="alert">{err}</span>}
      </div>
    </form>
  )
}

export function DecisionTags({ d }: { d: Decision }) {
  return (
    <span className="cv-dec-tags">
      <span className={`cv-action cv-action-${d.action}`}>{ACTION_LABEL[d.action]}</span>
      {d.override && <span className="cv-flag cv-flag-override">Override</span>}
      {d.source === 'after_the_fact' && <span className="cv-flag">After the fact</span>}
      {d.source === 'consultation' && <span className="cv-flag">With Buffet</span>}
      {d.standing && <span className="cv-flag">{d.ended_on ? `Plan ended ${dayLabel(d.ended_on)}` : 'Standing plan'}</span>}
    </span>
  )
}

export function DecisionCard({ d, showTicker = true, onEdit, onDelete }: { d: Decision; showTicker?: boolean; onEdit: () => void; onDelete: () => void }) {
  return (
    <article className={`cv-decision${d.override ? ' is-override' : ''}`}>
      <header>
        <span className="cv-dec-date">{dayLabel(d.decided_on)}</span>
        {showTicker && (d.security_id
          ? <Link className="cv-row-link cv-dec-ticker" to={`/conviction/holdings/${encodeURIComponent(d.security_id)}`}>{d.ticker}</Link>
          : <b className="cv-dec-ticker">{d.ticker}</b>)}
        <DecisionTags d={d} />
        <span className="cv-row-actions">
          <button className="cv-icon-btn" aria-label={`Change the ${d.ticker} decision`} onClick={onEdit}><Pencil size={16} aria-hidden="true" /></button>
          <button className="cv-icon-btn" aria-label={`Delete the ${d.ticker} decision`} onClick={onDelete}><Trash2 size={16} aria-hidden="true" /></button>
        </span>
      </header>
      <p className="cv-dec-why">{d.rationale}</p>
      {d.override && (
        <p className="cv-dec-override">
          Broke {d.broken_rules.map((n) => <span key={n} title={d.rules[n - 1]}>rule {n}{d.rules[n - 1] ? ` (“${d.rules[n - 1]}”)` : ''}</span>).reduce<ReactNode[]>((a, x, i) => (i ? [...a, ', ', x] : [x]), [])}.{' '}
          <b>Why:</b> {d.override_reason}
        </p>
      )}
      {d.verdict && <p className="cv-dec-verdict"><b>Buffet:</b> {d.verdict}</p>}
      <footer className="muted small">
        {d.principles_version ? `Judged against principles v${d.principles_version}` : 'No principles written yet when decided'}
        {d.trades.length > 0 && ` · covers ${d.trades.length} ${d.trades.length === 1 ? 'trade' : 'trades'}`}
      </footer>
    </article>
  )
}

export function NeedsList({ needs, onWrite }: { needs: NeedsGroup[]; onWrite: (g: NeedsGroup) => void }) {
  return (
    <ul className="cv-needs">
      {needs.map((g) => {
        const total = g.trades.reduce((a, t) => a + t.cents, 0)
        const shares = g.trades.reduce((a, t) => a + t.quantity, 0)
        return (
          <li key={g.security_id + g.side} className={g.overdue ? 'is-overdue' : ''}>
            <div>
              <b>{g.ticker || g.name}</b> <span className="muted">{g.side === 'buy' ? 'bought' : 'sold'} {qty(shares)} for {usd(total)}</span>
              <small className="muted">{g.trades.length} {g.trades.length === 1 ? 'trade' : 'trades'}, {g.first === g.last ? dayLabel(g.first) : `${dayLabel(g.first)} – ${dayLabel(g.last)}`}
                {g.overdue ? ' · needs a decision' : ' · recent'}</small>
            </div>
            <button className="btn btn-small" onClick={() => onWrite(g)}>Write the decision</button>
          </li>
        )
      })}
    </ul>
  )
}

export function needsPrefill(g: NeedsGroup): Prefill {
  const n = g.trades.length
  return {
    security_id: g.security_id, ticker: g.ticker, label: g.ticker || g.name, action: g.side === 'buy' ? 'add' : 'trim',
    decided_on: g.first, source: 'after_the_fact', trades: g.trades.map((t) => t.id),
    tradesNote: `Written after the fact for ${n} ${g.side === 'buy' ? (n === 1 ? 'buy' : 'buys') : (n === 1 ? 'sale' : 'sales')} of ${g.ticker || g.name}. It will be tagged “After the fact”.`,
  }
}

type Filter = 'all' | 'override' | 'after'

export default function Decisions() {
  const [params] = useSearchParams()
  const { refresh } = useCv()
  const { data, error, reload } = useLoad(() => cv.decisions(), [])
  const [form, setForm] = useState<{ editing?: Decision; prefill?: Prefill } | null>(() => (params.get('new') !== null ? { prefill: { ticker: params.get('new') || '' } } : null))
  const [filter, setFilter] = useState<Filter>('all')
  const [q, setQ] = useState('')

  if (error) return <Failed error={error} retry={reload} />
  if (!data) return <Loading rows={5} />
  const done = () => { setForm(null); reload(); refresh() }
  const remove = async (d: Decision) => {
    if (!window.confirm(`Delete the ${d.ticker} decision from ${dayLabel(d.decided_on)}? This can’t be undone.`)) return
    await cv.deleteDecision(d.id).catch(() => {})
    reload()
    refresh()
  }
  const shown = data.decisions.filter((d) =>
    (filter === 'all' || (filter === 'override' ? d.override : d.source === 'after_the_fact')) && (!q || d.ticker.includes(q.toUpperCase())))
  const overrides = data.decisions.filter((d) => d.override).length

  return (
    <div className="cv-page">
      <Head title="Decisions">
        {!form && <button className="btn cv-btn-primary" onClick={() => setForm({})}><Plus size={16} aria-hidden="true" /> Write a decision</button>}
      </Head>
      <p className="muted cv-lede">The why behind every buy and sale, written before you act (or right after). Trades come in from your brokerage; any without a decision show up here.</p>
      {form && (
        <Panel title={form.editing ? `Change the ${form.editing.ticker} decision` : 'New decision'}>
          <DecisionForm editing={form.editing} prefill={form.prefill} lockTicker={!!form.prefill?.security_id} onDone={done} onCancel={() => setForm(null)} />
        </Panel>
      )}
      {data.needs.length > 0 && (
        <Panel title={`Trades without a decision (${data.needs.length})`}>
          <NeedsList needs={data.needs} onWrite={(g) => { setForm({ prefill: needsPrefill(g) }); window.scrollTo({ top: 0, behavior: 'smooth' }) }} />
        </Panel>
      )}
      <Panel title="Your decisions" action={data.decisions.length > 0 && (
        <div className="cv-head-tools">
          <input className="cv-search" type="search" placeholder="Ticker" aria-label="Filter by ticker" value={q} onChange={(e) => setQ(e.target.value)} />
          <Tabs label="Show" value={filter} onChange={setFilter}
            options={[{ id: 'all', label: `All (${data.decisions.length})` }, { id: 'override', label: `Overrides (${overrides})` }, { id: 'after', label: 'After the fact' }]} />
        </div>
      )}>
        {data.decisions.length === 0 ? (
          <p className="muted">No decisions yet. Write one before your next buy or sale{data.needs.length ? ', or start from a trade above' : ''}.</p>
        ) : shown.length === 0 ? (
          <p className="muted">Nothing matches.</p>
        ) : (
          <div className="cv-decisions">
            {shown.map((d) => <DecisionCard key={d.id} d={d} onEdit={() => { setForm({ editing: d }); window.scrollTo({ top: 0, behavior: 'smooth' }) }} onDelete={() => remove(d)} />)}
          </div>
        )}
      </Panel>
    </div>
  )
}

/** The decisions panel on a holding's page. */
export function HoldingDecisions({ securityId, ticker }: { securityId: string; ticker: string }) {
  const { refresh } = useCv()
  const { data, error, reload } = useLoad(() => cv.decisions(securityId), [securityId])
  const [form, setForm] = useState<{ editing?: Decision; prefill?: Prefill } | null>(null)
  const done = () => { setForm(null); reload(); refresh() }
  const remove = async (d: Decision) => {
    if (!window.confirm(`Delete the ${d.ticker} decision from ${dayLabel(d.decided_on)}? This can’t be undone.`)) return
    await cv.deleteDecision(d.id).catch(() => {})
    reload()
    refresh()
  }
  return (
    <Panel title="Decisions" action={!form && <button className="btn btn-small" onClick={() => setForm({ prefill: { security_id: securityId, ticker, label: ticker } })}><Plus size={16} aria-hidden="true" /> Write a decision</button>}>
      {error ? <p className="error small">{error}</p> : !data ? <Loading rows={2} /> : (
        <>
          {form && <DecisionForm editing={form.editing} prefill={form.prefill} lockTicker onDone={done} onCancel={() => setForm(null)} />}
          {data.needs.length > 0 && !form && <NeedsList needs={data.needs} onWrite={(g) => setForm({ prefill: needsPrefill(g) })} />}
          {data.decisions.length === 0 && data.needs.length === 0 && !form
            ? <p className="muted">No decisions for {ticker} yet.</p>
            : <div className="cv-decisions">{data.decisions.map((d) => <DecisionCard key={d.id} d={d} showTicker={false} onEdit={() => setForm({ editing: d })} onDelete={() => remove(d)} />)}</div>}
        </>
      )}
    </Panel>
  )
}
