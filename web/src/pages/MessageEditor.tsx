import { useEffect, useMemo, useRef, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { Plus, Sparkles, Trash2, X } from 'lucide-react'
import {
  api, ApiError,
  type HomeField, type Property, type SchedAi, type ScheduledInfo, type SchedRule, type SchedRuleBody, type SchedTrigger,
} from '../api'
import { clock, day, shortHome, WEEKDAYS, whenText } from '../msgText'

const EVENT_OPTIONS = [
  { value: 'before_checkin', label: 'before check-in' },
  { value: 'after_checkin', label: 'after check-in' },
  { value: 'before_checkout', label: 'before check-out' },
  { value: 'after_checkout', label: 'after check-out' },
  { value: 'after_booking', label: 'after booking' },
  { value: 'changed', label: 'after dates or guests change' },
  { value: 'inquiry', label: 'after a new inquiry' },
  { value: 'request', label: 'after a request to book' },
  { value: 'weekly', label: 'every week on…' },
]
const ALIASES: Record<string, string> = {
  home: 'listing_name', property_name: 'listing_name', checkin_date: 'check_in', checkout_date: 'check_out',
  checkin_time: 'check_in_hour', checkout_time: 'check_out_hour', host_name: 'host_first_name',
}
const NEW_TRIGGER: SchedTrigger = { timing: 'before_checkin', amount: 24, unit: 'hours', at: '12:00', condition: 'always', weekday: 0 }
const NEW_AI: SchedAi = { instructions: '', tone: 'warm', max_words: 80, must: [], never: [], fallback: 'hold' }
const TAG = /[{%]\s*([a-zA-Z_][a-zA-Z0-9_]*)\s*[}%]/g

export default function MessageEditor() {
  const { homeId = '', ruleId = 'new' } = useParams()
  const navigate = useNavigate()
  const [info, setInfo] = useState<ScheduledInfo | null>(null)
  const [prop, setProp] = useState<Property | null>(null)
  const [extra, setExtra] = useState<HomeField[]>([])
  const [form, setForm] = useState<SchedRuleBody | null>(null)
  const [rule, setRule] = useState<SchedRule | null>(null)
  const [error, setError] = useState('')
  const [saved, setSaved] = useState('')
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    Promise.all([api.scheduled(), api.properties()])
      .then(([s, p]) => {
        const home = p.properties.find((h) => h.id === homeId) || null
        setInfo(s)
        setProp(home)
        if (home) api.homeFields(home.home).then((x) => setExtra(x.fields)).catch(() => {})
        if (ruleId === 'new') {
          setForm({ name: '', body: '', triggers: [{ ...NEW_TRIGGER }], early_checkin: false, homes: home ? [home.home] : [], mode: 'suggest', active: false, kind: 'template', images: [] })
        } else {
          const r = s.rules.find((x) => String(x.id) === ruleId)
          if (!r) return setError('That message is gone.')
          setRule(r)
          setForm({
            name: r.name, body: r.body, triggers: r.triggers, early_checkin: r.early_checkin, homes: r.homes, mode: r.mode, active: r.active,
            kind: r.kind || 'template', ai: r.kind === 'ai' ? { ...NEW_AI, ...r.ai } : undefined, images: r.images || [],
            soon: r.soon?.body ? r.soon : null,
          })
        }
      })
      .catch((e: ApiError) => setError(e.message))
  }, [homeId, ruleId])

  if (!form || !info) return <div className="set"><p className={error ? 'error' : 'muted'}>{error || 'Loading…'}</p></div>

  const back = `/settings/properties/${encodeURIComponent(homeId)}`
  const set = (patch: Partial<SchedRuleBody>) => { setForm({ ...form, ...patch }); setSaved(''); setError('') }
  const isAi = form.kind === 'ai'
  const cantSend = form.triggers.length > 0 && form.triggers.every((t) => t.timing === 'hospitable_only')

  async function save(next?: Partial<SchedRuleBody>) {
    const body = { ...form!, ...next }
    setBusy(true)
    setError('')
    try {
      const r = rule ? await api.saveSchedRule(rule.id, body) : await api.addSchedRule(body)
      setRule(r)
      setForm({ ...body, mode: r.mode, active: r.active })
      setSaved('Saved.')
      if (!rule) navigate(`${back}/messages/${r.id}`, { replace: true })
    } catch (e) {
      setError((e as ApiError).message)
    }
    setBusy(false)
  }

  async function toggle() {
    if (!rule) return set({ active: !form!.active })
    setError('')
    try {
      const r = await api.schedActive(rule.id, !form!.active)
      setRule(r)
      setForm({ ...form!, active: r.active })
    } catch (e) {
      setError((e as ApiError).message)
    }
  }

  async function remove() {
    if (!rule || !window.confirm(`Delete “${rule.name}”? Messages already sent stay in the log.`)) return
    await api.deleteSchedRule(rule.id).catch(() => {})
    navigate(back)
  }

  return (
    <div className="set">
      <div className="set-head">
        <nav className="set-crumbs" aria-label="Breadcrumb">
          <Link to="/settings">Settings</Link> <span aria-hidden="true">›</span> <Link to="/settings/properties">Properties</Link>
          <span aria-hidden="true">›</span> <Link to={back}>{prop?.short_name ?? 'Home'}</Link>
          <span aria-hidden="true">›</span> <span>{rule?.name || 'New message'}</span>
        </nav>
        <div className="btn-row">
          <h1 className="display">{rule?.name || 'New message'}</h1>
          <span className="msg-onoff">
            <button className="msg-switch" role="switch" aria-checked={form.active} aria-label="Message on or off" onClick={toggle} disabled={cantSend} />
            <span className="muted small">{form.active ? 'On' : 'Off'}</span>
          </span>
        </div>
      </div>
      {rule?.note && <p className="msg-note">{rule.note}</p>}
      {error && <p className="error" role="alert">{error}</p>}

      <div className="msg-editor">
        <form className="msg-form" onSubmit={(e) => { e.preventDefault(); save() }} noValidate>
          <label className="msg-row">
            <span className="msg-label">Name</span>
            <input className="msg-input" value={form.name} onChange={(e) => set({ name: e.target.value })} placeholder="e.g. Check-in instructions" />
          </label>

          <div className="msg-row">
            <span className="msg-label">Kind</span>
            <div className="msg-seg" role="group" aria-label="Kind">
              <button type="button" aria-pressed={!isAi} onClick={() => set({ kind: 'template' })}>Template</button>
              <button type="button" aria-pressed={isAi} onClick={() => set({ kind: 'ai', ai: form.ai || { ...NEW_AI }, mode: rule ? form.mode : 'suggest' })}>
                <Sparkles size={14} aria-hidden="true" /> AI-written
              </button>
            </div>
          </div>

          <Triggers triggers={form.triggers} onChange={(triggers) => set({ triggers })} conditions={info.conditions} />

          <div className="msg-row">
            <span className="msg-label">Mode</span>
            <div className="msg-seg" role="group" aria-label="Mode">
              <button type="button" aria-pressed={form.mode === 'suggest'} onClick={() => set({ mode: 'suggest' })}>Suggest: I OK each one</button>
              <button type="button" aria-pressed={form.mode === 'auto'} onClick={() => set({ mode: 'auto' })}>Auto-send</button>
            </div>
            {isAi && !rule && <span className="msg-hint">New AI-written messages start in Suggest. You can switch to Auto-send later.</span>}
          </div>

          <label className="msg-check-row">
            <input type="checkbox" checked={form.early_checkin} onChange={(e) => set({ early_checkin: e.target.checked })} />
            <span>Early check-in offer: never send when another guest checks out the same day</span>
          </label>

          {isAi
            ? <AiFields ai={{ ...NEW_AI, ...form.ai }} onChange={(ai) => set({ ai })} fields={info.fields || {}} />
            : <BodyField body={form.body} onChange={(body) => set({ body })} fields={info.fields || {}} extra={extra} />}

          {!isAi && <SoonField soon={form.soon ?? null} onChange={(soon) => set({ soon })} fields={info.fields || {}} extra={extra} />}

          {isAi && (
            <BodyField body={form.body} onChange={(body) => set({ body })} fields={info.fields || {}} extra={extra}
              label="Backup template (optional)" hint="Sent instead if you pick “Send a backup template” and Claude can’t write a message that passes the checks." />
          )}

          <Images images={form.images || []} onChange={(images) => set({ images })} />

          <div className="msg-row">
            <span className="msg-label">Homes</span>
            <div className="msg-homes">
              {info.homes.map((h) => (
                <label key={h} className="msg-check-row">
                  <input type="checkbox" checked={form.homes.length === 0 || form.homes.includes(h)}
                    onChange={(e) => {
                      const all = form.homes.length === 0 ? [...info.homes] : form.homes
                      const next = e.target.checked ? [...new Set([...all, h])] : all.filter((x) => x !== h)
                      set({ homes: next.length === info.homes.length ? [] : next })
                    }} />
                  <span>{shortHome(h)}</span>
                </label>
              ))}
            </div>
            <span className="msg-hint">{form.homes.length === 0 ? 'Used by every home.' : `Used by ${form.homes.map(shortHome).join(' and ')}.`}</span>
          </div>

          <div className="btn-row">
            <button className="btn btn-send" disabled={busy}>{busy ? 'Saving…' : 'Save'}</button>
            <Link to={back} className="link-btn">Back</Link>
            {saved && <span className="success" role="status">{saved}</span>}
            {rule && <button type="button" className="link-btn btn-danger msg-delete" onClick={remove}><Trash2 size={16} aria-hidden="true" /> Delete</button>}
          </div>
        </form>

        <aside className="msg-side">
          {isAi
            ? <AiPreview ai={{ ...NEW_AI, ...form.ai }} info={info} home={prop?.home || ''} />
            : <Preview body={form.body} info={info} home={prop?.home || ''} soon={form.soon?.body ? form.soon : null} onPreviewed={() => rule?.hospitable?.match?.length && !rule.switch?.previewed && api.schedSwitch(rule.id, true, !!rule.switch?.hosp_off).then(setRule).catch(() => {})} />}
          {rule?.hospitable?.match?.length ? <SwitchOver rule={rule} onRule={(r) => { setRule(r); setForm({ ...form, active: r.active }) }} onError={setError} /> : null}
        </aside>
      </div>
    </div>
  )
}

function Triggers({ triggers, onChange, conditions }: { triggers: SchedTrigger[]; onChange: (t: SchedTrigger[]) => void; conditions: Record<string, string> }) {
  const upd = (i: number, patch: Partial<SchedTrigger>) => onChange(triggers.map((t, j) => (j === i ? { ...t, ...patch } : t)))
  return (
    <div className="msg-row">
      <span className="msg-label">Send</span>
      {triggers.map((t, i) => {
        if (t.timing === 'hospitable_only') {
          return <p key={i} className="msg-hint">On a Hospitable event Savannah can’t see (its API doesn’t report it). Keep this one in Hospitable.</p>
        }
        const weekly = t.timing === 'weekly'
        const showAt = weekly || t.unit === 'days'
        return (
          <div key={i} className="msg-trigger">
            <div className="msg-sentence">
              {!weekly && (
                <>
                  <input type="number" min={0} value={t.amount} aria-label="How many" onChange={(e) => upd(i, { amount: Math.max(0, Number(e.target.value) || 0) })} />
                  <select value={t.unit} aria-label="Unit" onChange={(e) => upd(i, { unit: e.target.value as SchedTrigger['unit'] })}>
                    <option value="minutes">minutes</option><option value="hours">hours</option><option value="days">days</option>
                  </select>
                </>
              )}
              <select value={t.timing} aria-label="Event" onChange={(e) => upd(i, { timing: e.target.value })}>
                {EVENT_OPTIONS.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
              </select>
              {weekly && (
                <select value={t.weekday ?? 0} aria-label="Day of the week" onChange={(e) => upd(i, { weekday: Number(e.target.value) })}>
                  {WEEKDAYS.map((d, n) => <option key={d} value={n}>{d}</option>)}
                </select>
              )}
              {showAt && (
                <>
                  <span>at</span>
                  <input type="time" value={t.at} aria-label="Time" onChange={(e) => upd(i, { at: e.target.value || '12:00' })} />
                </>
              )}
              {triggers.length > 1 && <button type="button" className="icon-link" aria-label="Remove this time" onClick={() => onChange(triggers.filter((_, j) => j !== i))}><X size={16} /></button>}
            </div>
            <div className="msg-sentence">
              <span className="muted small">Only if</span>
              <select value={t.condition} aria-label="Only if" onChange={(e) => upd(i, { condition: e.target.value })}>
                {Object.entries(conditions).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
              </select>
            </div>
            <span className="msg-hint">Reads: “{whenText(t)}{weekly ? ', to guests staying that night' : ''}.”{t.unit === 'days' && !weekly ? ` Sends at ${clock(t.at)} on that day.` : ''}</span>
          </div>
        )
      })}
      <button type="button" className="link-btn msg-add" onClick={() => onChange([...triggers, { ...NEW_TRIGGER }])}><Plus size={16} aria-hidden="true" /> Another time (the earliest one that fits is used)</button>
    </div>
  )
}

function BodyField({ body, onChange, fields, extra, label = 'Message', hint }: {
  body: string; onChange: (b: string) => void; fields: Record<string, string>; extra: HomeField[]; label?: string; hint?: string
}) {
  const ref = useRef<HTMLTextAreaElement>(null)
  const known = useMemo(() => new Set([...Object.keys(fields), ...Object.keys(ALIASES), ...extra.map((f) => f.key)]), [fields, extra])
  const unknown = [...new Set([...body.matchAll(TAG)].map((m) => m[1].toLowerCase()).filter((k) => !known.has(k)))]
  const hasCode = [...body.matchAll(TAG)].some((m) => (ALIASES[m[1].toLowerCase()] || m[1].toLowerCase()) === 'smartlock_code')

  function insert(key: string) {
    const el = ref.current
    const tag = `%${key}%`
    if (!el) return onChange(body + tag)
    const a = el.selectionStart ?? body.length
    const b = el.selectionEnd ?? body.length
    onChange(body.slice(0, a) + tag + body.slice(b))
    requestAnimationFrame(() => { el.focus(); el.selectionStart = el.selectionEnd = a + tag.length })
  }

  return (
    <div className="msg-row">
      <label className="msg-label" htmlFor={`body-${label}`}>{label}</label>
      {hint && <span className="msg-hint">{hint}</span>}
      <textarea id={`body-${label}`} ref={ref} className="msg-text" value={body} onChange={(e) => onChange(e.target.value)} />
      <span className="msg-hint">Click to insert:</span>
      <div className="msg-fields">
        {Object.entries(fields).map(([k, v]) => (
          <button key={k} type="button" className={`msg-field ${k === 'smartlock_code' ? 'is-warn' : ''}`} onClick={() => insert(k)}>{v}</button>
        ))}
        {extra.map((f) => <button key={f.key} type="button" className="msg-field" onClick={() => insert(f.key)}>{f.label}</button>)}
      </div>
      {hasCode && <span className="msg-hint">Door code: Savannah asks Hospitable for it when the message goes out. So far Hospitable has returned no door code for any of your stays, so this message will wait for your OK every time (it never goes out blank). If the code is the same for every guest, add it as a home field instead.</span>}
      {unknown.length > 0 && <p className="error small" role="alert">Savannah can’t fill {unknown.map((u) => `%${u}%`).join(', ')}. Add it as a home field, or this message will wait for your OK instead of sending.</p>}
    </div>
  )
}

function SoonField({ soon, onChange, fields, extra }: {
  soon: { hours: number; body: string } | null; onChange: (s: { hours: number; body: string } | null) => void; fields: Record<string, string>; extra: HomeField[]
}) {
  const [open, setOpen] = useState(!!soon?.body)
  const hours = soon?.hours ?? 72
  return (
    <div className="msg-row">
      <label className="msg-check-row">
        <input type="checkbox" checked={open} onChange={(e) => { setOpen(e.target.checked); if (!e.target.checked) onChange(null); else onChange({ hours, body: soon?.body ?? '' }) }} />
        <span>Send a different version when check-in is less than{' '}
          <input className="msg-input msg-hours" type="number" min={1} max={720} value={hours} disabled={!open} aria-label="Hours before check-in"
            onChange={(e) => onChange({ hours: Number(e.target.value) || 72, body: soon?.body ?? '' })} /> hours away</span>
      </label>
      {open && (
        <BodyField body={soon?.body ?? ''} onChange={(body) => onChange({ hours, body })} fields={fields} extra={extra}
          label="Short-notice version" hint={`Goes out instead of the message above when check-in is less than ${hours} hours away at the moment it’s sent.`} />
      )}
    </div>
  )
}

function Images({ images, onChange }: { images: string[]; onChange: (i: string[]) => void }) {
  return (
    <div className="msg-row">
      <span className="msg-label">Photos</span>
      {images.map((u, i) => (
        <div key={i} className="msg-sentence">
          <input className="msg-input msg-grow" value={u} placeholder="https://… (a public link to the photo)" aria-label="Photo link"
            onChange={(e) => onChange(images.map((x, j) => (j === i ? e.target.value : x)))} />
          <button type="button" className="icon-link" aria-label="Remove photo" onClick={() => onChange(images.filter((_, j) => j !== i))}><X size={16} /></button>
        </div>
      ))}
      <button type="button" className="link-btn msg-add" onClick={() => onChange([...images, ''])}><Plus size={16} aria-hidden="true" /> Add a photo link</button>
      <span className="msg-hint">Hospitable attaches the photo to the message. It needs a public web link (Savannah runs on your computer, so it can’t host the photo yet).</span>
    </div>
  )
}

function AiFields({ ai, onChange, fields }: { ai: SchedAi; onChange: (a: SchedAi) => void; fields: Record<string, string> }) {
  const set = (patch: Partial<SchedAi>) => onChange({ ...ai, ...patch })
  return (
    <>
      <label className="msg-row">
        <span className="msg-label">Instructions for Claude</span>
        <textarea className="msg-text msg-text-short" value={ai.instructions} onChange={(e) => set({ instructions: e.target.value })}
          placeholder="e.g. Welcome them warmly, mention 2 restaurants that fit their group, remind them of quiet hours." />
      </label>
      <div className="msg-grid2">
        <label className="msg-row">
          <span className="msg-label">Tone</span>
          <select className="msg-input" value={ai.tone} onChange={(e) => set({ tone: e.target.value })}>
            <option value="warm">Warm, like my replies</option><option value="practical">Short and practical</option>
          </select>
        </label>
        <label className="msg-row">
          <span className="msg-label">Max length (words)</span>
          <input className="msg-input" type="number" min={20} max={400} value={ai.max_words} onChange={(e) => set({ max_words: Number(e.target.value) || 80 })} />
        </label>
      </div>
      <label className="msg-check-row">
        <input type="checkbox" checked={!!ai.weather} onChange={(e) => set({ weather: e.target.checked })} />
        <span>Give Claude the weather forecast for their first days (Open-Meteo, free). Stays more than 2 weeks out get none.</span>
      </label>
      <TagList label="Must include" items={ai.must} onChange={(must) => set({ must })} suggest={Object.values(fields)} />
      <TagList label="Never say" items={ai.never} onChange={(never) => set({ never })} suggest={['Discounts', 'Early check-in', 'Late check-out']} />
      <div className="msg-row">
        <span className="msg-label">If Claude can’t write it</span>
        <div className="msg-seg" role="group" aria-label="If Claude can't write it">
          <button type="button" aria-pressed={ai.fallback !== 'template'} onClick={() => set({ fallback: 'hold' })}>Hold for my OK</button>
          <button type="button" aria-pressed={ai.fallback === 'template'} onClick={() => set({ fallback: 'template' })}>Send a backup template</button>
        </div>
      </div>
      <div className="msg-row">
        <span className="msg-label">Always checked before anything goes out</span>
        <ul className="msg-rules">
          <li>Under the length limit</li>
          <li>Door codes, addresses, times, dates and prices only from Savannah’s facts, never made up</li>
          <li>No discounts, refunds or early/late check-in unless your instructions allow them</li>
          <li>Written in the guest’s language</li>
        </ul>
      </div>
    </>
  )
}

function TagList({ label, items, onChange, suggest }: { label: string; items: string[]; onChange: (x: string[]) => void; suggest: string[] }) {
  const [draft, setDraft] = useState('')
  const add = (v: string) => { const t = v.trim(); if (t && !items.includes(t)) onChange([...items, t]); setDraft('') }
  return (
    <div className="msg-row">
      <span className="msg-label">{label}</span>
      <div className="msg-tags">
        {items.map((x) => (
          <span key={x} className="msg-chip">{x}<button type="button" aria-label={`Remove ${x}`} onClick={() => onChange(items.filter((y) => y !== x))}><X size={14} /></button></span>
        ))}
        <input className="msg-input msg-chip-input" value={draft} list={`sugg-${label}`} placeholder="Add…" aria-label={`Add to ${label}`}
          onChange={(e) => setDraft(e.target.value)} onKeyDown={(e) => { if (e.key === 'Enter') { e.preventDefault(); add(draft) } }} onBlur={() => add(draft)} />
        <datalist id={`sugg-${label}`}>{suggest.map((s) => <option key={s} value={s} />)}</datalist>
      </div>
    </div>
  )
}

function StayPicker({ info, home, value, onChange }: { info: ScheduledInfo; home: string; value: string; onChange: (v: string) => void }) {
  const stays = (info.stays || []).filter((s) => !home || s.property_name === home)
  return (
    <select className="msg-input" aria-label="Stay to preview" value={value} onChange={(e) => onChange(e.target.value)}>
      {stays.length === 0 && <option value="">Sample stay</option>}
      {stays.map((s) => <option key={s.id} value={s.id}>{(s.guest_name || 'Guest').split(' ')[0]}, {day(s.arrival)} – {day(s.departure)}</option>)}
    </select>
  )
}

function firstStay(info: ScheduledInfo, home: string) {
  const today = new Date().toISOString().slice(0, 10)
  const mine = (info.stays || []).filter((s) => s.property_name === home)
  return (mine.find((s) => s.arrival.slice(0, 10) >= today) || mine[0])?.id || ''
}

function Preview({ body, info, home, soon, onPreviewed }: { body: string; info: ScheduledInfo; home: string; soon: { hours: number; body: string } | null; onPreviewed: () => void }) {
  const first = firstStay(info, home)
  const [stay, setStay] = useState(first)
  const [out, setOut] = useState<{ text: string; missing: string[]; later: string[]; sample: boolean } | null>(null)
  const [which, setWhich] = useState<'' | 'soon' | 'usual'>('')
  const [err, setErr] = useState('')
  useEffect(() => {
    const t = setTimeout(() => {
      const usesSoon = !!soon
      const go = async () => {
        const main = await api.schedPreview(body, stay, home, soon?.hours || 0)
        const short = usesSoon ? await api.schedPreview(soon!.body, stay, home) : null
        const pick = short && main.gets_soon ? short : main
        setOut({ ...pick, sample: main.sample }); setWhich(usesSoon ? (main.gets_soon ? 'soon' : 'usual') : '')
        setErr(''); if (main.text.trim() && !main.sample) onPreviewed()
      }
      go().catch((e: ApiError) => setErr(e.message))
    }, 300)
    return () => clearTimeout(t)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [body, stay, home, soon?.body, soon?.hours])
  return (
    <div className="msg-preview">
      <div className="btn-row"><strong>Preview</strong><span className="msg-grow" /><StayPicker info={info} home={home} value={stay} onChange={setStay} /></div>
      {err && <p className="error small">{err}</p>}
      {out && (body.trim()
        ? <div className="msg-bubble">{out.text}</div>
        : <p className="muted small">Write the message to see it here.</p>)}
      {which && <p className="msg-hint">{which === 'soon' ? `Check-in is less than ${soon?.hours} hours away for this stay, so it gets the short-notice version.` : `Check-in is more than ${soon?.hours} hours away for this stay, so it gets the usual message.`}</p>}
      {out?.sample && <p className="msg-hint">No upcoming stay at this home, so this uses a sample guest.</p>}
      {out && out.later.length > 0 && <p className="msg-hint">The door code would come from Hospitable at send time. Hospitable hasn’t returned one for your stays so far, so this would wait for your OK.</p>}
      {out && out.missing.length > 0 && <p className="error small">Empty for this stay: {out.missing.join(', ')}. It would wait for your OK.</p>}
    </div>
  )
}

function AiPreview({ ai, info, home }: { ai: SchedAi; info: ScheduledInfo; home: string }) {
  const first = firstStay(info, home)
  const [stay, setStay] = useState(first)
  const [busy, setBusy] = useState(false)
  const [out, setOut] = useState<{ text: string; ok: boolean; checks: string } | null>(null)
  const [err, setErr] = useState('')
  async function write() {
    setBusy(true)
    setErr('')
    try {
      setOut(await api.aiSample(ai, stay))
    } catch (e) {
      setErr((e as ApiError).message)
    }
    setBusy(false)
  }
  return (
    <div className="msg-preview">
      <div className="btn-row"><strong>Try it</strong><span className="msg-grow" /><StayPicker info={info} home={home} value={stay} onChange={setStay} /></div>
      {out?.text ? <div className="msg-bubble">{out.text}</div> : <p className="muted small">Claude writes a sample for this stay. Nothing is sent.</p>}
      <div className="btn-row">
        <button type="button" className="btn btn-small" onClick={write} disabled={busy || !stay || !ai.instructions.trim()}>
          <Sparkles size={16} aria-hidden="true" /> {busy ? 'Writing…' : 'Write a sample'}
        </button>
      </div>
      {err && <p className="error small">{err}</p>}
      {out && (
        <ul className="msg-checks">
          {out.checks.split('; ').filter(Boolean).map((c) => (
            <li key={c} className={c.startsWith('FAILED') ? 'error' : ''}>{c.replace(/^OK: /, '✓ ').replace(/^FAILED: /, '✗ ')}</li>
          ))}
        </ul>
      )}
    </div>
  )
}

function SwitchOver({ rule, onRule, onError }: { rule: SchedRule; onRule: (r: SchedRule) => void; onError: (m: string) => void }) {
  const sw = rule.switch || {}
  async function tick(previewed: boolean, hosp_off: boolean) {
    try {
      onRule(await api.schedSwitch(rule.id, previewed, hosp_off))
    } catch (e) {
      onError((e as ApiError).message)
    }
  }
  async function turnOn() {
    try {
      onRule(await api.schedActive(rule.id, true))
    } catch (e) {
      onError((e as ApiError).message)
    }
  }
  return (
    <div className="msg-check">
      <strong>Switch from Hospitable</strong>
      <ol>
        <li>
          <input type="checkbox" checked={!!sw.previewed} onChange={(e) => tick(e.target.checked, !!sw.hosp_off)} aria-label="Previewed" />
          <span>Preview it with a real stay (above)</span>
        </li>
        <li>
          <input type="checkbox" checked={!!sw.hosp_off} onChange={(e) => tick(!!sw.previewed, e.target.checked)} aria-label="Turned off in Hospitable" disabled={rule.active} />
          <span>Turn <em>{rule.hospitable?.title || rule.name}</em> <strong>off in Hospitable</strong> (Hospitable → Messages → rules)</span>
        </li>
        <li>
          <input type="checkbox" checked={rule.active} readOnly aria-label="On in Savannah" disabled />
          <span>Turn it <strong>on here</strong> {!rule.active && <button type="button" className="link-btn" onClick={turnOn} disabled={!sw.hosp_off || !!rule.needs_text}>Turn on</button>}</span>
        </li>
      </ol>
      {!sw.hosp_off && <p className="msg-hint">Until step 2 is ticked, Hospitable may also send this, so Savannah keeps it off.</p>}
      <p className="msg-hint">Even after switching, Savannah checks Hospitable’s schedule for each stay and holds the message if Hospitable still has it lined up.</p>
    </div>
  )
}
