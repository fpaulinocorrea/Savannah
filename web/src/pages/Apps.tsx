import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { Plus, TrendingUp } from 'lucide-react'
import { api, type BooksSummary, type GuestsInfo } from '../api'
import Logo from '../components/Logo'

// Your apps: the launcher. Savannah today; more apps share this sign-in later.
export default function Apps() {
  const [guests, setGuests] = useState<GuestsInfo | null>(null)
  const [books, setBooks] = useState<BooksSummary | null>(null)
  useEffect(() => {
    api.guests().then(setGuests).catch(() => {})
    api.books().then(setBooks).catch(() => {})
  }, [])

  const waiting = guests?.waiting.length ?? 0
  const review = books?.review_count ?? 0
  const inbox = !guests
    ? null
    : !guests.hospitable_connected || !guests.claude_connected
      ? <span className="muted">Connect in Settings</span>
      : waiting > 0
        ? <span className="status-wait">{waiting} need{waiting === 1 ? 's' : ''} a reply</span>
        : <span className="muted">All answered</span>
  const ledger = !books
    ? null
    : books.banks.length === 0
      ? <span className="muted">Connect Chase</span>
      : review > 0
        ? <span className="status-wait">{review} to review</span>
        : <span className="muted">Everything is sorted</span>

  return (
    <div className="apps">
      <header className="apps-head">
        <h1 className="display">Your apps</h1>
        <p className="muted">One sign-in for every app.</p>
      </header>

      <div className="apps-grid">
        <Link to="/" className="app-card">
          <div className="app-card-head">
            <Logo size={44} />
            <div><b>Savannah</b><span>Rentals: guests, calendar, books</span></div>
          </div>
          <div className="app-rows">
            <div><span>Guest inbox</span>{inbox}</div>
            <div><span>Books</span>{ledger}</div>
          </div>
          <span className="app-open">Open Savannah</span>
        </Link>

        <div className="app-card">
          <div className="app-card-head">
            <span className="app-icon app-icon-invest"><TrendingUp size={22} strokeWidth={1.8} aria-hidden="true" /></span>
            <div><b>Investments</b><span>Portfolio, dividends, net worth</span></div>
          </div>
          <p className="muted small">Next app in the plan. Same sign-in, its own blue.</p>
          <span className="app-tag">In planning</span>
        </div>

        <div className="app-card app-slot">
          <span className="app-icon app-icon-add"><Plus size={20} strokeWidth={1.8} aria-hidden="true" /></span>
          <b>Room for the next one</b>
          <p className="muted small">A new app brings one colour and one icon. Everything else is shared.</p>
        </div>
      </div>
    </div>
  )
}
