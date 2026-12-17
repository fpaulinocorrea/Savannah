import { useCallback, useEffect, useMemo, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { ArrowLeft, Download, Mail, Phone, RefreshCw, Search, Users } from 'lucide-react'
import { api, ApiError, channelOf, platformName, stayDates, timeAgo, type BookGuest, type BookGuestFull, type GuestBookList } from '../api'

// The guest list: everyone who has booked (or asked to) since the first reservation.
// Lives in the Inbox as a third view (/guests?view=list, &g=<id> opens one guest).

type Filter = '' | 'stayed' | 'repeat' | 'email' | 'ok'
const FILTERS: [Filter, string][] = [['', 'All'], ['stayed', 'Stayed'], ['repeat', 'Came back'], ['email', 'Has email'], ['ok', 'OK to contact']]

export function fullName(g: { first_name: string; last_name: string }) {
  return [g.first_name, g.last_name].filter(Boolean).join(' ') || 'Guest'
}

export function phoneText(p: string) {
  const m = p.match(/^\+1(\d{3})(\d{3})(\d{4})$/)
  return m ? `(${m[1]}) ${m[2]}-${m[3]}` : p
}

function monthYear(iso: string) {
  return iso ? new Date(iso + 'T12:00:00').toLocaleDateString(undefined, { month: 'short', year: 'numeric' }) : ''
}

function ChannelTags({ platforms }: { platforms: string[] }) {
  const seen = new Set<string>()
  return (
    <span className="ibx-tags">
      {platforms.map((p) => {
        const name = platformName(p)
        if (seen.has(name)) return null
        seen.add(name)
        return <span key={p} className={`ch-tag ch-${channelOf(p)}`}>{name}</span>
      })}
    </span>
  )
}

export default function GuestBook({ openId }: { openId: number | null }) {
  const navigate = useNavigate()
  const [data, setData] = useState<GuestBookList | null>(null)
  const [error, setError] = useState('')
  const [q, setQ] = useState('')
  const [filter, setFilter] = useState<Filter>('')
  const [refreshing, setRefreshing] = useState(false)

  const load = useCallback(() => {
    api.guestBook().then((d) => { setData(d); setError('') }).catch((e: ApiError) => setError(e.message))
  }, [])
  useEffect(() => { load() }, [load])
  // The first import runs in the background a minute after Savannah starts: watch for it.
  useEffect(() => {
    if (!data?.running && data?.last_at) return
    const t = setInterval(load, 4000)
    return () => clearInterval(t)
  }, [data?.running, data?.last_at, load])

  async function refresh() {
    setRefreshing(true)
    try { await api.guestBookRefresh() } catch (e) { setError((e as ApiError).message) }
    load()
    setRefreshing(false)
  }

  const shown = useMemo(() => {
    const today = new Date().toISOString().slice(0, 10)
    const words = q.trim().toLowerCase().split(/\s+/).filter(Boolean)
    const digits = q.replace(/\D/g, '')
    return (data?.guests ?? []).filter((g) => {
      if (filter === 'stayed' && !(g.stays && g.first_stay <= today)) return false
      if (filter === 'repeat' && g.stays < 2) return false
      if (filter === 'email' && !g.email) return false
      if (filter === 'ok' && g.contact_ok !== 'yes') return false
      if (!words.length) return true
      const hay = `${fullName(g)} ${g.email} ${g.location} ${g.note}`.toLowerCase()
      return words.every((w) => hay.includes(w)) || (digits.length >= 3 && g.phone.includes(digits))
    })
  }, [data, q, filter])

  const c = data?.counts
  const pick = (g: BookGuest) => navigate(`/guests?view=list&g=${g.id}`)

  return (
    <div className="inbox-layout">
      <section className="inbox-list" aria-label="Guest list">
        <div className="ibx-row">
          <label className="search">
            <Search size={16} aria-hidden="true" />
            <input type="search" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Name, phone, email, city" aria-label="Search guests" />
          </label>
        </div>
        <div className="ibx-seg gb-filters" role="group" aria-label="Show">
          {FILTERS.map(([k, label]) => (
            <button key={k || 'all'} type="button" aria-pressed={filter === k} onClick={() => setFilter(k)}>{label}</button>
          ))}
        </div>
        {c && (
          <p className="gb-sum">
            <strong>{c.all}</strong> guests · {c.phone} with a phone · {c.email} with an email
            {c.contact_ok > 0 && <> · {c.contact_ok} OK to contact</>}
          </p>
        )}
        <div className="ibx-row gb-acts">
          <a className="btn btn-small" href={`/api/guestbook/export.csv${filter === 'ok' ? '?only_ok=true' : ''}`} download>
            <Download size={15} aria-hidden="true" /> {filter === 'ok' ? 'Download OK list' : 'Download all'}
          </a>
          <button className="btn btn-small" disabled={refreshing || data?.running} onClick={refresh}>
            <RefreshCw size={15} aria-hidden="true" className={refreshing || data?.running ? 'spin' : ''} /> {refreshing || data?.running ? 'Updating…' : 'Update'}
          </button>
          <span className="muted small ibx-end">Updated {timeAgo(data?.last_at ?? null)}</span>
        </div>
        {(error || data?.error) && <p className="error" role="alert">{error || data?.error}</p>}
        {!data && !error && (
          <div className="ibx-items ibx-skeleton" aria-busy="true" aria-label="Loading guests">
            {[0, 1, 2, 3].map((i) => <span key={i} className="ibx-skel-row" />)}
          </div>
        )}
        {data && shown.length === 0 && (
          <p className="muted ibx-empty">
            {data.guests.length === 0 ? (data.running ? 'Bringing in your past guests from Hospitable…' : 'No guests yet. Press Update to bring them in from Hospitable.') : 'No guests match.'}
          </p>
        )}
        {shown.length > 0 && (
          <ul className="ibx-items ibx-ups">
            {shown.map((g) => (
              <li key={g.id}>
                <button type="button" className="ibx-up gb-row" aria-current={g.id === openId ? 'true' : undefined} onClick={() => pick(g)}>
                  <span className="ibx-up-main">
                    <strong>{fullName(g)}</strong>
                    <span className="ibx-sub">
                      {g.stays ? `${g.stays} ${g.stays === 1 ? 'stay' : 'stays'}, last ${monthYear(g.last_stay)}` : g.cancelled ? 'Didn’t stay' : 'Asked, didn’t book'}
                      {g.location && ` · ${g.location}`}
                    </span>
                    <span className="gb-icons">
                      <ChannelTags platforms={g.platforms} />
                      {g.phone && <Phone size={14} aria-label="Has a phone" />}
                      {g.email && <Mail size={14} aria-label="Has an email" />}
                      {g.contact_ok === 'yes' && <span className="gb-ok">OK to contact</span>}
                      {g.contact_ok === 'no' && <span className="gb-no">Don’t contact</span>}
                    </span>
                  </span>
                </button>
              </li>
            ))}
          </ul>
        )}
      </section>
      <div className="convo-pane">
        {openId ? <GuestCard key={openId} id={openId} onChanged={load} /> : (
          <div className="pick-one">
            <Users size={36} strokeWidth={1.5} aria-hidden="true" />
            <p>Pick a guest to see their stays and contact details.</p>
          </div>
        )}
      </div>
    </div>
  )
}

const STATUS: Record<string, string> = {
  accepted: 'Stayed', checkpoint: 'Stayed', confirmed: 'Stayed', booked: 'Stayed', paid: 'Booked',
  cancelled: 'Cancelled', 'not accepted': 'Didn’t go through', expired: 'Didn’t pay', requested: 'Asked to book', message: 'Asked a question',
}

function GuestCard({ id, onChanged }: { id: number; onChanged: () => void }) {
  const navigate = useNavigate()
  const [g, setG] = useState<BookGuestFull | null>(null)
  const [error, setError] = useState('')
  const [note, setNote] = useState('')
  const [saving, setSaving] = useState(false)
  const today = new Date().toISOString().slice(0, 10)

  useEffect(() => {
    api.guestBookOne(id).then((d) => { setG(d); setNote(d.note) }).catch((e: ApiError) => setError(e.message))
  }, [id])

  async function save(change: { contact_ok?: string; note?: string }) {
    setSaving(true); setError('')
    try {
      const r = await api.guestBookEdit(id, change)
      setG((old) => old && { ...old, ...r })
      onChanged()
    } catch (e) { setError((e as ApiError).message) }
    setSaving(false)
  }

  if (error && !g) return <p className="error" role="alert">{error}</p>
  if (!g) return null
  return (
    <article className="convo ibx-read gb-card" aria-label={fullName(g)}>
      <header className="ibx-read-head">
        <button className="link-btn convo-back" onClick={() => navigate('/guests?view=list')} aria-label="Back to the guest list">
          <ArrowLeft size={18} aria-hidden="true" />
        </button>
        {g.photo && <img className="gb-photo" src={g.photo} alt="" />}
        <div className="ibx-read-who">
          <h2>{fullName(g)}</h2>
          <p>
            {[g.location, g.stays ? `${g.stays} ${g.stays === 1 ? 'stay' : 'stays'}, ${g.nights} nights` : '', g.first_stay ? `first ${monthYear(g.first_stay)}` : ''].filter(Boolean).join(' · ')}
          </p>
        </div>
      </header>

      <dl className="gb-contact">
        <dt>Phone</dt>
        <dd>{g.phone ? <a href={`tel:${g.phone}`}>{phoneText(g.phone)}</a> : <span className="muted">Not shared</span>}</dd>
        <dt>Email</dt>
        <dd>{g.email ? <a href={`mailto:${g.email}`}>{g.email}</a> : <span className="muted">{g.platforms.some((p) => p.includes('airbnb')) ? 'Airbnb doesn’t share it' : 'Not shared'}</span>}</dd>
        <dt>OK to contact</dt>
        <dd>
          <div className="ibx-seg" role="group" aria-label="OK to contact about offers">
            {([['yes', 'Yes'], ['', 'Not asked'], ['no', 'No']] as [string, string][]).map(([k, label]) => (
              <button key={k || 'unknown'} type="button" disabled={saving} aria-pressed={g.contact_ok === k} onClick={() => save({ contact_ok: k })}>{label}</button>
            ))}
          </div>
        </dd>
        <dt><label htmlFor="gb-note">Note</label></dt>
        <dd>
          <textarea id="gb-note" className="gb-note" rows={2} value={note} onChange={(e) => setNote(e.target.value)}
            onBlur={() => { if (note.trim() !== g.note) save({ note }) }} placeholder="Anything to remember about them" />
        </dd>
      </dl>
      {error && <p className="error" role="alert">{error}</p>}

      <h3 className="gb-h">Stays and requests</h3>
      <ul className="gb-stays">
        {g.history.map((s) => (
          <li key={s.reservation_id}>
            <span className="gb-when">{stayDates(s.arrival, s.departure)} {s.arrival.slice(0, 4)}</span>
            <span>{s.property_name || 'A home'}{s.nights ? `, ${s.nights} nights` : ''}{s.party ? `, ${s.party} guests` : ''}</span>
            <span className="ibx-tags">
              <span className={`ch-tag ch-${channelOf(s.platform)}`}>{platformName(s.platform)}</span>
              <span className={`gb-st ${s.booked ? '' : 'is-off'}`}>{s.booked && s.arrival > today ? 'Upcoming' : STATUS[s.status] || s.status}</span>
            </span>
            <Link className="ibx-link" to={`/guests/${s.reservation_id}`}>Conversation</Link>
          </li>
        ))}
      </ul>
    </article>
  )
}
