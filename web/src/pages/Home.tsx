import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { ChevronRight } from 'lucide-react'
import { api, timeAgo, type BooksSummary, type CalendarData, type GuestsInfo } from '../api'
import Horizon from '../components/Horizon'
import BuildProgress from '../components/BuildProgress'

function greeting(date: Date) {
  const h = date.getHours()
  if (h < 5) return 'Good evening'
  if (h < 12) return 'Good morning'
  if (h < 18) return 'Good afternoon'
  return 'Good evening'
}

const home = (p: string) => p.split('|')[0].trim()

type Need = { key: string; to: string; what: string; when: string }

// Today: a greeting, the short list of things that need you, and one line per area.
export default function Home({ name }: { name: string }) {
  const now = new Date()
  const [guests, setGuests] = useState<GuestsInfo | null>(null)
  const [books, setBooks] = useState<BooksSummary | null>(null)
  const [cal, setCal] = useState<CalendarData | null>(null)
  useEffect(() => {
    const load = () => {
      api.guests().then(setGuests).catch(() => {})
      api.books().then(setBooks).catch(() => {})
    }
    load()
    api.calendar().then(setCal).catch(() => {})
    const t = setInterval(load, 30000)
    return () => clearInterval(t)
  }, [])

  const waiting = guests?.waiting ?? []
  const review = books?.review_count ?? 0
  const guestsReady = !!guests && guests.hospitable_connected && guests.claude_connected
  const badBanks = books?.banks.filter((b) => b.error) ?? []

  const needs: Need[] = [
    ...waiting.map((d) => ({
      key: `g${d.id}`,
      to: `/guests/${d.reservation_id}`,
      what: `${d.guest_name}${d.property_name ? ` at ${home(d.property_name)}` : ''} is waiting for a reply`,
      when: timeAgo(d.created_at),
    })),
    ...(review > 0
      ? [{ key: 'review', to: '/books', what: `${review} bank ${review === 1 ? 'transaction is' : 'transactions are'} waiting for a category`, when: 'Books' }]
      : []),
    ...badBanks.map((b) => ({ key: `b${b.id}`, to: '/books', what: `${b.name} ••${b.mask} needs reconnecting`, when: 'Books' })),
  ]

  const today = now.toLocaleDateString('en-CA')
  const next = cal?.stays
    .filter((s) => s.arrival >= today && s.status !== 'cancelled')
    .sort((a, b) => a.arrival.localeCompare(b.arrival))[0]
  const nextNote = next
    ? `${home(next.property_name)}, ${new Date(next.arrival + 'T12:00:00').toLocaleDateString(undefined, { weekday: 'short', month: 'short', day: 'numeric' })}`
    : cal ? 'None booked' : ' '

  const guestNote = !guests ? ' '
    : !guestsReady ? 'Connect in Settings to start'
    : waiting.length === 0 ? 'All guests answered'
    : `${waiting.length} need${waiting.length === 1 ? 's' : ''} a reply`
  const booksNote = !books ? ' '
    : books.banks.length === 0 ? 'Connect Chase to start'
    : review > 0 ? `${review} to review`
    : 'Everything is sorted'

  const dateLine = now.toLocaleDateString(undefined, { weekday: 'long', month: 'long', day: 'numeric' })

  return (
    <div className="home">
      <header className="home-head">
        <Horizon now={now} />
        <div className="home-hello">
          <h1 className="display">{greeting(now)}, {name}</h1>
          <p className="muted">{dateLine}</p>
        </div>
      </header>

      <section className="today-sec" aria-labelledby="needs-h">
        <h2 id="needs-h">Needs you</h2>
        {guests && books && needs.length === 0 ? (
          <p className="today-clear">Nothing needs you right now.</p>
        ) : (
          <ul className="list-box">
            {needs.map((n) => (
              <li key={n.key}>
                <Link to={n.to} className="need-row">
                  <span className="need-dot" aria-hidden="true" />
                  <span className="need-what">{n.what}</span>
                  <span className="need-when">{n.when}</span>
                  <ChevronRight size={16} aria-hidden="true" className="need-go" />
                </Link>
              </li>
            ))}
          </ul>
        )}
      </section>

      <section className="today-sec" aria-labelledby="glance-h">
        <h2 id="glance-h">At a glance</h2>
        <ul className="list-box">
          <li><Link to="/guests" className="glance-row"><span>Guest inbox</span><span className={waiting.length > 0 ? 'status-wait' : 'glance-note'}>{guestNote}</span></Link></li>
          <li><Link to="/books" className="glance-row"><span>Books</span><span className={review > 0 ? 'status-wait' : 'glance-note'}>{booksNote}</span></Link></li>
          <li><Link to="/calendar" className="glance-row"><span>Next arrival</span><span className="glance-note">{nextNote}</span></Link></li>
        </ul>
      </section>

      <BuildProgress done={3} />
    </div>
  )
}
