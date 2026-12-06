import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { BedDouble, ChevronLeft, ChevronRight, CircleAlert, LogIn, LogOut, MessageCircle, Moon, RefreshCw, Sparkles, Users, X } from 'lucide-react'
import { api, ApiError, money, platformName, timeAgo, type CalendarData, type Stay } from '../api'

/** "The Craftsman House | Prime Location | 4BD" shows as "The Craftsman House" (full name on hover). */
const shortHome = (h: string) => h.split('|')[0].trim()

// ---------- dates as plain day numbers (no time zones, no daylight-saving surprises) ----------

const DAY = 864e5
const dayNum = (iso: string) => {
  const [y, m, d] = iso.split('-').map(Number)
  return Math.round(Date.UTC(y, m - 1, d) / DAY)
}
const asDate = (iso: string) => new Date(iso + 'T12:00:00')
const niceDay = (iso: string) => asDate(iso).toLocaleDateString(undefined, { weekday: 'short', month: 'short', day: 'numeric' })
const firstName = (name: string) => name.split(' ')[0] || name

function inDays(iso: string, today: string) {
  const n = dayNum(iso) - dayNum(today)
  if (n === 0) return 'Today'
  if (n === 1) return 'Tomorrow'
  if (n === -1) return 'Yesterday'
  return n > 0 ? `in ${n} days` : `${-n} days ago`
}

function nightsOf(s: Stay) {
  return s.nights ?? dayNum(s.departure) - dayNum(s.arrival)
}

/** Colour for each booking site. Each bar also carries its label, so colour is never the only clue. */
function platformKey(p: string) {
  const name = platformName(p)
  return name === 'Airbnb' ? 'airbnb' : name === 'Vrbo' ? 'vrbo' : name === 'Direct' ? 'direct' : 'other'
}

function Avatar({ name, photo, size = 44 }: { name: string; photo?: string; size?: number }) {
  const [broken, setBroken] = useState(false)
  const style = { width: size, height: size, fontSize: size * 0.42 }
  if (photo && !broken) {
    return <img className="avatar avatar-photo" style={style} src={photo} alt="" aria-hidden="true" loading="lazy" referrerPolicy="no-referrer" onError={() => setBroken(true)} />
  }
  return <span className="avatar" style={style} aria-hidden="true">{name.slice(0, 1).toUpperCase()}</span>
}

// ---------- the page ----------

export default function Calendar() {
  const [data, setData] = useState<CalendarData | null>(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [picked, setPicked] = useState<Stay | null>(null)

  const load = useCallback((refresh = false) => {
    setBusy(true)
    api.calendar(refresh).then((d) => { setData(d); setError('') }).catch((e: ApiError) => setError(e.message)).finally(() => setBusy(false))
  }, [])
  useEffect(() => { load(false) }, [load])

  return (
    <div className="cal">
      <header className="cal-head">
        <h1 className="display">Calendar</h1>
        <div className="cal-head-right">
          {data?.saved_at && <span className="muted small">Updated {timeAgo(data.saved_at)}</span>}
          <button className="btn btn-small" onClick={() => load(true)} disabled={busy}>
            <RefreshCw size={15} aria-hidden="true" className={busy ? 'spin' : ''} /> {busy ? 'Updating…' : 'Update'}
          </button>
        </div>
      </header>

      {error && !data && <p className="error" role="alert">{error}</p>}
      {!data && !error && <p className="muted">Getting your reservations from Hospitable…</p>}
      {data?.error && <p className="error"><CircleAlert size={16} aria-hidden="true" /> {data.error}</p>}

      {data && (
        <>
          <HomeCards data={data} onPick={setPicked} />
          <MonthTimeline data={data} picked={picked} onPick={setPicked} />
          {picked && <StayCard stay={picked} today={data.today} onClose={() => setPicked(null)} />}
          <ComingUp data={data} />
        </>
      )}
    </div>
  )
}

// ---------- 1. One card per home: who's there now, who's next ----------

function HomeCards({ data, onPick }: { data: CalendarData; onPick: (s: Stay) => void }) {
  const t = data.today
  const monthStart = dayNum(t.slice(0, 8) + '01')
  const monthDays = new Date(Number(t.slice(0, 4)), Number(t.slice(5, 7)), 0).getDate()

  return (
    <section className="home-cards" aria-label="Your homes today">
      {data.homes.map((home) => {
        const stays = data.stays.filter((s) => s.property_name === home)
        const now = stays.find((s) => s.arrival <= t && s.departure > t)
        const outToday = stays.find((s) => s.departure === t)
        const inToday = stays.find((s) => s.arrival === t)
        const next = stays.find((s) => s.arrival > t)
        // How full this month is
        let booked = 0
        for (const s of stays) {
          const a = Math.max(dayNum(s.arrival), monthStart)
          const b = Math.min(dayNum(s.departure), monthStart + monthDays)
          if (b > a) booked += b - a
        }
        const pct = Math.round((booked / monthDays) * 100)
        const busy = Boolean(now)

        return (
          <article key={home} className={`home-card ${busy ? 'is-busy' : 'is-free'}`}>
            <header>
              <h2 title={home}>{shortHome(home)}</h2>
              <span className={`home-state ${busy ? 'home-state-busy' : ''}`}>
                {busy ? <><BedDouble size={15} aria-hidden="true" /> Guest staying</> : 'Empty tonight'}
              </span>
            </header>

            {(outToday || inToday) && (
              <div className="today-moves">
                {outToday && <span className="move move-out"><LogOut size={15} aria-hidden="true" /> {firstName(outToday.guest_name)} leaves today</span>}
                {inToday && <span className="move move-in"><LogIn size={15} aria-hidden="true" /> {firstName(inToday.guest_name)} arrives today</span>}
              </div>
            )}

            {now ? (
              <button className="home-guest" onClick={() => onPick(now)}>
                <Avatar name={now.guest_name} photo={now.photo} />
                <span>
                  <strong>{now.guest_name}</strong>
                  <span className="muted small">Leaves {niceDay(now.departure)} · {inDays(now.departure, t)}</span>
                </span>
              </button>
            ) : null}

            {next && (!now || next.arrival >= now.departure) && (
              <button className="home-guest home-next" onClick={() => onPick(next)}>
                <Avatar name={next.guest_name} photo={next.photo} size={36} />
                <span>
                  <span className="muted small">Next guest</span>
                  <strong>{next.guest_name}</strong>
                  <span className="muted small">{niceDay(next.arrival)} · {inDays(next.arrival, t)}</span>
                </span>
              </button>
            )}
            {!now && !next && <p className="muted small">No bookings coming up.</p>}

            <div className="fill" title={`${booked} of ${monthDays} nights booked this month`}>
              <span className="fill-bar"><span style={{ width: `${Math.min(pct, 100)}%` }} /></span>
              <span className="muted small">{asDate(t).toLocaleDateString(undefined, { month: 'long' })}: {pct}% booked</span>
            </div>
          </article>
        )
      })}
    </section>
  )
}

// ---------- 2. The month: one row per home, one bar per stay ----------

function MonthTimeline({ data, picked, onPick }: { data: CalendarData; picked: Stay | null; onPick: (s: Stay) => void }) {
  const [offset, setOffset] = useState(0) // months away from this month
  const scroller = useRef<HTMLDivElement>(null)

  const t = data.today
  const ty = Number(t.slice(0, 4)), tm = Number(t.slice(5, 7)) - 1
  const first = new Date(Date.UTC(ty, tm + offset, 1))
  const days = new Date(Date.UTC(first.getUTCFullYear(), first.getUTCMonth() + 1, 0)).getUTCDate()
  const start = Math.round(first.getTime() / DAY)
  const end = start + days
  const todayN = dayNum(t)
  const title = first.toLocaleDateString(undefined, { month: 'long', year: 'numeric', timeZone: 'UTC' })
  const earliest = dayNum(data.from)

  const dayList = useMemo(() => Array.from({ length: days }, (_, i) => {
    const d = new Date((start + i) * DAY)
    const wd = d.getUTCDay()
    return { n: start + i, day: d.getUTCDate(), letter: d.toLocaleDateString(undefined, { weekday: 'narrow', timeZone: 'UTC' }), weekend: wd === 0 || wd === 6 }
  }), [start, days])

  // On a phone, slide so today is in view.
  useEffect(() => {
    const el = scroller.current
    if (!el || offset !== 0) return
    const todayEl = el.querySelector<HTMLElement>('.tl-day.is-today')
    const label = el.querySelector<HTMLElement>('.tl-corner')
    if (!todayEl || !label) return
    const x = todayEl.getBoundingClientRect().left - el.getBoundingClientRect().left + el.scrollLeft
    el.scrollLeft = Math.max(0, x - label.offsetWidth - todayEl.offsetWidth * 2)
  }, [offset, todayN, start, days])

  return (
    <section className="month-card" aria-label="Month calendar">
      <div className="month-bar">
        <button className="icon-btn" onClick={() => setOffset((o) => o - 1)} disabled={start <= earliest} aria-label="Previous month"><ChevronLeft size={22} /></button>
        <h2>{title}</h2>
        <button className="icon-btn" onClick={() => setOffset((o) => o + 1)} disabled={offset >= 12} aria-label="Next month"><ChevronRight size={22} /></button>
        {offset !== 0 && <button className="btn btn-small" onClick={() => setOffset(0)}>Today</button>}
      </div>

      <div className="month-scroll" ref={scroller}>
        <div className="month-grid" style={{ ['--days' as string]: days }}>
          <div className="tl-corner" />
          <div className="tl-days" aria-hidden="true">
            {dayList.map((d) => (
              <span key={d.n} className={`tl-day ${d.weekend ? 'is-weekend' : ''} ${d.n === todayN ? 'is-today' : ''}`}>
                <em>{d.letter}</em><b>{d.day}</b>
              </span>
            ))}
          </div>

          {data.homes.map((home) => (
            <div key={home} className="tl-row">
              <div className="tl-home" title={home}>{shortHome(home)}</div>
              <div className="tl-track">
                {dayList.map((d) => (
                  <span key={d.n} className={`tl-cell ${d.weekend ? 'is-weekend' : ''} ${d.n === todayN ? 'is-today' : ''} ${d.n < todayN ? 'is-past' : ''}`} />
                ))}
                {data.stays.filter((s) => s.property_name === home).map((s) => {
                  const a = dayNum(s.arrival), b = dayNum(s.departure)
                  if (b <= start || a >= end) return null
                  // Arrive in the afternoon, leave in the morning: bars start and end mid-day, so turnovers show.
                  const left = Math.max(a - start + 0.5, 0)
                  const right = Math.min(b - start + 0.5, days)
                  const past = b <= todayN
                  const now = a <= todayN && todayN < b
                  const on = picked?.id === s.id
                  return (
                    <button
                      key={s.id}
                      className={`tl-stay edge-${platformKey(s.platform)} ${past ? 'is-past' : ''} ${now ? 'is-now' : ''} ${on ? 'is-on' : ''} ${a < start ? 'cut-left' : ''} ${b > end - 1 ? 'cut-right' : ''}`}
                      style={{ left: `${(left / days) * 100}%`, width: `${((right - left) / days) * 100}%` }}
                      onClick={() => onPick(s)}
                      title={`${s.guest_name} · ${niceDay(s.arrival)} → ${niceDay(s.departure)} · ${platformName(s.platform)}`}
                      aria-label={`${s.guest_name}, ${niceDay(s.arrival)} to ${niceDay(s.departure)}, ${platformName(s.platform)}`}
                    >
                      <Avatar name={s.guest_name} photo={s.photo} size={26} />
                      <span>{firstName(s.guest_name)}</span>
                    </button>
                  )
                })}
              </div>
            </div>
          ))}
        </div>
      </div>

      <div className="tl-legend">
        <span><i className="swatch swatch-now" />Staying now</span>
        <span><i className="swatch swatch-booked" />Booked</span>
        <span><i className="swatch swatch-booked edge-airbnb" />Airbnb</span>
        <span><i className="swatch swatch-booked edge-vrbo" />Vrbo</span>
        <span><i className="swatch swatch-today" />Today</span>
        <span className="muted">Tap a stay to see it</span>
      </div>
    </section>
  )
}

// ---------- The stay you tapped ----------

function StayCard({ stay, today, onClose }: { stay: Stay; today: string; onClose: () => void }) {
  const nights = nightsOf(stay)
  return (
    <section className="stay-card" aria-label={`Stay: ${stay.guest_name}`}>
      <button className="icon-btn stay-close" onClick={onClose} aria-label="Close"><X size={20} /></button>
      <div className="stay-who">
        <Avatar name={stay.guest_name} photo={stay.photo} size={56} />
        <div>
          <h2>{stay.guest_name}</h2>
          <p className="muted">{stay.property_name}</p>
        </div>
        <span className={`platform site-chip site-${platformKey(stay.platform)}`}>{platformName(stay.platform)}</span>
      </div>
      <div className="stay-dates">
        <div><span className="muted small"><LogIn size={14} aria-hidden="true" /> Check-in</span><strong>{niceDay(stay.arrival)}</strong><span className="muted small">{inDays(stay.arrival, today)}</span></div>
        <div className="stay-arrow" aria-hidden="true">→</div>
        <div><span className="muted small"><LogOut size={14} aria-hidden="true" /> Checkout</span><strong>{niceDay(stay.departure)}</strong><span className="muted small">{inDays(stay.departure, today)}</span></div>
      </div>
      <div className="stay-facts">
        <span><Moon size={16} aria-hidden="true" /> {nights} night{nights === 1 ? '' : 's'}</span>
        {stay.guests != null && <span><Users size={16} aria-hidden="true" /> {stay.guests} guest{stay.guests === 1 ? '' : 's'}</span>}
        {stay.payout_cents != null && <span className="amount-in"><strong>{money(stay.payout_cents)}</strong> payout</span>}
      </div>
      <Link to={`/guests/${stay.id}`} className="btn"><MessageCircle size={18} aria-hidden="true" /> Open conversation</Link>
    </section>
  )
}

// ---------- 3. Coming up: the next arrivals, in order ----------

function ComingUp({ data }: { data: CalendarData }) {
  const [all, setAll] = useState(false)
  const t = data.today
  const coming = data.stays.filter((s) => s.arrival >= t)
  const shown = all ? coming : coming.slice(0, 8)

  return (
    <section className="coming" aria-label="Coming up">
      <h2 className="section-title">Coming up</h2>
      {coming.length === 0 && <p className="muted">No reservations coming up.</p>}
      <ul className="coming-list">
        {shown.map((s) => {
          const nights = nightsOf(s)
          const turnover = data.stays.some((o) => o.id !== s.id && o.property_name === s.property_name && o.departure === s.arrival)
          const d = asDate(s.arrival)
          const soon = dayNum(s.arrival) - dayNum(t) <= 1
          return (
            <li key={s.id}>
              <Link to={`/guests/${s.id}`} className={`coming-row ${soon ? 'is-soon' : ''}`}>
                <span className="date-block" aria-hidden="true">
                  <em>{d.toLocaleDateString(undefined, { month: 'short' })}</em>
                  <b>{d.getDate()}</b>
                  <em>{d.toLocaleDateString(undefined, { weekday: 'short' })}</em>
                </span>
                <Avatar name={s.guest_name} photo={s.photo} size={40} />
                <span className="coming-text">
                  <strong>{s.guest_name}</strong>
                  <span className="muted small">
                    {s.property_name} · {nights} night{nights === 1 ? '' : 's'}{s.guests != null ? ` · ${s.guests} guest${s.guests === 1 ? '' : 's'}` : ''}
                  </span>
                  {turnover && <span className="turnover"><Sparkles size={13} aria-hidden="true" /> Same-day turnover</span>}
                </span>
                <span className="coming-right">
                  <span className={`platform site-chip site-${platformKey(s.platform)}`}>{platformName(s.platform)}</span>
                  <span className={`when ${soon ? 'when-soon' : ''}`}>{inDays(s.arrival, t)}</span>
                </span>
              </Link>
            </li>
          )
        })}
      </ul>
      {coming.length > 8 && (
        <button className="btn btn-small" onClick={() => setAll((a) => !a)}>{all ? 'Show fewer' : `Show all ${coming.length}`}</button>
      )}
    </section>
  )
}

