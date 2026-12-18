import { useCallback, useEffect, useRef, useState } from 'react'
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom'
import { AlarmClock, Archive, DoorOpen, Lightbulb, ArchiveRestore, CalendarClock, Settings2, ArrowLeft, Check, CheckCheck, CircleAlert, MessageCircle, RefreshCw, Search, Send, Sparkles, Undo2, X } from 'lucide-react'
import {
  api, ApiError, channelOf, messageTime, platformName, stayDates, timeAgo, whenShort,
  type Channel, type ConvoAction, type SchedBrief, type SchedReady, type SchedStatus, type UpcomingMsg, type Conversation, type GuestsInfo, type InboxRow,
} from '../api'
import GuestBook from './GuestBook'

// The Guests inbox: two views. Conversations (every guest chat, newest first) and Scheduled
// (every message lined up to go out). On a computer the list and the open item sit side by
// side; on a phone you see one, then the other. The view lives in the URL (?view=scheduled).
export default function Guests() {
  const { id } = useParams()
  const [params] = useSearchParams()
  const scheduled = !id && params.get('view') === 'scheduled'
  const list = !id && params.get('view') === 'list'
  const openGuest = list ? Number(params.get('g')) || null : null
  const openMsg = scheduled ? params.get('msg') || '' : ''
  const [info, setInfo] = useState<GuestsInfo | null>(null)
  const [error, setError] = useState('')
  const [bump, setBump] = useState(0)  // changes whenever the list should refresh now
  const refreshList = useCallback(() => setBump((n) => n + 1), [])
  const [listActs, setListActs] = useState(0)  // archive / replied from the list: the open conversation re-reads
  const [waiting, setWaiting] = useState<number | null>(null)  // conversations needing a reply
  const [lined, setLined] = useState<number | null>(null)  // messages lined up to go out

  const loadInfo = useCallback(() => {
    api.guests().then((g) => { setInfo(g); setError('') }).catch((e: ApiError) => setError(e.message))
  }, [])

  const busy = !!info && (info.checking || info.import.running)
  useEffect(() => {
    loadInfo()
    const t = setInterval(loadInfo, busy ? 3000 : 20000)
    return () => clearInterval(t)
  }, [loadInfo, busy])

  const connected = !!info?.hospitable_connected
  // Each view's count shows on its tab before you open it.
  useEffect(() => {
    if (connected && waiting === null && scheduled) api.inbox('inbox').then((d) => setWaiting(d.waiting)).catch(() => {})
  }, [connected, waiting, scheduled])
  // The Scheduled count shows on the tab before you open it.
  useEffect(() => {
    if (connected && lined === null && !scheduled) api.lined().then((r) => setLined(r.items.filter((m) => !m.cancelled).length)).catch(() => {})
  }, [connected, lined, scheduled])

  if (error && !info) return <p className="error" role="alert">{error}</p>
  if (!info) return null
  const ready = info.hospitable_connected && info.claude_connected

  return (
    <div className={`guests ${id || openMsg || openGuest ? 'has-open' : ''}`}>
      <header className="guests-head">
        <h1 className="display">Inbox</h1>
        {info.hospitable_connected && (
          <nav className="ibx-views" aria-label="Inbox views">
            <Link to="/guests" aria-current={!scheduled && !list ? 'page' : undefined}>
              Conversations {waiting !== null && <span className={`ibx-n ${waiting > 0 ? 'is-due' : ''}`} title={`${waiting} need a reply`}>{waiting}</span>}
            </Link>
            <Link to="/guests?view=scheduled" aria-current={scheduled ? 'page' : undefined}>
              Scheduled {lined !== null && <span className="ibx-n" title={`${lined} lined up for the next 30 days`}>{lined}</span>}
            </Link>
            <Link to="/guests?view=list" aria-current={list ? 'page' : undefined}>Guest list</Link>
          </nav>
        )}
        <Link to="/settings/properties" className="ibx-link"><Settings2 size={16} aria-hidden="true" /> Automatic messages</Link>
      </header>

      {!ready && <SetupSteps info={info} />}
      {info.hospitable_connected && <StatusStrip info={info} onChange={() => { loadInfo(); refreshList() }} />}

      {info.hospitable_connected && (list ? (
        <GuestBook openId={openGuest} />
      ) : scheduled ? (
        <ScheduledView openMsg={openMsg} onCount={setLined} />
      ) : (
        <div className="inbox-layout">
          <InboxList openId={id} bump={bump} onWaiting={setWaiting} onChanged={() => { loadInfo(); setListActs((n) => n + 1) }} />
          <div className="convo-pane">
            {id ? <ConversationView key={id} id={id} claudeReady={info.claude_connected} onChanged={refreshList} listActs={listActs} /> : <PickOne />}
          </div>
        </div>
      ))}
    </div>
  )
}

function PickOne() {
  return (
    <div className="pick-one">
      <MessageCircle size={36} strokeWidth={1.5} aria-hidden="true" />
      <p>Pick a conversation to read it and reply.</p>
    </div>
  )
}

// ---------- scheduled messages (early check-in offers) ----------

const schedDay = (iso: string) => new Date(iso).toLocaleDateString(undefined, { weekday: 'short', month: 'short', day: 'numeric' })
const schedWhen = (iso: string) => new Date(iso).toLocaleString(undefined, { weekday: 'short', month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' })

/** Small tag on a conversation: what's lined up for this stay. */
function SchedTag({ s }: { s: SchedBrief }) {
  if (s.state === 'waiting') return <span className="tag-wait"><AlarmClock size={12} aria-hidden="true" /> {s.name}: needs your OK</span>
  if (s.state === 'error') return <span className="tag-bad"><CircleAlert size={12} aria-hidden="true" /> {s.name} didn't send</span>
  if (s.state === 'sent') return <span className="tag-ready"><Check size={12} aria-hidden="true" /> {s.name} sent</span>
  return <span className="tag-sched" title={`Goes out ${schedWhen(s.at)}${s.mode === 'auto' ? ' on its own' : ', after your OK'}`}><AlarmClock size={12} aria-hidden="true" /> {s.name} · {schedDay(s.at)}</span>
}

/** What Savannah puts in your reply box: the filled-in message, and which lined-up message it is. */
type Inserted = { text: string; notes: string; item: SchedReady; n: number }

/** In the open conversation: an early check-in offer (or another message waiting for you) you can put in your reply. */
function SchedStrip({ s, reservationId, onInsert, onDone }: {
  s: SchedStatus; reservationId: string; onInsert: (x: Inserted) => void; onDone: () => void
}) {
  const [busy, setBusy] = useState('')
  const [msg, setMsg] = useState('')
  const ready = s.ready ?? []
  async function use(item: SchedReady) {
    setBusy(item.key); setMsg('')
    try {
      const r = await api.schedCompose(item, reservationId)
      onInsert({ text: r.text, notes: r.notes, item, n: Date.now() })
    } catch (e) { setMsg((e as ApiError).message); onDone() }
    setBusy('')
  }
  async function skip(item: SchedReady) {
    setBusy(item.key); setMsg('')
    try { await api.schedHandled(item, reservationId, 'skipped'); onDone() } catch (e) { setMsg((e as ApiError).message) }
    setBusy('')
  }
  if (!ready.length) {
    if (s.state !== 'planned' && s.state !== 'sent') return null
    return (
      <p className="sched-line">
        <AlarmClock size={14} aria-hidden="true" />
        {s.state === 'planned'
          ? <>{s.name} goes out {schedWhen(s.at)}{s.mode === 'auto' ? ' on its own' : ''}.</>
          : <>{s.name} sent {schedWhen(s.at)}.</>}
      </p>
    )
  }
  return (
    <section className="sched-offers" aria-label="Messages you can send now">
      {ready.map((r) => (
        <div key={r.key} className={`sched-offer ${r.early_checkin ? 'is-early' : ''}`}>
          <button className="sched-offer-use" disabled={!!busy} onClick={() => use(r)}>
            {r.early_checkin ? <DoorOpen size={16} aria-hidden="true" /> : <AlarmClock size={16} aria-hidden="true" />}
            <span>{r.early_checkin ? <><strong>Early check-in available.</strong> Offer it</> : <><strong>{r.name}</strong> is ready. Put it in my reply</>}</span>
            {busy === r.key && <span className="muted small">Filling in…</span>}
          </button>
          <button className="link-btn sched-offer-skip" disabled={!!busy} onClick={() => skip(r)}>{r.early_checkin ? "Don't offer" : 'Skip'}</button>
        </div>
      ))}
      {msg && <p className="error" role="alert">{msg}</p>}
    </section>
  )
}

/** Idea icon: early check-in was (or is) possible for this stay. */
function EarlyIcon() {
  const tip = 'Eligible for early check-in: the night before was empty and nobody checked out that day'
  return <span className="early-ok" title={tip}><Lightbulb size={15} aria-hidden="true" /><span className="sr-only">{tip}</span></span>
}

// ---------- scheduled: every message lined up to go out ----------

const dayHead = (iso: string) => new Date(iso.slice(0, 10) + 'T12:00').toLocaleDateString(undefined, { weekday: 'long', month: 'short', day: 'numeric' })
const clockOf = (iso: string) => new Date(iso).toLocaleTimeString(undefined, { hour: 'numeric', minute: '2-digit' })

type Sender = '' | 'hospitable' | 'savannah'

/** Scheduled: messages lined up for the next 30 days, by day, and the one you pick with Cancel / Restore. */
function ScheduledView({ openMsg, onCount }: { openMsg: string; onCount: (n: number) => void }) {
  const navigate = useNavigate()
  const [items, setItems] = useState<UpcomingMsg[] | null>(null)
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(false)
  const [sender, setSender] = useState<Sender>('')

  const load = useCallback((refresh = false) => {
    setLoading(true)
    api.lined(refresh)
      .then((r) => { setItems(r.items); setError(r.error); onCount(r.items.filter((m) => !m.cancelled).length) })
      .catch((e: ApiError) => setError(e.message))
      .finally(() => setLoading(false))
  }, [onCount])
  useEffect(() => { load(false) }, [load])

  const changed = (m: UpcomingMsg) => {
    const next = (items ?? []).map((x) => (x.id === m.id ? m : x))
    setItems(next)
    onCount(next.filter((x) => !x.cancelled).length)
  }
  const shown = (items ?? []).filter((m) => !sender || m.source === sender)
  const days: [string, UpcomingMsg[]][] = []
  for (const m of shown) {
    const d = m.due_at.slice(0, 10)
    if (!days.length || days[days.length - 1][0] !== d) days.push([d, []])
    days[days.length - 1][1].push(m)
  }
  const open = (items ?? []).find((m) => m.id === openMsg) || null
  const pick = (m: UpcomingMsg) => navigate(`/guests?view=scheduled&msg=${encodeURIComponent(m.id)}`)

  return (
    <div className="inbox-layout">
      <section className="inbox-list" aria-label="Scheduled messages">
        <div className="ibx-row">
          <div className="ibx-seg" role="group" aria-label="Sent by">
            {([['', 'All'], ['hospitable', 'Hospitable'], ['savannah', 'Savannah']] as [Sender, string][]).map(([k, label]) => (
              <button key={k || 'all'} type="button" aria-pressed={sender === k} onClick={() => setSender(k)}>{label}</button>
            ))}
          </div>
          <button className="btn btn-small ibx-end" disabled={loading} onClick={() => load(true)}>
            <RefreshCw size={15} aria-hidden="true" className={loading && items ? 'spin' : ''} /> {loading && items ? 'Checking…' : 'Refresh'}
          </button>
        </div>
        {error && <p className="error" role="alert">{error}</p>}
        {!items && !error && (
          <div className="ibx-items ibx-skeleton" aria-busy="true" aria-label="Checking Hospitable">
            {[0, 1, 2, 3].map((i) => <span key={i} className="ibx-skel-row" />)}
          </div>
        )}
        {items && shown.length === 0 && !error && (
          <p className="muted ibx-empty">{sender ? 'Nothing lined up from this sender.' : 'Nothing lined up to go out in the next 30 days.'}</p>
        )}
        {days.length > 0 && (
          <div className="ibx-items">
            {days.map(([d, list]) => (
              <section key={d} aria-label={dayHead(d)}>
                <h2 className="ibx-day">{dayHead(d)}</h2>
                <ul className="ibx-ups">
                  {list.map((m) => (
                    <li key={m.id}>
                      <button type="button" className={`ibx-up ${m.cancelled ? 'is-cancelled' : ''}`} aria-current={m.id === openMsg ? 'true' : undefined} onClick={() => pick(m)}>
                        <span className="ibx-up-time">{clockOf(m.due_at)}</span>
                        <span className="ibx-up-main">
                          <strong>{m.title}</strong>
                          <span className="ibx-sub">{m.guest_name}, {shortName(m.property_name)}</span>
                          <span className="ibx-tags">
                            <span className={`ibx-src is-${m.source}`}>{m.source === 'hospitable' ? 'Hospitable' : 'Savannah'}</span>
                            {m.cancelled && <span className="ibx-cx">Cancelled</span>}
                          </span>
                        </span>
                      </button>
                    </li>
                  ))}
                </ul>
              </section>
            ))}
          </div>
        )}
      </section>
      <div className="convo-pane">
        {open ? <ScheduledRead key={open.id} m={open} onChanged={changed} /> : (
          <div className="pick-one">
            <CalendarClock size={36} strokeWidth={1.5} aria-hidden="true" />
            <p>{openMsg && items ? 'That message isn’t lined up anymore.' : 'Pick a message to read it or cancel it.'}</p>
          </div>
        )}
      </div>
    </div>
  )
}

const shortName = (home: string) => (home || '').split('|')[0].trim()

/** One lined-up message: who gets it and when, its text, and Cancel (asked twice) or Restore. */
function ScheduledRead({ m, onChanged }: { m: UpcomingMsg; onChanged: (m: UpcomingMsg) => void }) {
  const navigate = useNavigate()
  const [asking, setAsking] = useState(false)
  const [busy, setBusy] = useState(false)
  const [fail, setFail] = useState('')
  async function act(action: 'cancel' | 'restore') {
    setBusy(true); setFail('')
    try {
      await api.upcomingAct(m, action)
      onChanged({ ...m, cancelled: action === 'cancel' })
      setAsking(false)
    } catch (e) { setFail((e as ApiError).message) }
    setBusy(false)
  }
  const when = new Date(m.due_at).toLocaleString(undefined, { weekday: 'long', month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' })
  return (
    <article className="convo ibx-read" aria-label={m.title}>
      <header className="ibx-read-head">
        <button className="link-btn convo-back" onClick={() => navigate('/guests?view=scheduled')} aria-label="Back to scheduled messages">
          <ArrowLeft size={18} aria-hidden="true" />
        </button>
        <div className="ibx-read-who">
          <h2>{m.title} {m.cancelled && <span className="ibx-cx">Cancelled</span>}</h2>
          <p>
            {m.cancelled ? 'Was going out' : 'Goes out'} {when} to <Link to={`/guests/${m.reservation_id}`}>{m.guest_name}</Link>, {shortName(m.property_name)}.
            {' '}Sent by {m.source === 'hospitable' ? 'Hospitable' : 'Savannah'}.
          </p>
        </div>
      </header>
      <p className="ibx-read-text">{m.text}</p>
      <div className="ibx-read-acts">
        {m.cancelled ? (
          <button className="btn btn-small" disabled={busy} onClick={() => act('restore')}>{busy ? 'Restoring…' : 'Restore'}</button>
        ) : asking ? (
          <>
            <button className="btn btn-small btn-danger" disabled={busy} onClick={() => act('cancel')}>{busy ? 'Cancelling…' : 'Yes, cancel it'}</button>
            <button className="link-btn" disabled={busy} onClick={() => setAsking(false)}>Keep it</button>
          </>
        ) : (
          <button className="btn btn-small btn-danger" onClick={() => { setAsking(true); setFail('') }}>Cancel this message</button>
        )}
        <Link className="ibx-link" to={`/guests/${m.reservation_id}`}>Open conversation</Link>
        <span className="muted small">{m.cancelled ? 'Restore lines it up again.' : 'Cancelled messages stay in the list so you can restore them.'}</span>
      </div>
      {fail && <p className="error ibx-read-fail" role="alert">{fail}</p>}
    </article>
  )
}

// ---------- the list ----------

const CHANNELS: { key: Channel | ''; label: string }[] = [
  { key: '', label: 'All' },
  { key: 'airbnb', label: 'Airbnb' },
  { key: 'vrbo', label: 'Vrbo' },
  { key: 'direct', label: 'Direct website' },
]

/** Small coloured tag naming the booking site. */
function ChannelTag({ platform }: { platform: string }) {
  return <span className={`ch-tag ch-${channelOf(platform)}`}>{platformName(platform)}</span>
}

function InboxList({ openId, bump, onChanged, onWaiting }: { openId?: string; bump: number; onChanged: () => void; onWaiting: (n: number) => void }) {
  const [view, setView] = useState<'inbox' | 'archived'>('inbox')
  const [q, setQ] = useState('')
  const [channel, setChannel] = useState<Channel | ''>('')
  const [early, setEarly] = useState(false)  // only stays where early check-in was possible
  const [data, setData] = useState<{ total: number; waiting: number; archived: number; early: number; items: InboxRow[] } | null>(null)
  const [picked, setPicked] = useState<Set<string>>(new Set())
  const [busy, setBusy] = useState(false)
  const [note, setNote] = useState('')

  const load = useCallback(() => {
    api.inbox(view, q, 0, channel, early).then((d) => { setData(d); onWaiting(d.waiting) }).catch(() => {})
  }, [view, q, channel, early, onWaiting])

  useEffect(() => {
    const first = setTimeout(load, q ? 250 : 0)
    const t = setInterval(load, 15000)
    return () => { clearTimeout(first); clearInterval(t) }
  }, [load, q, bump])
  useEffect(() => { setPicked(new Set()) }, [view, channel])

  async function act(ids: string[], action: ConvoAction) {
    if (!ids.length) return
    setBusy(true)
    try {
      const r = await api.convoState(ids, action)
      const what = { archive: 'archived', unarchive: 'moved to the inbox', replied: 'marked as replied', unreplied: 'marked as needing a reply' }[action]
      setNote(`${r.changed} conversation${r.changed === 1 ? '' : 's'} ${what}.`)
      setTimeout(() => setNote(''), 4000)
      setPicked(new Set())
      load()
      onChanged()
    } catch { setNote('That didn\'t work. Try again.') }
    setBusy(false)
  }

  const items = data?.items ?? []
  const toggle = (id: string) => setPicked((p) => { const n = new Set(p); if (n.has(id)) n.delete(id); else n.add(id); return n })
  const allPicked = items.length > 0 && items.every((c) => picked.has(c.reservation_id))
  const pickedNeeding = items.filter((c) => picked.has(c.reservation_id) && c.needs_reply).length

  return (
    <section className="inbox-list" aria-label="Conversations">
      <div className="inbox-tools">
        <label className="search search-small">
          <Search size={16} aria-hidden="true" />
          <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Guest or home" aria-label="Search guest or home" />
        </label>
        <div className="ibx-row">
          <div className="ibx-seg" role="group" aria-label="Show">
            <button type="button" aria-pressed={view === 'inbox'} onClick={() => setView('inbox')}>Inbox</button>
            <button type="button" aria-pressed={view === 'archived'} onClick={() => setView('archived')}>
              Archived {data && data.archived > 0 && <span className="ibx-n">{data.archived}</span>}
            </button>
          </div>
          <button type="button" className="ch-chip ch-chip-early ibx-end" aria-pressed={early} onClick={() => setEarly((x) => !x)}
            title="Stays where early check-in was possible: the night before was empty and nobody checked out that day">
            <Lightbulb size={14} aria-hidden="true" /> Early check-in{data ? ` ${data.early}` : ''}
          </button>
        </div>
        <div className="ch-chips" role="group" aria-label="Filter by booking site">
          {CHANNELS.map((c) => (
            <button key={c.key || 'all'} type="button" className="ch-chip" aria-pressed={channel === c.key} onClick={() => setChannel(c.key)}>
              {c.label}
            </button>
          ))}
        </div>
        {items.length > 0 && (
          <div className={`bulk-bar ${picked.size ? 'is-on' : ''}`}>
            <label className="bulk-all">
              <input type="checkbox" checked={allPicked} onChange={() => setPicked(allPicked ? new Set() : new Set(items.map((c) => c.reservation_id)))} />
              {picked.size ? `${picked.size} selected` : 'Select all'}
            </label>
            {picked.size > 0 && (
              <span className="bulk-actions">
                {view === 'inbox' && pickedNeeding > 0 && (
                  <button className="btn btn-small" disabled={busy} onClick={() => act([...picked], 'replied')}>
                    <CheckCheck size={15} aria-hidden="true" /> Mark replied
                  </button>
                )}
                {view === 'inbox'
                  ? <button className="btn btn-small" disabled={busy} onClick={() => act([...picked], 'archive')}><Archive size={15} aria-hidden="true" /> Archive</button>
                  : <button className="btn btn-small" disabled={busy} onClick={() => act([...picked], 'unarchive')}><ArchiveRestore size={15} aria-hidden="true" /> Move to inbox</button>}
                <button className="link-btn" onClick={() => setPicked(new Set())}>Clear</button>
              </span>
            )}
          </div>
        )}
        {note && <p className="success small" role="status"><Check size={15} aria-hidden="true" /> {note}</p>}
      </div>

      {data && items.length === 0 && (
        <div className="all-clear small-clear">
          <span className="all-clear-icon"><Check size={28} strokeWidth={2} aria-hidden="true" /></span>
          <p className="muted">{q ? 'No matches.' : channel ? 'No conversations from this site here.' : view === 'archived' ? 'Nothing archived yet.' : 'Inbox empty.'}</p>
        </div>
      )}

      <ul className="convo-list">
        {items.map((c) => (
          <li key={c.reservation_id} className={`convo-li ${picked.has(c.reservation_id) ? 'is-picked' : ''}`}>
            <input type="checkbox" className="convo-pick" checked={picked.has(c.reservation_id)} onChange={() => toggle(c.reservation_id)}
              aria-label={`Select ${c.guest_name}`} />
            <Link to={`/guests/${c.reservation_id}`} className={`convo-row ${openId === c.reservation_id ? 'is-open' : ''} ${c.needs_reply ? 'is-waiting' : ''}`}>
              <Avatar name={c.guest_name} photo={c.photo} />
              <span className="convo-main">
                <span className="convo-top">
                  <strong>{c.guest_name}</strong>
                  {c.early_ok && <EarlyIcon />}
                  <span className="convo-time">{whenShort(c.last_at)}</span>
                </span>
                <span className="convo-home">{c.kind === 'inquiry' && <span className="tag-ask">Asking</span>}{c.property_name}{c.arrival ? `, ${stayDates(c.arrival, c.departure)}` : ''}</span>
                <span className="convo-last">{c.last_role === 'host' ? 'You: ' : ''}{c.last_body}</span>
                <span className="convo-tags">
                  <ChannelTag platform={c.platform} />
                  {c.needs_reply && <span className="tag-wait">Needs reply</span>}
                  {c.draft_status === 'ready' && <span className="tag-ready"><Sparkles size={12} aria-hidden="true" /> Reply ready</span>}
                  {c.scheduled && <SchedTag s={c.scheduled} />}
                </span>
              </span>
            </Link>
            <span className="convo-acts">
              {c.needs_reply && (
                <button className="icon-act" disabled={busy} onClick={() => act([c.reservation_id], 'replied')} title="Mark as already replied" aria-label={`Mark ${c.guest_name} as already replied`}>
                  <CheckCheck size={17} aria-hidden="true" />
                </button>
              )}
              {view === 'inbox'
                ? <button className="icon-act" disabled={busy} onClick={() => act([c.reservation_id], 'archive')} title="Archive" aria-label={`Archive ${c.guest_name}`}><Archive size={17} aria-hidden="true" /></button>
                : <button className="icon-act" disabled={busy} onClick={() => act([c.reservation_id], 'unarchive')} title="Move to inbox" aria-label={`Move ${c.guest_name} to inbox`}><ArchiveRestore size={17} aria-hidden="true" /></button>}
            </span>
          </li>
        ))}
      </ul>
      {data && data.total > data.items.length && (
        <p className="muted small">Showing the newest {data.items.length} of {data.total}. Search to find older ones.</p>
      )}
    </section>
  )
}

// ---------- one conversation ----------

function ConversationView({ id, claudeReady, onChanged, listActs }: { id: string; claudeReady: boolean; onChanged: () => void; listActs: number }) {
  const navigate = useNavigate()
  const [c, setC] = useState<Conversation | null>(null)
  const [error, setError] = useState('')
  const [inserted, setInserted] = useState<Inserted | null>(null)
  const bottom = useRef<HTMLDivElement>(null)

  const load = useCallback((fresh = false) => {
    api.conversation(id, fresh).then((x) => { setC(x); setError('') }).catch((e: ApiError) => setError(e.message))
  }, [id])

  // Opening: show what's saved right away, then fetch the latest from Hospitable (which can be
  // slow when it's busy) and swap it in, refreshing the list in case something changed.
  useEffect(() => {
    let fresh = false
    let shown = false
    api.conversation(id, false).then((x) => { if (!fresh) { shown = true; setC(x); setError('') } }).catch(() => {})
    api.conversation(id, true)
      .then((x) => { fresh = true; setC(x); setError(''); onChanged() })
      .catch((e: ApiError) => { fresh = true; if (!shown) setError(e.message) })
  }, [id, onChanged])

  useEffect(() => { if (listActs) load(false) }, [listActs, load])

  const drafting = c?.draft?.status === 'drafting'
  useEffect(() => {
    const t = setInterval(() => load(false), drafting ? 2500 : 20000)
    return () => clearInterval(t)
  }, [load, drafting])

  async function act(action: ConvoAction) {
    try {
      await api.convoState([id], action)
      load(false)
      onChanged()
    } catch { /* the list shows the real state on its next refresh */ }
  }

  const count = c?.messages.length ?? 0
  useEffect(() => { bottom.current?.scrollIntoView({ block: 'end' }) }, [count])

  if (error && !c) return <p className="error" role="alert">{error}</p>
  if (!c) return <p className="muted convo-loading">Opening…</p>
  const r = c.reservation

  return (
    <article className="convo">
      <div className="convo-top-bar">
      <header className="convo-head">
        <button className="link-btn convo-back" onClick={() => navigate('/guests')} aria-label="Back to inbox">
          <ArrowLeft size={18} aria-hidden="true" />
        </button>
        <Avatar name={r.guest_name} photo={r.photo} />
        <div className="draft-who">
          <strong className="ibx-name">{r.guest_name}{c.early_ok && <span className="ibx-early"><Lightbulb size={13} aria-hidden="true" /> Early check-in possible</span>}</strong>
          <span className="muted small">{r.kind === 'inquiry' && <span className="tag-ask">Asking, not booked yet</span>}{r.property_name}{r.arrival ? `, ${stayDates(r.arrival, r.departure)}` : ''}</span>
          {r.phone && <span className="small convo-phone"><a href={`tel:${r.phone}`}>{r.phone}</a> <a className="btn btn-small" href={`sms:${r.phone}`}><MessageCircle size={14} aria-hidden="true" /> Text</a></span>}
        </div>
        <ChannelTag platform={r.platform} />
      </header>
      <div className="convo-head-acts">
          {c.needs_reply && (
            <button className="btn btn-small" onClick={() => act('replied')} title="Mark as already replied">
              <CheckCheck size={15} aria-hidden="true" /> <span>Mark replied</span>
            </button>
          )}
          {c.archived
            ? <button className="btn btn-small" onClick={() => act('unarchive')} title="Move to inbox"><ArchiveRestore size={15} aria-hidden="true" /> <span>Move to inbox</span></button>
            : <button className="btn btn-small" onClick={() => act('archive')} title="Archive"><Archive size={15} aria-hidden="true" /> <span>Archive</span></button>}
      </div>
      {r.platform === 'website' && r.status === 'request to book' && <ConfirmBooking id={r.id} onDone={() => { load(false); onChanged() }} />}
      {r.platform === 'website' && (r.status === 'confirmed' || r.status === 'request to book') && <CancelBooking id={r.id} onDone={() => { load(false); onChanged() }} />}
      {c.scheduled && <SchedStrip s={c.scheduled} reservationId={r.id} onInsert={setInserted} onDone={() => { load(false); onChanged() }} />}
      </div>

      <div className="convo-messages">
        {c.messages.map((m, i) => (
          <div key={m.id} className={`msg ${m.role === 'guest' ? 'msg-guest' : 'msg-you'}`}>
            {m.images?.map((src) => (
              <a key={src} href={src} target="_blank" rel="noreferrer" className={`msg-photo ${m.role === 'guest' ? 'msg-photo-guest' : 'msg-photo-you'}`}>
                <img src={src} alt={m.role === 'guest' ? 'Photo from the guest' : 'Photo you sent'} loading="lazy" />
              </a>
            ))}
            {!(m.images?.length && m.body === '📷 Photo') && (
              <p className={`bubble ${m.role === 'guest' ? 'bubble-guest' : 'bubble-you'}`}>{m.body}</p>
            )}
            <span className="msg-time">
              {m.role === 'host' ? 'You, ' : ''}{messageTime(m.at)}
              {c.needs_reply && i === c.messages.length - 1 && <span className="tag-wait msg-tag">Needs reply</span>}
            </span>
          </div>
        ))}
        <div ref={bottom} />
      </div>

      <ReplyBox key={id} convo={c} claudeReady={claudeReady} inserted={inserted} onChange={(x) => { setC(x); onChanged() }} reload={() => { load(false); onChanged() }} />
    </article>
  )
}

/** Cancel a website stay from here: the guest gets everything back, and Hospitable cancels it too.
 *  (Cancelling in Hospitable alone wouldn't refund anyone.) Asks once before doing it. */
function CancelBooking({ id, onDone }: { id: string; onDone: () => void }) {
  const [asking, setAsking] = useState(false)
  const [busy, setBusy] = useState(false)
  const [msg, setMsg] = useState('')
  async function go() {
    setBusy(true); setMsg('')
    try {
      const x = await api.cancelSiteBooking(id)
      setMsg(x.refunded_cents ? `Cancelled. $${(x.refunded_cents / 100).toFixed(2)} refunded to the guest.` : 'Cancelled. Nothing had been charged.')
      setAsking(false)
      onDone()
    } catch (e) {
      setMsg(e instanceof ApiError ? e.message : 'Couldn’t cancel. Try again.')
    } finally { setBusy(false) }
  }
  return (
    <div className="sched-strip">
      {!asking && <button className="btn btn-small" onClick={() => setAsking(true)}><X size={15} aria-hidden="true" /> <span>Cancel and refund in full</span></button>}
      {asking && <>
        <span className="small">Cancel this stay and refund the guest everything they paid? This can’t be undone.</span>
        <button className="btn btn-small" onClick={go} disabled={busy} aria-busy={busy}><span>{busy ? 'Cancelling…' : 'Yes, cancel and refund'}</span></button>
        <button className="btn btn-small" onClick={() => setAsking(false)} disabled={busy}><span>Keep it</span></button>
      </>}
      {msg && <p className="small" role="status">{msg}</p>}
    </div>
  )
}

/** A request to book from the website (no card payment): your yes makes it a Hospitable reservation, door code and all. */
function ConfirmBooking({ id, onDone }: { id: string; onDone: () => void }) {
  const [busy, setBusy] = useState(false)
  const [msg, setMsg] = useState('')
  async function go() {
    setBusy(true); setMsg('')
    try {
      const x = await api.confirmSiteBooking(id)
      setMsg(x.blocked === 'reserved' ? '' : x.blocked === 'ok'
        ? 'Confirmed, but Hospitable wouldn’t take the reservation. The nights are blocked; add it in Hospitable for a door code.'
        : `Confirmed, but not in Hospitable: ${x.blocked}`)
      onDone()
    } catch (e) {
      setMsg(e instanceof ApiError ? e.message : 'Couldn’t confirm. Try again.')
    } finally { setBusy(false) }
  }
  return (
    <div className="sched-strip">
      <span className="small">Asked to book on your website. Nothing was charged.</span>
      <button className="btn btn-small" onClick={go} disabled={busy} aria-busy={busy}>
        <Check size={15} aria-hidden="true" /> <span>{busy ? 'Adding to Hospitable…' : 'Confirm booking'}</span>
      </button>
      {msg && <p className="error small" role="alert">{msg}</p>}
    </div>
  )
}

/** "Send on Airbnb" when we know the site, so it's clear where the message goes. */
function sendLabel(platform: string) {
  if (platform === 'website') return 'Send to their page'
  const ch = channelOf(platform)
  return ch === 'airbnb' || ch === 'vrbo' ? `Send on ${platformName(platform)}` : 'Send'
}

const ADJUSTS = [
  { key: 'shorter', label: 'Shorter' },
  { key: 'warmer', label: 'Warmer' },
  { key: 'detail', label: 'More detail' },
]

function ReplyBox({ convo, claudeReady, inserted, onChange, reload }: {
  convo: Conversation; claudeReady: boolean; inserted: Inserted | null; onChange: (c: Conversation) => void; reload: () => void
}) {
  const d = convo.draft
  const id = convo.reservation.id
  const [text, setText] = useState(d?.status === 'ready' ? d.draft_text : '')
  const [edited, setEdited] = useState(false)
  const [busy, setBusy] = useState<'' | 'send' | 'suggest' | 'improve'>('')
  const [msg, setMsg] = useState('')
  const [before, setBefore] = useState<string | null>(null)  // what you had before Rewrite, for Undo
  const area = useRef<HTMLTextAreaElement>(null)
  const [attached, setAttached] = useState<Inserted | null>(null)  // a lined-up message you put in the box
  const [dropped, setDropped] = useState<{ text: string; attached: Inserted | null } | null>(null)  // what Cancel cleared, to bring back
  const lastIsGuest = convo.messages.length > 0 && convo.messages[convo.messages.length - 1].role === 'guest'

  // "Offer it": put the filled-in message in the box, ready to edit.
  useEffect(() => {
    if (!inserted) return
    setText(inserted.text); setEdited(true); setBefore(null); setMsg(''); setAttached(inserted)
    setTimeout(() => area.current?.focus(), 0)
  }, [inserted])

  // A new suggestion arrived: show it, unless you're in the middle of typing.
  useEffect(() => {
    if (d?.status === 'ready' && !edited) setText(d.draft_text)
  }, [d?.status, d?.draft_text, edited])

  useEffect(() => {
    const el = area.current
    if (el) { el.style.height = 'auto'; el.style.height = `${Math.min(el.scrollHeight + 2, 320)}px` }
  }, [text])

  const drafting = d?.status === 'drafting' || busy === 'suggest' || busy === 'improve'
  const isSuggestion = d?.status === 'ready' && !edited && text === d.draft_text
  const needsFill = /\[ADD:/i.test(text)

  // Cancel: clear the box (and any offer you put in it). It stays empty until you type or ask for a suggestion.
  function cancel() {
    setDropped({ text, attached })
    setText(''); setEdited(true); setBefore(null); setMsg(''); setAttached(null)
  }

  function bringBack() {
    if (!dropped) return
    setText(dropped.text); setAttached(dropped.attached); setDropped(null)
    setTimeout(() => area.current?.focus(), 0)
  }

  async function send() {
    setBusy('send')
    setMsg('')
    try {
      const sent = text
      onChange(await api.reply(id, sent))
      if (attached) {
        await api.schedHandled(attached.item, id, 'sent', sent).catch(() => {})
        setAttached(null)
        reload()
      }
      setText('')
      setEdited(false)
      setBefore(null)
    } catch (e) {
      setMsg((e as ApiError).message)
    }
    setBusy('')
  }

  async function suggest(adjust = '') {
    setBusy('suggest')
    setMsg('')
    // Something is typed: make that better, never throw it away.
    if (text.trim()) {
      setBusy('improve')
      try {
        const r = await api.improve(id, text, adjust)
        setBefore(text)
        setText(r.text)
        setEdited(true)
      } catch (e) {
        setMsg((e as ApiError).message)
      }
      setBusy('')
      return
    }
    try {
      if (d && (d.status === 'ready' || d.status === 'error')) await api.rewrite(d.id, adjust)
      else await api.suggest(id)
      setEdited(false)
      setTimeout(reload, 600)
    } catch (e) {
      setMsg((e as ApiError).message)
    }
    setTimeout(() => setBusy(''), 1200)
  }

  return (
    <div className="reply-box">
      {drafting ? (
        <p className="writing">{busy === 'improve' ? 'Making your message better…' : 'Writing a reply in your voice…'}</p>
      ) : (
        <>
          {attached && <span className="reply-label"><DoorOpen size={15} aria-hidden="true" /> {attached.item.early_checkin ? 'Early check-in offer' : attached.item.name}, filled in for this guest. Edit it or send as is.</span>}
          {attached?.notes && <p className="fill-in">{attached.notes}</p>}
          {isSuggestion && <span className="reply-label"><Sparkles size={15} aria-hidden="true" /> Suggested reply in your voice. Edit it or send as is.</span>}
          {d?.status === 'error' && <p className="error">{d.error}</p>}
          <textarea
            ref={area}
            className={isSuggestion ? 'is-suggestion' : ''}
            value={text}
            onChange={(e) => { setText(e.target.value); setEdited(true); setMsg(''); setBefore(null); setDropped(null); if (!e.target.value.trim()) setAttached(null) }}
            placeholder={`Write to ${convo.reservation.guest_name.split(' ')[0] || 'the guest'}…`}
            aria-label={`Reply to ${convo.reservation.guest_name}`}
            rows={3}
          />
        </>
      )}
      {needsFill && !drafting && <p className="fill-in">Fill in the part in [brackets] before sending.</p>}
      {msg && <p className="error" role="alert"><CircleAlert size={16} aria-hidden="true" /> {msg}</p>}

      <div className="draft-actions">
        <button className="btn btn-send" disabled={!!busy || drafting || !text.trim() || needsFill} onClick={send}>
          <Send size={18} aria-hidden="true" /> {busy === 'send' ? 'Sending…' : sendLabel(convo.reservation.platform)}
        </button>
        {claudeReady && (lastIsGuest || text.trim()) && (
          <div className="adjusts" role="group" aria-label="Suggested reply">
            <button className="btn btn-small" disabled={!!busy || drafting} onClick={() => suggest('')}>
              {text.trim() ? <><RefreshCw size={15} aria-hidden="true" /> Rewrite</> : <><Sparkles size={15} aria-hidden="true" /> Suggest a reply</>}
            </button>
            {before !== null && (
              <button className="btn btn-small" disabled={!!busy} onClick={() => { setText(before); setBefore(null) }}>
                <Undo2 size={15} aria-hidden="true" /> Undo
              </button>
            )}
            {text.trim() && ADJUSTS.map((a) => (
              <button key={a.key} className="btn btn-small" disabled={!!busy || drafting} onClick={() => suggest(a.key)}>{a.label}</button>
            ))}
          </div>
        )}
        {((d && (d.status === 'ready' || d.status === 'error')) || text.trim() || dropped) && (
          <span className="draft-actions-end">
            {d && (d.status === 'ready' || d.status === 'error') && (
              <button className="link-btn" disabled={!!busy} onClick={() => api.skip(d.id).then(reload)}>No reply needed</button>
            )}
            {dropped && !text.trim() && (
              <span className="muted small" role="status">Draft cleared. <button className="link-btn" onClick={bringBack}>Bring it back</button></span>
            )}
            {text.trim() && (
              <button className="btn btn-small" disabled={!!busy || drafting} onClick={cancel}><X size={15} aria-hidden="true" /> Cancel</button>
            )}
          </span>
        )}
      </div>
    </div>
  )
}

// ---------- setup and status ----------

function SetupSteps({ info }: { info: GuestsInfo }) {
  const steps = [
    { done: info.hospitable_connected, label: 'Connect Hospitable', note: 'So Savannah can read guest messages' },
    { done: info.claude_connected, label: 'Add your Claude key', note: 'So Savannah can write drafts' },
  ]
  return (
    <section className="setup-steps">
      <h2>Two steps to get started</h2>
      <ol>
        {steps.map((s) => (
          <li key={s.label} className={s.done ? 'is-done' : ''}>
            <span className="tick">{s.done ? <Check size={18} strokeWidth={2.5} aria-hidden="true" /> : null}</span>
            <span>
              <strong>{s.label}</strong>
              <span className="muted small">{s.done ? 'Done' : s.note}</span>
            </span>
          </li>
        ))}
      </ol>
      <Link to="/settings" className="btn btn-gold">Open Settings</Link>
    </section>
  )
}

function StatusStrip({ info, onChange }: { info: GuestsInfo; onChange: () => void }) {
  const imp = info.import
  const pct = imp.total ? Math.round((imp.done / imp.total) * 100) : 0
  const [checkingNow, setCheckingNow] = useState(false)
  async function act(fn: () => Promise<unknown>) {
    await fn().catch(() => {})
    setTimeout(onChange, 300)
  }
  async function checkNow() {
    setCheckingNow(true)
    await api.checkNow().catch(() => {})
    setCheckingNow(false)
    onChange()
  }
  const when = info.checking || checkingNow ? 'Checking Hospitable…' : `Checked ${timeAgo(info.last_check_at)}.`
  return (
    <section className="status-strip ibx-status" aria-label="How Savannah is working">
      <span className="mode-pill">Suggest mode: you approve every reply</span>
      {imp.running ? (
        <div className="learning">
          <div className="learning-row">
            <Sparkles size={18} aria-hidden="true" />
            <span>Learning from your past conversations</span>
            <span className="muted">{imp.done} of {imp.total || '…'}</span>
          </div>
          <div className="meter"><span style={{ width: `${pct}%` }} /></div>
        </div>
      ) : (
        <>
          <span className={info.last_error ? 'ibx-bad' : ''} role="status">
            {info.last_error ? <><CircleAlert size={15} aria-hidden="true" /> {info.last_error}</> : when}{' '}
            <button type="button" onClick={checkNow} disabled={info.checking || checkingNow}>Check now</button>
          </span>
          <span>
            Learned from {info.memory.conversations} conversations.{' '}
            <button type="button" onClick={() => act(api.learn)}>Learn again</button>
          </span>
          {imp.error && <span className="ibx-bad"><CircleAlert size={15} aria-hidden="true" /> {imp.error}</span>}
        </>
      )}
    </section>
  )
}

/** Guest's profile photo from Airbnb/VRBO, or their first letter if there's none (or it won't load). */
function Avatar({ name, photo }: { name: string; photo?: string }) {
  const [broken, setBroken] = useState(false)
  if (photo && !broken) {
    return <img className="avatar avatar-photo" src={photo} alt="" aria-hidden="true" loading="lazy" referrerPolicy="no-referrer" onError={() => setBroken(true)} />
  }
  return <span className="avatar" aria-hidden="true">{name.slice(0, 1).toUpperCase()}</span>
}
