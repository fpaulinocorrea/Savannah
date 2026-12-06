import { useCallback, useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { ArrowLeft, CalendarClock, Check, Clock, Hand, Home, Lock, Pencil, Plus, Send, SkipForward, Trash2, X, Zap } from 'lucide-react'
import {
  api, ApiError,
  type ScheduledInfo, type SchedRule, type SchedRuleBody, type SchedSend, type SchedTrigger,
} from '../api'

const NEW_TRIGGER: SchedTrigger = { timing: 'before_checkin', amount: 24, unit: 'hours', at: '12:00', condition: 'always' }
const TAGS = ['guest_first_name', 'home', 'checkin_date', 'checkin_time', 'checkout_date', 'checkout_time', 'host_first_name']
const TAG_LABEL: Record<string, string> = {
  guest_first_name: 'Guest first name', home: 'Home', checkin_date: 'Check-in date', checkin_time: 'Check-in time',
  checkout_date: 'Check-out date', checkout_time: 'Check-out time', host_first_name: 'Your first name',
}

function clock(hhmm: string) {
  const [h, m] = hhmm.split(':').map(Number)
  const ap = h < 12 ? 'AM' : 'PM'
  return `${h % 12 || 12}${m ? `:${String(m).padStart(2, '0')}` : ''} ${ap}`
}

function when(iso: string | null) {
  if (!iso) return ''
  const d = new Date(iso)
  return d.toLocaleString(undefined, { weekday: 'short', month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' })
}

function day(iso: string) {
  if (!iso) return ''
  return new Date(iso.slice(0, 10) + 'T12:00').toLocaleDateString(undefined, { month: 'short', day: 'numeric' })
}

/** "72 hours before check-in" or "2 days before check-in, at 12 PM" */
function timingText(t: SchedTrigger, timings: Record<string, string>) {
  const unit = t.unit === 'days' ? (t.amount === 1 ? 'day' : 'days') : t.amount === 1 ? 'hour' : 'hours'
  const base = `${t.amount} ${unit} ${timings[t.timing] ?? t.timing}`
  return t.unit === 'days' ? `${base}, at ${clock(t.at)}` : base
}

export default function Scheduled() {
  const [info, setInfo] = useState<ScheduledInfo | null>(null)
  const [error, setError] = useState('')
  const [editing, setEditing] = useState<number | 'new' | null>(null)

  const load = useCallback(() => {
    api.scheduled().then((x) => { setInfo(x); setError('') }).catch((e: ApiError) => setError(e.message))
  }, [])
  useEffect(() => {
    load()
    const t = setInterval(load, 60000)
    return () => clearInterval(t)
  }, [load])

  if (!info) return <div className="sched"><p className={error ? 'error' : 'muted'}>{error || 'Loading…'}</p></div>

  return (
    <div className="sched">
      <header className="guests-head">
        <Link to="/guests" className="btn btn-small"><ArrowLeft size={16} aria-hidden="true" /> Guests</Link>
        <h1 className="display">Scheduled messages</h1>
      </header>
      {error && <p className="error" role="alert">{error}</p>}

      {info.waiting.length > 0 && (
        <section className="panel sched-waiting">
          <h2><Hand size={20} aria-hidden="true" /> Waiting for your OK <span className="count-badge">{info.waiting.length}</span></h2>
          <div className="sched-wait-list">
            {info.waiting.map((x) => <WaitingCard key={x.id} x={x} onDone={load} />)}
          </div>
        </section>
      )}

      <section className="sched-rules">
        <div className="sched-rules-head">
          <h2><CalendarClock size={20} aria-hidden="true" /> Your messages</h2>
          <button className="btn btn-small" onClick={() => setEditing('new')} disabled={editing === 'new'}>
            <Plus size={16} aria-hidden="true" /> New message
          </button>
        </div>
        {editing === 'new' && (
          <RuleEditor info={info} onClose={() => setEditing(null)} onSaved={() => { setEditing(null); load() }} />
        )}
        {info.rules.length === 0 && editing !== 'new' && <p className="muted">No scheduled messages yet.</p>}
        {info.rules.map((r) =>
          editing === r.id ? (
            <RuleEditor key={r.id} info={info} rule={r} onClose={() => setEditing(null)} onSaved={() => { setEditing(null); load() }} />
          ) : (
            <RuleCard key={r.id} rule={r} info={info} onEdit={() => setEditing(r.id)} onChanged={load} />
          ),
        )}
      </section>

      <section className="panel">
        <h2><Clock size={20} aria-hidden="true" /> Coming up</h2>
        {info.upcoming.length === 0 ? (
          <p className="muted">Nothing lined up yet.</p>
        ) : (
          <ul className="sched-timeline">
            {info.upcoming.map((u, i) => (
              <li key={`${u.rule_id}-${u.guest_name}-${i}`}>
                <span className="sched-when">{when(u.due_at)}</span>
                <span className="sched-who"><strong>{u.guest_name}</strong> · {u.property_name.split('|')[0]} · arrives {day(u.arrival)}</span>
                <span className="sched-what">{u.rule_name}</span>
                <ModeChip mode={u.mode} />
              </li>
            ))}
          </ul>
        )}
      </section>

      <Times info={info} onSaved={load} />

      {info.recent.length > 0 && (
        <section className="panel">
          <h2><Check size={20} aria-hidden="true" /> Already handled</h2>
          <ul className="sched-timeline">
            {info.recent.map((x) => (
              <li key={x.id} className={x.status === 'skipped' ? 'is-skipped' : ''}>
                <span className="sched-when">{when(x.sent_at || x.due_at)}</span>
                <span className="sched-who"><strong>{x.guest_name}</strong> · {x.property_name.split('|')[0]}</span>
                <span className="sched-what">{x.rule_name}{x.error && x.status === 'skipped' ? ` — ${x.error}` : ''}</span>
                <span className={`chip ${x.status === 'sent' ? 'chip-good' : ''}`}>{x.status === 'sent' ? 'Sent' : 'Skipped'}</span>
              </li>
            ))}
          </ul>
        </section>
      )}
    </div>
  )
}

function ModeChip({ mode }: { mode: 'auto' | 'suggest' }) {
  return mode === 'auto'
    ? <span className="chip chip-auto"><Zap size={14} aria-hidden="true" /> Auto-send</span>
    : <span className="chip chip-suggest"><Hand size={14} aria-hidden="true" /> Suggest</span>
}

function body(r: SchedRule, patch: Partial<SchedRuleBody> = {}): SchedRuleBody {
  const { id: _id, ...rest } = r
  return { ...rest, ...patch }
}

function RuleCard({ rule, info, onEdit, onChanged }: { rule: SchedRule; info: ScheduledInfo; onEdit: () => void; onChanged: () => void }) {
  const [err, setErr] = useState('')
  async function patch(p: Partial<SchedRuleBody>) {
    try { await api.saveSchedRule(rule.id, body(rule, p)); onChanged() } catch (e) { setErr((e as ApiError).message) }
  }
  return (
    <article className={`sched-card ${rule.active ? '' : 'is-off'}`}>
      <div className="sched-card-top">
        <h3>{rule.name}</h3>
        <div className="mode-pick mode-small" role="group" aria-label="How to send">
          <button className={rule.mode === 'suggest' ? 'is-on' : ''} onClick={() => patch({ mode: 'suggest' })}><Hand size={14} aria-hidden="true" /> Suggest</button>
          <button className={rule.mode === 'auto' ? 'is-on' : ''} onClick={() => patch({ mode: 'auto' })}><Zap size={14} aria-hidden="true" /> Auto-send</button>
        </div>
      </div>

      <div className="sched-flow">
        <span className="sched-flow-label">Send when</span>
        {rule.triggers.map((t, i) => (
          <div key={i} className="sched-flow-row">
            {i > 0 && <span className="or-pill">OR</span>}
            <span className="trig">
              <Clock size={16} aria-hidden="true" /> {timingText(t, info.timings)}
              {t.condition !== 'always' && <><span className="trig-if">only if</span> {info.conditions[t.condition]}</>}
            </span>
          </div>
        ))}
      </div>

      <div className="chips">
        {rule.early_checkin && <span className="chip chip-lock"><Lock size={14} aria-hidden="true" /> Never on same-day turnover</span>}
        <span className="chip"><Home size={14} aria-hidden="true" /> {rule.homes.length ? rule.homes.map((h) => h.split('|')[0]).join(', ') : 'All homes'}</span>
      </div>

      <p className="sched-body">{rule.body}</p>
      {err && <p className="error">{err}</p>}
      <div className="sched-card-actions">
        <button className="btn btn-small" onClick={onEdit}><Pencil size={16} aria-hidden="true" /> Edit</button>
        <label className="switch">
          <input type="checkbox" checked={rule.active} onChange={(e) => patch({ active: e.target.checked })} />
          <span>{rule.active ? 'On' : 'Off'}</span>
        </label>
      </div>
    </article>
  )
}

function RuleEditor({ info, rule, onClose, onSaved }: { info: ScheduledInfo; rule?: SchedRule; onClose: () => void; onSaved: () => void }) {
  const [b, setB] = useState<SchedRuleBody>(rule ? body(rule) : {
    name: '', body: 'Hi {guest_first_name}! ', triggers: [{ ...NEW_TRIGGER }], early_checkin: false, homes: [], mode: 'suggest', active: true,
  })
  const [preview, setPreview] = useState('')
  const [err, setErr] = useState('')
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    const t = setTimeout(() => api.schedPreview(b.body).then((x) => setPreview(x.text)).catch(() => {}), 400)
    return () => clearTimeout(t)
  }, [b.body])

  const setT = (i: number, p: Partial<SchedTrigger>) => setB({ ...b, triggers: b.triggers.map((t, j) => (j === i ? { ...t, ...p } : t)) })
  const toggleHome = (h: string) => setB({ ...b, homes: b.homes.includes(h) ? b.homes.filter((x) => x !== h) : [...b.homes, h] })

  async function save() {
    setBusy(true); setErr('')
    try {
      if (rule) await api.saveSchedRule(rule.id, b)
      else await api.addSchedRule(b)
      onSaved()
    } catch (e) { setErr((e as ApiError).message) }
    setBusy(false)
  }
  async function remove() {
    if (!rule) return
    await api.deleteSchedRule(rule.id).catch(() => {})
    onSaved()
  }

  return (
    <article className="sched-card sched-edit">
      <label className="field">
        <span>Name</span>
        <input value={b.name} onChange={(e) => setB({ ...b, name: e.target.value })} placeholder="Early check-in offer" />
      </label>

      <div className="field">
        <span>Send when</span>
        <small>The message goes out once per stay, at whichever of these comes first.</small>
        {b.triggers.map((t, i) => (
          <div key={i} className="trig-edit">
            {i > 0 && <span className="or-pill">OR</span>}
            <div className="trig-edit-row">
              <input type="number" min={0} max={t.unit === 'days' ? 30 : 720} value={t.amount} aria-label="How many"
                onChange={(e) => setT(i, { amount: Math.max(0, Number(e.target.value) || 0) })} />
              <select value={t.unit} aria-label="Hours or days" onChange={(e) => setT(i, { unit: e.target.value as 'hours' | 'days' })}>
                <option value="hours">hours</option>
                <option value="days">days</option>
              </select>
              <select value={t.timing} aria-label="Before or after" onChange={(e) => setT(i, { timing: e.target.value })}>
                {Object.entries(info.timings).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
              </select>
              {t.unit === 'days' && (
                <label className="trig-at">at <input type="time" value={t.at} onChange={(e) => setT(i, { at: e.target.value })} /></label>
              )}
              {b.triggers.length > 1 && (
                <button className="icon-btn" aria-label="Remove" onClick={() => setB({ ...b, triggers: b.triggers.filter((_, j) => j !== i) })}><X size={16} /></button>
              )}
            </div>
            <div className="trig-edit-row">
              <span className="trig-if">only if</span>
              <select value={t.condition} aria-label="Only if" onChange={(e) => setT(i, { condition: e.target.value })}>
                {Object.entries(info.conditions).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
              </select>
            </div>
          </div>
        ))}
        <button className="btn btn-small" onClick={() => setB({ ...b, triggers: [...b.triggers, { ...NEW_TRIGGER }] })}>
          <Plus size={16} aria-hidden="true" /> Add an “or”
        </button>
      </div>

      <label className="check-row">
        <input type="checkbox" checked={b.early_checkin} onChange={(e) => setB({ ...b, early_checkin: e.target.checked })} />
        <span><Lock size={14} aria-hidden="true" /> This is an early check-in offer: <strong>never</strong> send it when another guest checks out that day</span>
      </label>

      {info.homes.length > 0 && (
        <div className="field">
          <span>Homes</span>
          <div className="home-pick">
            <button className={b.homes.length === 0 ? 'is-on' : ''} onClick={() => setB({ ...b, homes: [] })}>All homes</button>
            {info.homes.map((h) => (
              <button key={h} className={b.homes.includes(h) ? 'is-on' : ''} onClick={() => toggleHome(h)}>{h.split('|')[0]}</button>
            ))}
          </div>
        </div>
      )}

      <div className="field">
        <span>How to send</span>
        <div className="mode-pick" role="group" aria-label="How to send">
          <button className={b.mode === 'suggest' ? 'is-on' : ''} onClick={() => setB({ ...b, mode: 'suggest' })}><Hand size={16} aria-hidden="true" /> Suggest — I OK each one</button>
          <button className={b.mode === 'auto' ? 'is-on' : ''} onClick={() => setB({ ...b, mode: 'auto' })}><Zap size={16} aria-hidden="true" /> Auto-send</button>
        </div>
      </div>

      <label className="field">
        <span>Message</span>
        <textarea rows={7} value={b.body} onChange={(e) => setB({ ...b, body: e.target.value })} />
      </label>
      <div className="tag-pick">
        {TAGS.map((t) => (
          <button key={t} className="chip" onClick={() => setB({ ...b, body: `${b.body}{${t}}` })}>+ {TAG_LABEL[t]}</button>
        ))}
      </div>
      {preview && (
        <div className="sched-preview">
          <span className="muted small">Preview, for a sample guest</span>
          <p>{preview}</p>
        </div>
      )}

      {err && <p className="error" role="alert">{err}</p>}
      <div className="sched-card-actions">
        <button className="btn btn-primary btn-auto" onClick={save} disabled={busy}><Check size={16} aria-hidden="true" /> {busy ? 'Saving…' : 'Save'}</button>
        <button className="btn btn-small" onClick={onClose}>Cancel</button>
        {rule && <button className="btn btn-small btn-danger" onClick={remove}><Trash2 size={16} aria-hidden="true" /> Delete</button>}
      </div>
    </article>
  )
}

function WaitingCard({ x, onDone }: { x: SchedSend; onDone: () => void }) {
  const [text, setText] = useState(x.text)
  const [editing, setEditing] = useState(false)
  const [err, setErr] = useState(x.status === 'error' ? x.error : '')
  const [busy, setBusy] = useState(false)
  async function send() {
    setBusy(true); setErr('')
    try { await api.schedSend(x.id, text); onDone() } catch (e) { setErr((e as ApiError).message); setBusy(false) }
  }
  return (
    <article className="sched-wait">
      <div className="sched-wait-top">
        <strong>{x.guest_name}</strong>
        <span className="muted small">{x.property_name.split('|')[0]} · {day(x.arrival)} → {day(x.departure)}</span>
        <span className="chip">{x.rule_name}</span>
      </div>
      {editing
        ? <textarea rows={6} value={text} onChange={(e) => setText(e.target.value)} />
        : <p className="sched-body">{text}</p>}
      {err && <p className="error">{err}</p>}
      <div className="sched-card-actions">
        <button className="btn btn-primary btn-auto" onClick={send} disabled={busy}><Send size={16} aria-hidden="true" /> {busy ? 'Sending…' : 'Send'}</button>
        <button className="btn btn-small" onClick={() => setEditing(!editing)}><Pencil size={16} aria-hidden="true" /> {editing ? 'Done editing' : 'Edit'}</button>
        <button className="btn btn-small" onClick={() => api.schedSkip(x.id).then(onDone)}><SkipForward size={16} aria-hidden="true" /> Skip</button>
      </div>
    </article>
  )
}

function Times({ info, onSaved }: { info: ScheduledInfo; onSaved: () => void }) {
  const [cin, setCin] = useState(info.checkin_time)
  const [cout, setCout] = useState(info.checkout_time)
  const [ok, setOk] = useState(false)
  const changed = cin !== info.checkin_time || cout !== info.checkout_time
  return (
    <section className="panel">
      <h2><Clock size={20} aria-hidden="true" /> Your check-in and check-out times</h2>
      <p className="muted small">Hours are counted from these times.</p>
      <div className="times-row">
        <label className="field"><span>Check-in</span><input type="time" value={cin} onChange={(e) => { setCin(e.target.value); setOk(false) }} /></label>
        <label className="field"><span>Check-out</span><input type="time" value={cout} onChange={(e) => { setCout(e.target.value); setOk(false) }} /></label>
        {changed && <button className="btn btn-small" onClick={() => api.schedTimes(cin, cout).then(() => { setOk(true); onSaved() })}>Save</button>}
        {ok && <span className="success"><Check size={16} aria-hidden="true" /> Saved</span>}
      </div>
    </section>
  )
}
