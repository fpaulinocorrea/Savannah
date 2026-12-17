import { createContext, useCallback, useContext, useEffect, useState } from 'react'
import { Link, NavLink, Navigate, Route, Routes, useLocation, useSearchParams } from 'react-router-dom'
import {
  CalendarDays, ChartPie, Crosshair, Gauge, LayoutGrid, List, Newspaper, NotebookPen, RefreshCw, Scale, ScrollText, Settings as SettingsIcon, ArrowLeftRight, TrendingDown,
} from 'lucide-react'
import { ApiError } from '../api'
import { cv, type CvStatus } from './cvApi'
import ConvictionMark from './ConvictionMark'
import Dashboard from './Dashboard'
import Holdings from './Holdings'
import Holding from './Holding'
import Analytics from './Analytics'
import Calendar from './Calendar'
import Transactions from './Transactions'
import Goal from './Goal'
import Targets from './Targets'
import Dip from './Dip'
import Decisions from './Decisions'
import Principles from './Principles'
import News from './News'
import CvSettingsPage from './CvSettings'
import Stock, { StockSearch } from './Stock'
import './conviction.css'

type Ctx = { status: CvStatus; account: string; refresh: () => void }
const CvContext = createContext<Ctx | null>(null)
export function useCv() {
  const c = useContext(CvContext)
  if (!c) throw new Error('outside Conviction')
  return c
}

const links = [
  { to: '/conviction', label: 'Dashboard', icon: Gauge, end: true },
  { to: '/conviction/holdings', label: 'Holdings', icon: List, end: false },
  { to: '/conviction/analytics', label: 'Analytics', icon: ChartPie, end: false },
  { to: '/conviction/calendar', label: 'Dividend calendar', short: 'Calendar', icon: CalendarDays, end: false },
  { to: '/conviction/transactions', label: 'Transactions', icon: ArrowLeftRight, end: false },
  { to: '/conviction/goal', label: 'My goal', short: 'Goal', icon: Crosshair, end: false },
  { to: '/conviction/rebalance', label: 'Rebalancing', short: 'Rebalance', icon: Scale, end: false },
  { to: '/conviction/dip', label: 'Find the dip', short: 'Dip', icon: TrendingDown, end: false },
  { to: '/conviction/news', label: 'News', icon: Newspaper, end: false },
  { to: '/conviction/decisions', label: 'Decisions', icon: NotebookPen, end: false, badge: true },
  { to: '/conviction/principles', label: 'Principles', icon: ScrollText, end: false },
]

function ago(iso: string | null) {
  if (!iso) return 'not yet'
  const m = Math.round((Date.now() - new Date(iso).getTime()) / 60000)
  if (m < 1) return 'just now'
  if (m < 60) return `${m} min ago`
  const h = Math.round(m / 60)
  return h < 24 ? `${h} h ago` : new Date(iso).toLocaleDateString(undefined, { month: 'short', day: 'numeric' })
}

export default function ConvictionApp() {
  const [status, setStatus] = useState<CvStatus | null>(null)
  const [error, setError] = useState('')
  const [params, setParams] = useSearchParams()
  const { search } = useLocation()
  const account = params.get('account') || ''

  const refresh = useCallback(() => {
    cv.status().then((s) => { setStatus(s); setError('') }).catch((e: ApiError) => setError(e.message))
  }, [])
  useEffect(refresh, [refresh])

  // While a sync runs, look again every few seconds; when it ends, every screen reloads.
  const [tick, setTick] = useState(0)
  useEffect(() => {
    if (!status?.syncing) return
    const t = setTimeout(() => cv.status().then((s) => { setStatus(s); if (!s.syncing) setTick((n) => n + 1) }).catch(() => {}), 3000)
    return () => clearTimeout(t)
  }, [status])

  const lastSync = status?.links.map((l) => l.last_sync_at).filter(Boolean).sort().pop() ?? null
  const accounts = status?.accounts.filter((a) => !a.hidden) ?? []
  const keep = account ? `?account=${encodeURIComponent(account)}` : ''

  return (
    <div className="shell cv">
      <header className="topbar">
        <Link to="/apps" className="topbar-apps" aria-label="All apps" title="All apps">
          <LayoutGrid size={18} strokeWidth={1.8} aria-hidden="true" />
        </Link>
        <ConvictionMark size={26} />
        <span className="topbar-name">Conviction</span>
        {status && <StockSearch />}
        {status && (accounts.length > 0 || status.has_assets) && (
          <div className="cv-top-tools">
            <label className="cv-picker">
              <span className="sr-only">Portfolio</span>
              <select value={account} onChange={(e) => { const p = new URLSearchParams(params); if (e.target.value) p.set('account', e.target.value); else p.delete('account'); setParams(p) }}>
                <option value="">All accounts</option>
                {accounts.map((a) => <option key={a.id} value={a.id}>{a.institution ? `${a.institution} ` : ''}{a.name}{a.mask ? ` (${a.mask})` : ''}</option>)}
                {status.has_assets && <option value="manual">Your own assets</option>}
              </select>
            </label>
            <span className="cv-sync-when muted small">{status.syncing ? 'Syncing…' : `Synced ${ago(lastSync)}`}</span>
            <button className="btn btn-small" aria-label="Sync now" disabled={status.syncing} onClick={() => cv.sync().then(refresh).catch(() => {})}>
              <RefreshCw size={16} aria-hidden="true" className={status.syncing ? 'cv-spin' : ''} /> <span className="cv-sync-label">Sync now</span>
            </button>
          </div>
        )}
      </header>
      <nav className="nav" aria-label="Conviction">
        <ul>
          {links.map(({ to, label, short, icon: Icon, end, badge }) => (
            <li key={to}>
              <NavLink to={to + keep} end={end} className="nav-link" title={label}>
                <Icon size={18} strokeWidth={1.8} aria-hidden="true" />
                <span className="nav-long">{label}</span><span className="nav-short">{short ?? label}</span>
                {badge && !!status?.decisions_overdue && <span className="cv-nav-badge" aria-label={`${status.decisions_overdue} trades need a decision`}>{status.decisions_overdue}</span>}
              </NavLink>
            </li>
          ))}
          <li className="nav-sep" aria-hidden="true" />
          <li>
            <NavLink to={'/conviction/settings' + keep} className="nav-link">
              <SettingsIcon size={18} strokeWidth={1.8} aria-hidden="true" />
              <span className="nav-long">Settings</span><span className="nav-short">Settings</span>
            </NavLink>
          </li>
        </ul>
      </nav>
      <main className="page">
        {error ? (
          <div className="cv-panel cv-state" role="alert">
            <b>Conviction couldn’t load.</b>
            <p className="muted">{error}</p>
            <button className="btn btn-small" onClick={refresh}>Try again</button>
          </div>
        ) : !status ? (
          <div className="cv-skeleton" aria-busy="true"><span /><span /><span /></div>
        ) : (
          <CvContext.Provider value={{ status, account, refresh }}>
            {status.last_error && <p className="cv-banner" role="alert">{status.last_error} <Link to={'/conviction/settings' + search}>Open Settings</Link></p>}
            <Routes>
              <Route index element={<Dashboard key={tick + account} />} />
              <Route path="holdings" element={<Holdings key={tick + account} />} />
              <Route path="holdings/:id" element={<Holding key={tick + account} />} />
              <Route path="analytics" element={<Analytics key={tick + account} />} />
              <Route path="calendar" element={<Calendar key={tick + account} />} />
              <Route path="transactions" element={<Transactions key={tick + account} />} />
              <Route path="goal" element={<Goal key={tick + account} />} />
              <Route path="rebalance" element={<Targets key={tick + account} />} />
              <Route path="dip" element={<Dip key={tick + account} />} />
              <Route path="stock/:ticker" element={<Stock />} />
              <Route path="news" element={<News />} />
              <Route path="decisions" element={<Decisions key={tick} />} />
              <Route path="principles" element={<Principles />} />
              <Route path="settings" element={<CvSettingsPage />} />
              <Route path="*" element={<Navigate to="/conviction" replace />} />
            </Routes>
          </CvContext.Provider>
        )}
      </main>
    </div>
  )
}
