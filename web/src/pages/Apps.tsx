import { useEffect, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { api, type BooksSummary, type GuestsInfo } from '../api'
import Logo from '../components/Logo'
import ConvictionMark from '../conviction/ConvictionMark'
import { cv, pct, tone, usd, type CvStatus, type Totals } from '../conviction/cvApi'
import '../conviction/conviction.css'

function greeting() {
  const h = new Date().getHours()
  return h < 5 ? 'Good night' : h < 12 ? 'Good morning' : h < 18 ? 'Good afternoon' : 'Good evening'
}

// Right after signing in: pick an app. Each door shows its own live pulse.
export default function Apps({ name }: { name: string }) {
  const navigate = useNavigate()
  const [guests, setGuests] = useState<GuestsInfo | null>(null)
  const [books, setBooks] = useState<BooksSummary | null>(null)
  const [cvs, setCvs] = useState<CvStatus | null>(null)
  const [totals, setTotals] = useState<Totals | null>(null)
  useEffect(() => {
    api.guests().then(setGuests).catch(() => {})
    api.books().then(setBooks).catch(() => {})
    cv.status().then((s) => {
      setCvs(s)
      if (s.links.length || s.has_assets) cv.holdings('').then((h) => setTotals(h.totals)).catch(() => {})
    }).catch(() => {})
  }, [])

  // S opens Savannah, C opens Conviction (when no field has focus).
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.metaKey || e.ctrlKey || e.altKey || (e.target as HTMLElement).closest('input, textarea, select')) return
      if (e.key === 's' || e.key === 'S') navigate('/')
      if (e.key === 'c' || e.key === 'C') navigate('/conviction')
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [navigate])

  const waiting = guests?.waiting.length ?? 0
  const review = books?.review_count ?? 0
  const connected = cvs ? cvs.links.length > 0 || cvs.has_assets : null

  return (
    <main className="chooser">
      <header className="chooser-head">
        <p className="muted">{greeting()}{name ? `, ${name}` : ''}.</p>
        <h1 className="display">Where to?</h1>
      </header>

      <div className="chooser-doors">
        <Link to="/" className="door door-savannah" aria-keyshortcuts="S">
          <div className="door-id">
            <Logo size={56} />
            <div><b>Savannah</b><span>Rentals: guests, calendar, books</span></div>
          </div>
          <dl className="door-pulse">
            <div>
              <dt>Guest inbox</dt>
              <dd>{!guests ? <span className="door-wait" /> : !guests.hospitable_connected ? <span className="muted">Connect in Settings</span>
                : waiting > 0 ? <span className="status-wait">{waiting} need{waiting === 1 ? 's' : ''} a reply</span> : 'All answered'}</dd>
            </div>
            <div>
              <dt>Books</dt>
              <dd>{!books ? <span className="door-wait" /> : books.banks.length === 0 ? <span className="muted">Connect Chase</span>
                : review > 0 ? <span className="status-wait">{review} to review</span> : 'Everything is sorted'}</dd>
            </div>
          </dl>
          <span className="door-go">Open Savannah <kbd>S</kbd></span>
        </Link>

        <Link to="/conviction" className="door door-conviction" aria-keyshortcuts="C">
          <div className="door-id">
            <ConvictionMark size={56} />
            <div><b>Conviction</b><span>Investments: Schwab, Coinbase</span></div>
          </div>
          {connected === false ? (
            <p className="door-note">Nothing connected yet. Bring Schwab and Coinbase in through Plaid.</p>
          ) : (
            <dl className="door-pulse">
              <div>
                <dt>Portfolio</dt>
                <dd className="door-big">{totals ? usd(totals.value_cents) : <span className="door-wait" />}</dd>
              </div>
              <div>
                <dt>Total profit</dt>
                <dd className={totals ? tone(totals.profit_cents) : ''}>{totals ? `${usd(totals.profit_cents, { sign: true })} (${pct(totals.profit_pct, true)})` : <span className="door-wait" />}</dd>
              </div>
              <div>
                <dt>Passive income</dt>
                <dd>{totals ? `${usd(totals.annual_income_cents)} a year` : <span className="door-wait" />}</dd>
              </div>
            </dl>
          )}
          <span className="door-go">{connected === false ? 'Set up Conviction' : 'Open Conviction'} <kbd>C</kbd></span>
        </Link>
      </div>
    </main>
  )
}
