import { useCallback, useEffect, useMemo, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { Plus, Sparkles } from 'lucide-react'
import { api, ApiError, type HomeField, type HospSchedule, type Property, type ScheduledInfo, type SchedRule, type SchedSend } from '../api'
import { day, dayTime, shortHome, whenText } from '../msgText'

const GROUPS = [
  { key: 'inquiry', label: 'Inquiry' },
  { key: 'booking', label: 'After confirmation' },
  { key: 'before_checkin', label: 'Before check-in' },
  { key: 'after_checkin', label: 'After check-in' },
  { key: 'stay', label: 'During the stay' },
  { key: 'before_checkout', label: 'Before check-out' },
  { key: 'after_checkout', label: 'After check-out' },
  { key: 'other', label: 'Other' },
]

export const appliesTo = (r: SchedRule, home: string) => r.homes.length === 0 || r.homes.includes(home)

/** Settings → Properties → one home. Only the Messages tab is filled in for now. */
export default function PropertyHome() {
  const { homeId = '' } = useParams()
  const [prop, setProp] = useState<Property | null>(null)
  const [info, setInfo] = useState<ScheduledInfo | null>(null)
  const [hosp, setHosp] = useState<HospSchedule | null>(null)
  const [error, setError] = useState('')

  const load = useCallback(() => {
    api.scheduled().then(setInfo).catch((e: ApiError) => setError(e.message))
  }, [])

  useEffect(() => {
    api.properties()
      .then((x) => {
        const p = x.properties.find((h) => h.id === homeId) || null
        setProp(p)
        if (!p) setError('That home isn’t in Hospitable any more.')
        else api.hospSchedule(p.home).then(setHosp).catch(() => setHosp(null))
      })
      .catch((e: ApiError) => setError(e.message))
    load()
    const t = setInterval(load, 60000)
    return () => clearInterval(t)
  }, [homeId, load])

  if (!prop || !info) return <div className="set"><p className={error ? 'error' : 'muted'}>{error || 'Loading…'}</p></div>

  return (
    <div className="set">
      <div className="set-head">
        <nav className="set-crumbs" aria-label="Breadcrumb">
          <Link to="/settings">Settings</Link> <span aria-hidden="true">›</span> <Link to="/settings/properties">Properties</Link>
          <span aria-hidden="true">›</span> <span>{prop.short_name}</span>
        </nav>
        <h1 className="display">{prop.short_name}</h1>
        <div className="tabs msg-tabs" role="tablist">
          <button role="tab" aria-selected="true" className="is-on">Messages</button>
          <button role="tab" disabled title="Coming later">Details</button>
          <button role="tab" disabled title="Coming later">Cleaning</button>
          <button role="tab" disabled title="Coming later">Books</button>
        </div>
      </div>
      {error && <p className="error" role="alert">{error}</p>}
      <Messages home={prop.home} homeId={homeId} info={info} hosp={hosp} reload={load} />
      <HomeFields home={prop.home} />
    </div>
  )
}

function Messages({ home, homeId, info, hosp, reload }: { home: string; homeId: string; info: ScheduledInfo; hosp: HospSchedule | null; reload: () => void }) {
  const navigate = useNavigate()
  const rules = info.rules.filter((r) => appliesTo(r, home))
  const waiting = info.waiting.filter((w) => w.property_name === home)
  const on = rules.filter((r) => r.active).length
  const edit = (id: number | 'new') => navigate(`/settings/properties/${encodeURIComponent(homeId)}/messages/${id}`)

  return (
    <>
      {waiting.length > 0 && (
        <section className="msg-section">
          <h2>Waiting for your OK <span className="msg-count">{waiting.length}</span></h2>
          {waiting.map((w) => <WaitingCard key={w.id} s={w} onDone={reload} />)}
        </section>
      )}

      <section className="msg-section">
        <div className="btn-row">
          <h2>Automatic messages</h2>
          <span className="muted small">{rules.length} for this home, {on} on</span>
          <button className="btn btn-small msg-new" onClick={() => edit('new')}><Plus size={16} aria-hidden="true" /> New message</button>
        </div>
        {GROUPS.map((g) => {
          const list = rules.filter((r) => (r.group || 'other') === g.key)
          if (!list.length) return null
          return (
            <div key={g.key} className="msg-group">
              <h3>{g.label}</h3>
              <table className="msg-table">
                <thead>
                  <tr><th className="msg-col-on">On</th><th>Name</th><th className="msg-col-when">When</th><th className="msg-col-mode">Mode</th><th className="msg-col-kind">Kind</th></tr>
                </thead>
                <tbody>
                  {list.map((r) => <RuleRow key={r.id} r={r} home={home} hosp={hosp} onOpen={() => edit(r.id)} onChanged={reload} />)}
                </tbody>
              </table>
            </div>
          )
        })}
      </section>

      <NextWeek home={home} info={info} hosp={hosp} />
    </>
  )
}

function RuleRow({ r, home, hosp, onOpen, onChanged }: { r: SchedRule; home: string; hosp: HospSchedule | null; onOpen: () => void; onChanged: () => void }) {
  const [active, setActive] = useState(r.active)
  const [err, setErr] = useState('')
  useEffect(() => setActive(r.active), [r.active])

  async function flip(e: React.MouseEvent) {
    e.stopPropagation()
    setErr('')
    const next = !active
    setActive(next)
    try {
      await api.schedActive(r.id, next)
      onChanged()
    } catch (x) {
      setActive(!next)
      setErr((x as ApiError).message)
    }
  }

  const cantSend = r.triggers.every((t) => t.timing === 'hospitable_only')
  const imported = !!r.hospitable?.match?.length
  const stillHosp = imported && !r.switch?.hosp_off && !r.needs_text && !cantSend
  const hospCount = hosp?.counts?.[String(r.id)] ?? 0
  const shared = r.homes.length === 0 ? 'All homes' : r.homes.length > 1 ? r.homes.map(shortHome).join(', ') : r.homes[0] === home ? 'Only this home' : shortHome(r.homes[0])

  return (
    <tr className={active ? '' : 'is-off'} onClick={onOpen}>
      <td>
        <button className="msg-switch" role="switch" aria-checked={active} aria-label={`${r.name}: ${active ? 'on' : 'off'}`}
          onClick={flip} disabled={cantSend || !!r.needs_text} title={cantSend ? 'Savannah can’t send on this event' : r.needs_text ? 'Add the text first' : ''} />
      </td>
      <td>
        <div className="msg-name">{r.name}</div>
        <div className="msg-sub">
          <span>{shared}</span>
          {stillHosp && <span className="msg-pill msg-warn">{hospCount > 0 ? `Hospitable still sends this (${hospCount} lined up)` : 'Hospitable may also send this'}</span>}
          {r.needs_text && <span className="msg-pill msg-bad">Needs text</span>}
          {cantSend && <span className="msg-pill msg-kind">Hospitable only</span>}
        </div>
        {err && <p className="error small" role="alert" onClick={(e) => e.stopPropagation()}>{err}</p>}
      </td>
      <td>{whenText(r.triggers[0])}{r.triggers.length > 1 && <span className="muted small"> +{r.triggers.length - 1} more</span>}</td>
      <td>{cantSend ? <span className="muted">None</span> : <span className={`msg-pill ${r.mode === 'auto' ? 'msg-auto' : 'msg-suggest'}`}>{r.mode === 'auto' ? 'Auto-send' : 'Suggest'}</span>}</td>
      <td>{r.kind === 'ai'
        ? <span className="msg-pill msg-ai"><Sparkles size={14} aria-hidden="true" /> AI-written</span>
        : <span className="msg-pill msg-kind">Template</span>}</td>
    </tr>
  )
}

function NextWeek({ home, info, hosp }: { home: string; info: ScheduledInfo; hosp: HospSchedule | null }) {
  const rows = useMemo(() => {
    const end = Date.now() + 7 * 86400000
    const mine = info.upcoming
      .filter((u) => u.property_name === home && new Date(u.due_at).getTime() <= end)
      .map((u) => ({ at: u.due_at, what: u.rule_name, who: u.guest_name, tag: u.mode === 'auto' ? 'Auto-send' : 'Suggest', cls: u.mode === 'auto' ? 'msg-auto' : 'msg-suggest', muted: false }))
    const theirs = (hosp?.rows ?? []).map((h) => ({ at: h.due_at, what: h.title, who: h.guest_name, tag: 'Hospitable', cls: 'msg-warn', muted: true }))
    return [...mine, ...theirs].sort((a, b) => a.at.localeCompare(b.at))
  }, [info, hosp, home])

  return (
    <section className="msg-section">
      <h2>Next 7 days</h2>
      {rows.length === 0
        ? <p className="muted">Nothing goes out in the next 7 days.</p>
        : (
          <ul className="msg-feed">
            {rows.map((r, i) => (
              <li key={i}>
                <span className="msg-when">{dayTime(r.at)}</span>
                <span className={r.muted ? 'muted' : ''}>{r.what} <span aria-hidden="true">→</span> {r.who.split(' ')[0] || 'Guest'}</span>
                <span className={`msg-pill ${r.cls}`}>{r.tag}</span>
              </li>
            ))}
          </ul>
        )}
      <p className="msg-hint">“Hospitable” rows come from Hospitable’s own schedule for each stay, so you can see both in one list.{hosp && !hosp.ok && ` Couldn’t read it just now: ${hosp.error}`}</p>
    </section>
  )
}

function WaitingCard({ s, onDone }: { s: SchedSend; onDone: () => void }) {
  const [text, setText] = useState(s.text)
  const [editing, setEditing] = useState(false)
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState(s.error)
  const [canForce, setCanForce] = useState(s.error.startsWith('Hospitable'))

  async function act(fn: () => Promise<unknown>) {
    setBusy(true)
    setErr('')
    try {
      await fn()
      onDone()
    } catch (e) {
      const m = (e as ApiError).message
      setErr(m)
      setCanForce(m.startsWith('Hospitable'))
    }
    setBusy(false)
  }

  return (
    <div className="msg-wait">
      <div className="btn-row">
        <strong>{s.rule_name}</strong>
        <span className="muted small">to {s.guest_name || 'guest'}, stay {day(s.arrival)} – {day(s.departure)}{s.due_at ? `, due ${dayTime(s.due_at)}` : ''}</span>
      </div>
      {editing
        ? <textarea className="msg-text" value={text} onChange={(e) => setText(e.target.value)} aria-label="Message text" />
        : <blockquote>{text}</blockquote>}
      {err && <p className="error small" role="alert">{err}</p>}
      {s.notes && <p className="msg-hint">AI checks: {s.notes}</p>}
      <div className="btn-row">
        <button className="btn btn-small btn-send" disabled={busy} onClick={() => act(() => api.schedSend(s.id, text))}>Send</button>
        {canForce && <button className="btn btn-small" disabled={busy} onClick={() => act(() => api.schedSend(s.id, text, true))}>Send anyway</button>}
        <button className="btn btn-small" onClick={() => setEditing(!editing)}>{editing ? 'Done' : 'Edit'}</button>
        <button className="link-btn" disabled={busy} onClick={() => act(() => api.schedSkip(s.id))}>Skip</button>
      </div>
    </div>
  )
}

/** Per-home merge fields (Wi-Fi, parking, trash day…) so one message can work for both homes. */
function HomeFields({ home }: { home: string }) {
  const [fields, setFields] = useState<HomeField[] | null>(null)
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null)
  useEffect(() => { api.homeFields(home).then((x) => setFields(x.fields)).catch(() => setFields([])) }, [home])
  if (!fields) return null

  const set = (i: number, patch: Partial<HomeField>) => { setFields(fields.map((f, j) => (j === i ? { ...f, ...patch } : f))); setMsg(null) }
  async function save() {
    try {
      const x = await api.saveHomeFields(home, fields!.map((f) => ({ label: f.label, value: f.value, key: f.key })))
      setFields(x.fields)
      setMsg({ ok: true, text: 'Saved.' })
    } catch (e) {
      setMsg({ ok: false, text: (e as ApiError).message })
    }
  }

  return (
    <section className="msg-section">
      <h2>Home fields</h2>
      <p className="msg-hint">Facts about this home that messages can use, like Wi-Fi or parking. Each one gets a tag you can insert in any message.</p>
      <div className="msg-homefields">
        {fields.map((f, i) => (
          <div key={i} className="msg-hf-row">
            <input className="msg-input" value={f.label} placeholder="Name, e.g. Wi-Fi password" aria-label="Field name" onChange={(e) => set(i, { label: e.target.value, key: '' })} />
            <input className="msg-input" value={f.value} placeholder="Value" aria-label="Field value" onChange={(e) => set(i, { value: e.target.value })} />
            <code className="msg-hf-tag">{f.key ? `%${f.key}%` : 'new'}</code>
            <button className="link-btn btn-danger" onClick={() => setFields(fields.filter((_, j) => j !== i))}>Remove</button>
          </div>
        ))}
      </div>
      <div className="btn-row">
        <button className="btn btn-small" onClick={() => setFields([...fields, { key: '', label: '', value: '' }])}><Plus size={16} aria-hidden="true" /> Add field</button>
        <button className="btn btn-small btn-send" onClick={save}>Save fields</button>
        {msg && <span className={msg.ok ? 'success' : 'error'} role="status">{msg.text}</span>}
      </div>
    </section>
  )
}
