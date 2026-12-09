import { useEffect, useRef, useState, type FormEvent, type ReactNode } from 'react'
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom'
import { Check, Plus, Send, Trash2, X } from 'lucide-react'
import { ApiError } from '../api'
import { cv, type ChatMessage, type Consultation, type DecisionDraft, type Intention, type Visual } from './cvApi'
import { useCv } from './ConvictionApp'
import { DecisionForm, dayLabel } from './Decisions'
import { Failed, Head, Loading, Panel, useLoad } from './Parts'

const localDay = (iso: string) => new Date(iso).toLocaleDateString(undefined, { month: 'short', day: 'numeric', year: 'numeric' })

const INTENTIONS: { id: Intention; label: string }[] = [
  { id: 'buy', label: 'Buy' }, { id: 'add', label: 'Add' }, { id: 'trim', label: 'Trim' }, { id: 'sell', label: 'Sell' },
  { id: 'hold', label: 'Hold?' }, { id: 'general', label: 'Just talk' },
]

/** Buffet writes plain text with **bold** and "- " bullets. */
function Prose({ text }: { text: string }) {
  const inline = (s: string) => s.split(/(\*\*[^*]+\*\*)/g).map((part, i) => (part.startsWith('**') && part.endsWith('**') ? <b key={i}>{part.slice(2, -2)}</b> : part))
  const blocks: ReactNode[] = []
  text.split(/\n\s*\n/).forEach((block, bi) => {
    const lines = block.split('\n')
    const bullets = lines.filter((l) => /^\s*[-•]\s+/.test(l))
    if (bullets.length && bullets.length === lines.filter((l) => l.trim()).length) {
      blocks.push(<ul key={bi}>{bullets.map((l, i) => <li key={i}>{inline(l.replace(/^\s*[-•]\s+/, ''))}</li>)}</ul>)
    } else {
      const lead = lines.filter((l) => !/^\s*[-•]\s+/.test(l)).join(' ')
      blocks.push(<p key={bi}>{inline(lead)}</p>)
      if (bullets.length) blocks.push(<ul key={bi + 'u'}>{bullets.map((l, i) => <li key={i}>{inline(l.replace(/^\s*[-•]\s+/, ''))}</li>)}</ul>)
    }
  })
  return <div className="cv-prose">{blocks}</div>
}

function PrinciplesCheck({ v }: { v: Extract<Visual, { kind: 'principles_check' }> }) {
  return (
    <figure className="cv-visual">
      <figcaption>{v.title || 'Your principles, for this move'}</figcaption>
      <ul className="cv-vis-checks">
        {v.rows.map((r) => (
          <li key={r.rule} className={r.ok ? 'is-ok' : 'is-broken'}>
            <span className="cv-vis-mark" aria-label={r.ok ? 'passes' : 'breaks'}>{r.ok ? <Check size={14} /> : <X size={14} />}</span>
            <span><b>Rule {r.rule}</b>{r.text ? ` · ${r.text}` : ''}<small>{r.note}</small></span>
          </li>
        ))}
      </ul>
    </figure>
  )
}

function PositionWeight({ v }: { v: Extract<Visual, { kind: 'position_weight' }> }) {
  const max = Math.max(v.now_pct ?? 0, v.after_pct ?? 0, v.limit_pct ?? 0, 1) * 1.15
  const bar = (label: string, pct: number | undefined, cls: string) => pct === undefined ? null : (
    <div className="cv-vis-wrow"><span>{label}</span><span className="cv-vis-track"><i className={cls} style={{ width: `${(pct / max) * 100}%` }} /></span><b>{pct.toFixed(1)}%</b></div>
  )
  const over = v.limit_pct !== undefined && (v.after_pct ?? v.now_pct ?? 0) > v.limit_pct
  return (
    <figure className="cv-visual">
      <figcaption>{v.title || `${v.ticker ?? 'Position'} as a share of the portfolio`}</figcaption>
      <div className="cv-vis-weight">
        {bar('Now', v.now_pct, 'is-now')}
        {bar('After', v.after_pct, over ? 'is-over' : 'is-after')}
        {v.limit_pct !== undefined && <div className="cv-vis-limit">Your limit: {v.limit_pct}%{over ? ' · this goes over it' : ''}</div>}
      </div>
    </figure>
  )
}

function PriceVsCost({ v }: { v: Extract<Visual, { kind: 'price_vs_cost' }> }) {
  const pts = v.points ?? []
  if (v.error || pts.length < 2) return <figure className="cv-visual"><figcaption>{v.ticker}: no price history</figcaption></figure>
  const W = 520, H = 150, P = 8
  const vals = pts.map((p) => p.p).concat(v.avg_cost ? [v.avg_cost] : [])
  const lo = Math.min(...vals) * 0.97, hi = Math.max(...vals) * 1.03
  const x = (i: number) => P + (i / (pts.length - 1)) * (W - 2 * P)
  const y = (p: number) => H - P - ((p - lo) / (hi - lo)) * (H - 2 * P)
  const last = pts[pts.length - 1].p
  const above = v.avg_cost ? last >= v.avg_cost : true
  return (
    <figure className="cv-visual">
      <figcaption>{v.title || `${v.ticker}: price over the last year against your average cost`}</figcaption>
      <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={`${v.ticker} price ${last.toFixed(2)}${v.avg_cost ? `, your average cost ${v.avg_cost.toFixed(2)}` : ''}`}>
        <polyline className="cv-vis-line" points={pts.map((p, i) => `${x(i)},${y(p.p)}`).join(' ')} />
        {v.avg_cost && <line className="cv-vis-cost" x1={P} x2={W - P} y1={y(v.avg_cost)} y2={y(v.avg_cost)} />}
        <circle className={above ? 'cv-vis-dot-up' : 'cv-vis-dot-down'} cx={x(pts.length - 1)} cy={y(last)} r="4" />
      </svg>
      <div className="cv-vis-legend small">
        <span><i className="cv-vis-key-line" />Price ${last.toFixed(2)} ({dayLabel(pts[pts.length - 1].d)})</span>
        {v.avg_cost && <span><i className="cv-vis-key-cost" />Your average cost ${v.avg_cost.toFixed(2)}</span>}
      </div>
    </figure>
  )
}

function Bars({ v }: { v: Extract<Visual, { kind: 'bars' }> }) {
  const max = Math.max(...v.items.map((i) => Math.abs(i.value)), 1e-9)
  const fmt = (n: number) => (v.unit === '$' ? `$${n.toLocaleString()}` : `${n.toLocaleString(undefined, { maximumFractionDigits: 2 })}${v.unit ?? ''}`)
  return (
    <figure className="cv-visual">
      {v.title && <figcaption>{v.title}</figcaption>}
      <div className="cv-vis-weight">
        {v.items.map((i) => (
          <div key={i.label} className="cv-vis-wrow"><span>{i.label}</span>
            <span className="cv-vis-track"><i className={i.value < 0 ? 'is-over' : 'is-now'} style={{ width: `${(Math.abs(i.value) / max) * 100}%` }} /></span><b>{fmt(i.value)}</b></div>
        ))}
      </div>
    </figure>
  )
}

function VisualBlock({ v }: { v: Visual }) {
  if (v.kind === 'principles_check') return <PrinciplesCheck v={v} />
  if (v.kind === 'position_weight') return <PositionWeight v={v} />
  if (v.kind === 'price_vs_cost') return <PriceVsCost v={v} />
  if (v.kind === 'bars') return <Bars v={v} />
  return null
}

function Message({ m }: { m: ChatMessage }) {
  return (
    <li className={`cv-msg cv-msg-${m.role}`}>
      {m.role === 'assistant' && <span className="cv-msg-who">Buffet</span>}
      <Prose text={m.text} />
      {m.visuals.map((v, i) => <VisualBlock key={i} v={v} />)}
      {m.steps.length > 0 && <p className="cv-msg-steps muted small">Looked at: {m.steps.join(' · ')}</p>}
    </li>
  )
}

function NewConsultation({ onStarted }: { onStarted: (c: Consultation) => void }) {
  const [params] = useSearchParams()
  const [ticker, setTicker] = useState(params.get('ticker') || '')
  const [intention, setIntention] = useState<Intention>((params.get('intention') as Intention) || 'buy')
  const [text, setText] = useState('')
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')
  async function go(e: FormEvent) {
    e.preventDefault()
    setBusy(true)
    setErr('')
    try { onStarted(await cv.startConsultation({ ticker, intention, text })) } catch (x) { setErr((x as ApiError).message); setBusy(false) }
  }
  return (
    <Panel title="New consultation">
      <form className="cv-form" onSubmit={go}>
        <p className="muted small">Talk to Buffet before you buy or sell. He knows your principles, your portfolio, your past decisions and the news.</p>
        <div className="cv-form">
          <label className="field cv-field cv-ticker-field">
            <span>Ticker (optional)</span>
            <input className="cv-select" value={ticker} onChange={(e) => setTicker(e.target.value.toUpperCase())} placeholder="NVDA" autoCapitalize="characters" />
          </label>
          <fieldset className="cv-fieldset">
            <legend>You’re thinking of</legend>
            <div className="cv-action-pick">
              {INTENTIONS.map((o) => (
                <label key={o.id} className={intention === o.id ? 'is-on' : ''}>
                  <input type="radio" name="intention" checked={intention === o.id} onChange={() => setIntention(o.id)} />{o.label}
                </label>
              ))}
            </div>
          </fieldset>
        </div>
        <label className="field cv-field">
          <span>What and why</span>
          <textarea className="cv-textarea" rows={3} value={text} onChange={(e) => setText(e.target.value)} required
            placeholder="I want to add $3,000 to NVDA this week. It dropped and looks cheap." />
        </label>
        <div className="cv-form-actions">
          <button className="btn cv-btn-primary" disabled={busy || !text.trim()}>{busy ? 'Starting…' : 'Ask Buffet'}</button>
          {err && <span className="error small" role="alert">{err}</span>}
        </div>
      </form>
    </Panel>
  )
}

function Chat({ id, onChanged }: { id: number; onChanged: () => void }) {
  const { refresh } = useCv()
  const navigate = useNavigate()
  const [c, setC] = useState<Consultation | null>(null)
  const [error, setError] = useState('')
  const [text, setText] = useState('')
  const [draft, setDraft] = useState<DecisionDraft | null>(null)
  const [drafting, setDrafting] = useState(false)
  const [err, setErr] = useState('')
  const end = useRef<HTMLDivElement>(null)

  useEffect(() => { setC(null); setDraft(null); cv.consultation(id).then(setC).catch((e: ApiError) => setError(e.message)) }, [id])
  // While Buffet answers, look again every 1.5 seconds.
  useEffect(() => {
    if (!c?.busy) return
    const t = setTimeout(() => cv.consultation(id).then((n) => { setC(n); if (!n.busy) onChanged() }).catch(() => {}), 1500)
    return () => clearTimeout(t)
  }, [c, id, onChanged])
  useEffect(() => { end.current?.scrollIntoView({ block: 'end', behavior: 'smooth' }) }, [c?.messages?.length, c?.busy, draft])

  if (error) return <Failed error={error} retry={() => cv.consultation(id).then(setC).catch(() => {})} />
  if (!c) return <Loading rows={4} />
  async function send(e: FormEvent) {
    e.preventDefault()
    setErr('')
    try { setC(await cv.say(id, text)); setText('') } catch (x) { setErr((x as ApiError).message) }
  }
  async function startClose() {
    setDrafting(true)
    setErr('')
    try { setDraft(await cv.draftDecision(id)) } catch (x) { setErr((x as ApiError).message) }
    setDrafting(false)
  }
  async function closeWith(decisionId: number | null) {
    try { setC(await cv.closeConsultation(id, decisionId)); setDraft(null); onChanged(); refresh() } catch (x) { setErr((x as ApiError).message) }
  }
  async function remove() {
    if (!window.confirm('Delete this consultation and its messages? This can’t be undone.')) return
    await cv.deleteConsultation(id).catch(() => {})
    onChanged()
    navigate('/conviction/horoscope')
  }
  const open = c.status === 'open'

  return (
    <section className="cv-panel cv-chat">
      <header className="cv-panel-head">
        <h2>{c.title}{c.ticker && c.security_id && <> · <Link className="cv-row-link" to={`/conviction/holdings/${encodeURIComponent(c.security_id)}`}>{c.ticker}</Link></>}</h2>
        <span className="cv-row-actions">
          <span className="muted small">{localDay(c.created_at)} · ${c.spent_usd.toFixed(2)}</span>
          {open && !draft && <button className="btn btn-small cv-btn-primary" disabled={c.busy || drafting} onClick={startClose}>{drafting ? 'Buffet is writing it up…' : 'Close & save'}</button>}
          <button className="cv-icon-btn" aria-label="Delete this consultation" onClick={remove}><Trash2 size={16} aria-hidden="true" /></button>
        </span>
      </header>
      <ul className="cv-msgs">
        {(c.messages ?? []).map((m) => <Message key={m.id} m={m} />)}
        {c.busy && <li className="cv-msg cv-msg-assistant cv-msg-busy" role="status"><span className="cv-msg-who">Buffet</span><span className="muted">{c.step || 'Thinking'}…</span></li>}
      </ul>
      {c.error && !c.busy && <p className="error small" role="alert">Buffet couldn’t answer: {c.error}</p>}
      {draft && (
        <div className="cv-chat-draft">
          <h3>Save as a decision</h3>
          <p className="muted small">Buffet’s draft, from your conversation. Change anything, then save. {draft.broken_rules.length > 0 && 'It breaks your principles, so it needs your one-line reason.'}</p>
          <DecisionForm lockTicker={!!c.ticker}
            prefill={{ security_id: c.security_id, ticker: c.ticker, label: c.ticker || 'General', action: draft.action, rationale: draft.rationale,
              verdict: draft.verdict, checks: draft.checks, broken_rules: draft.broken_rules, override_reason: draft.override_reason,
              standing: draft.standing, consultation_id: c.id, source: 'consultation' }}
            onDone={(did) => closeWith(did ?? null)} onCancel={() => setDraft(null)} />
          <button className="btn btn-small" onClick={() => closeWith(null)}>Close without a decision</button>
        </div>
      )}
      {!open && (
        <p className="cv-note">Closed{c.decision_id ? <> and saved as a <Link to="/conviction/decisions">decision</Link></> : ' without a decision'}. Start a new consultation to talk again.</p>
      )}
      {open && !draft && (
        <form className="cv-composer" onSubmit={send}>
          <label className="sr-only" htmlFor="cv-say">Message to Buffet</label>
          <textarea id="cv-say" rows={2} value={text} onChange={(e) => setText(e.target.value)} placeholder="Reply to Buffet"
            onKeyDown={(e) => { if (e.key === 'Enter' && !e.shiftKey && text.trim() && !c.busy) { e.preventDefault(); e.currentTarget.form?.requestSubmit() } }} />
          <button className="btn cv-btn-primary" disabled={c.busy || !text.trim()} aria-label="Send"><Send size={16} aria-hidden="true" /></button>
          {err && <span className="error small" role="alert">{err}</span>}
        </form>
      )}
      {err && (!open || draft) && <p className="error small" role="alert">{err}</p>}
      <div ref={end} />
    </section>
  )
}

export default function Horoscope() {
  const { id } = useParams()
  const navigate = useNavigate()
  const list = useLoad(() => cv.consultations(), [])
  const current = id ? Number(id) : null
  if (list.error) return <Failed error={list.error} retry={list.reload} />
  const items = list.data?.consultations ?? []
  return (
    <div className="cv-page">
      <Head title="Horoscope">
        {current && <Link className="btn btn-small" to="/conviction/horoscope"><Plus size={16} aria-hidden="true" /> New consultation</Link>}
      </Head>
      <div className="cv-horoscope">
        <aside className="cv-panel cv-consults">
          <h2 className="sr-only">Consultations</h2>
          {!list.data ? <Loading rows={3} /> : items.length === 0 ? <p className="muted small">No consultations yet.</p> : (
            <ul>
              {items.map((c) => (
                <li key={c.id}>
                  <Link to={`/conviction/horoscope/${c.id}`} className={c.id === current ? 'is-on' : ''}>
                    <b>{c.title}</b>
                    <small className="muted">{localDay(c.updated_at)} · {c.status === 'open' ? (c.busy ? 'answering…' : 'open') : c.decision_id ? 'decided' : 'closed'}</small>
                  </Link>
                </li>
              ))}
            </ul>
          )}
        </aside>
        {current ? <Chat key={current} id={current} onChanged={list.reload} /> : <NewConsultation onStarted={(c) => { list.reload(); navigate(`/conviction/horoscope/${c.id}`) }} />}
      </div>
    </div>
  )
}

/** On a holding's page: past consultations about it, and a way to start one. */
export function HoldingConsultations({ ticker }: { ticker: string }) {
  const { data } = useLoad(() => cv.consultations(ticker), [ticker])
  return (
    <Panel title="Talks with Buffet" action={<Link className="btn btn-small" to={`/conviction/horoscope?ticker=${encodeURIComponent(ticker)}&intention=add`}>Ask Buffet about {ticker}</Link>}>
      {!data ? <Loading rows={1} /> : data.consultations.length === 0 ? <p className="muted">None yet. Talk to Buffet before your next {ticker} trade.</p> : (
        <ul className="cv-versions">
          {data.consultations.map((c) => (
            <li key={c.id}><Link className="cv-row-link" to={`/conviction/horoscope/${c.id}`}>{c.title}</Link>
              <span className="muted small">{localDay(c.created_at)} · {c.decision_id ? 'decided' : c.status}</span></li>
          ))}
        </ul>
      )}
    </Panel>
  )
}

