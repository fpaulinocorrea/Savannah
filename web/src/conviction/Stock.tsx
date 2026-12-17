import { useEffect, useId, useRef, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { ArrowRight, Eye, EyeOff, Search } from 'lucide-react'
import { ApiError } from '../api'
import { cv, pct, tone, type SearchHit, type StockProfile } from './cvApi'
import { Bars } from './Charts'
import { HoldingNews } from './News'
import { Failed, Head, Loading, Panel, Stat, useLoad } from './Parts'

type Range = '1m' | '6m' | 'ytd' | '1y' | '5y' | '10y'
const RANGES: { id: Range; label: string }[] = [
  { id: '1m', label: '1M' }, { id: '6m', label: '6M' }, { id: 'ytd', label: 'YTD' }, { id: '1y', label: '1Y' }, { id: '5y', label: '5Y' }, { id: '10y', label: '10Y' },
]
const DAY = 86400000
const t = (d: string) => new Date(d + 'T12:00:00').getTime()
const dateLabel = (d: string | null) => (d ? new Date(d + 'T12:00:00').toLocaleDateString(undefined, { month: 'short', day: 'numeric', year: 'numeric' }) : '—')
const money = (v: number | null | undefined, cur = 'USD') =>
  v == null ? '—' : v.toLocaleString(undefined, { style: 'currency', currency: cur || 'USD', maximumFractionDigits: v >= 1000 ? 0 : 2 })
const big = (v: number | null | undefined, cur = 'USD') =>
  v == null ? '—' : v.toLocaleString(undefined, { style: 'currency', currency: cur || 'USD', notation: 'compact', maximumFractionDigits: 1 })
const num = (v: number | null | undefined, d = 1) => (v == null ? '—' : v.toLocaleString(undefined, { maximumFractionDigits: d }))
const frac = (v: number | null | undefined) => (v == null ? '—' : pct(v * 100))

/** The search box in Conviction's top bar: any stock, ETF, fund or coin Yahoo Finance knows. */
export function StockSearch() {
  const navigate = useNavigate()
  const list = useId()
  const [q, setQ] = useState('')
  const [hits, setHits] = useState<SearchHit[]>([])
  const [open, setOpen] = useState(false)
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')
  const [hot, setHot] = useState(0)
  const box = useRef<HTMLDivElement>(null)
  useEffect(() => {
    const term = q.trim()
    if (!term) { setHits([]); setErr(''); return }
    let live = true
    const timer = setTimeout(() => {
      setBusy(true)
      cv.search(term).then((r) => { if (live) { setHits(r.results); setErr(''); setHot(0) } })
        .catch((e: ApiError) => live && setErr(e.message)).finally(() => live && setBusy(false))
    }, 250)
    return () => { live = false; clearTimeout(timer) }
  }, [q])
  useEffect(() => {
    const close = (e: MouseEvent) => { if (box.current && !box.current.contains(e.target as Node)) setOpen(false) }
    document.addEventListener('mousedown', close)
    return () => document.removeEventListener('mousedown', close)
  }, [])
  const go = (ticker: string) => { setOpen(false); setQ(''); navigate(`/conviction/stock/${encodeURIComponent(ticker)}`) }
  const show = open && q.trim().length > 0
  return (
    <div className="cv-top-search" ref={box}>
      <Search size={16} aria-hidden="true" className="cv-top-search-icon" />
      <input
        className="cv-search" type="search" value={q} placeholder="Search any stock" autoComplete="off"
        role="combobox" aria-expanded={show} aria-controls={list} aria-label="Search any stock, ETF or coin"
        aria-activedescendant={show && hits[hot] ? `${list}-${hot}` : undefined}
        onChange={(e) => { setQ(e.target.value); setOpen(true) }} onFocus={() => setOpen(true)}
        onKeyDown={(e) => {
          if (e.key === 'ArrowDown') { e.preventDefault(); setHot((h) => Math.min(h + 1, hits.length - 1)) }
          else if (e.key === 'ArrowUp') { e.preventDefault(); setHot((h) => Math.max(h - 1, 0)) }
          else if (e.key === 'Escape') setOpen(false)
          else if (e.key === 'Enter') { e.preventDefault(); if (hits[hot]) go(hits[hot].ticker); else if (q.trim()) go(q.trim().toUpperCase()) }
        }}
      />
      {show && (
        <ul className="cv-search-pop" id={list} role="listbox">
          {err ? <li className="cv-search-note error">{err}</li>
            : busy && !hits.length ? <li className="cv-search-note muted">Searching…</li>
            : !hits.length ? <li className="cv-search-note muted">Nothing found. Press Enter to open “{q.trim().toUpperCase()}” as a ticker.</li>
            : hits.map((h, i) => (
              <li key={h.ticker} id={`${list}-${i}`} role="option" aria-selected={i === hot} className={i === hot ? 'is-hot' : ''}
                onMouseEnter={() => setHot(i)} onMouseDown={(e) => { e.preventDefault(); go(h.ticker) }}>
                <b>{h.ticker}</b>
                <span className="cv-search-name">{h.name}</span>
                <span className="muted small">{h.held_id ? 'You own it · ' : h.watch ? 'Watching · ' : ''}{h.kind}{h.exchange ? ` · ${h.exchange}` : ''}</span>
              </li>
            ))}
        </ul>
      )}
    </div>
  )
}

function PriceChart({ d, range }: { d: StockProfile; range: Range }) {
  const id = useId()
  const [hot, setHot] = useState<number | null>(null)
  const end = Date.now()
  const back = { '1m': 31, '6m': 183, '1y': 365, '5y': 5 * 365, '10y': 10 * 365 } as Record<string, number>
  const start = range === 'ytd' ? new Date(new Date().getFullYear(), 0, 1).getTime() : end - back[range] * DAY
  const pts = d.prices.filter((p) => t(p.date) >= start)
  if (pts.length < 2) return <p className="cv-chart-empty muted">No price history for this period.</p>
  const W = 960, H = 300, L = 8, R = 8, T = 12, B = 8
  const ys = pts.map((p) => p.price)
  const hi = Math.max(...ys), lo = Math.min(...ys), span = hi - lo || hi * 0.1 || 1
  const max = hi + span * 0.08, min = Math.max(0, lo - span * 0.1)
  const x = (i: number) => L + (i / (pts.length - 1)) * (W - L - R)
  const y = (v: number) => T + (1 - (v - min) / (max - min || 1)) * (H - T - B)
  const path = pts.map((p, i) => `${i ? 'L' : 'M'}${x(i).toFixed(1)},${y(p.price).toFixed(1)}`).join('')
  const first = pts[0].price, p = pts[hot ?? pts.length - 1]
  const change = (p.price / first - 1) * 100
  return (
    <figure className="cv-chart">
      <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={`${d.ticker} daily closing price`} preserveAspectRatio="none"
        onMouseLeave={() => setHot(null)}
        onMouseMove={(e) => {
          const r = (e.currentTarget as SVGSVGElement).getBoundingClientRect()
          setHot(Math.max(0, Math.min(pts.length - 1, Math.round(((e.clientX - r.left) / r.width) * (pts.length - 1)))))
        }}>
        <defs>
          <linearGradient id={id} x1="0" x2="0" y1="0" y2="1">
            <stop offset="0" stopColor="var(--invest)" stopOpacity="0.18" />
            <stop offset="1" stopColor="var(--invest)" stopOpacity="0" />
          </linearGradient>
        </defs>
        <path d={`${path}L${x(pts.length - 1)},${H - B}L${x(0)},${H - B}Z`} fill={`url(#${id})`} />
        <path d={path} className="cv-line-a" />
        {hot !== null && <line x1={x(hot)} x2={x(hot)} y1="0" y2={H - B} className="cv-cursor" />}
      </svg>
      <div className="cv-ticks cv-ticks-ends" aria-hidden="true"><span>{dateLabel(pts[0].date)}</span><span>{dateLabel(pts[pts.length - 1].date)}</span></div>
      <figcaption className="cv-chart-read">
        <b>{dateLabel(p.date)}</b>
        <span>{money(p.price, d.currency)}</span>
        <span className={tone(change)}>{pct(change, true)} in this period</span>
      </figcaption>
    </figure>
  )
}

function Fig({ label, value, sub }: { label: string; value: string; sub?: string }) {
  if (value === '—' && !sub) return null
  return <div className="cv-stock-fig"><dt>{label}</dt><dd>{value}{sub && <small> {sub}</small>}</dd></div>
}

export default function Stock() {
  const { ticker = '' } = useParams()
  const tk = ticker.toUpperCase()
  const [range, setRange] = useState<Range>('1y')
  const [more, setMore] = useState(false)
  const [watching, setWatching] = useState<boolean | null>(null)
  const [werr, setWerr] = useState('')
  const { data: d, error, reload } = useLoad(() => cv.stock(tk), [tk])
  useEffect(() => { setWatching(null); setMore(false) }, [tk])
  if (error) return <Failed error={error} retry={reload} />
  if (!d) return <Loading rows={5} />
  const watch = watching ?? d.watch
  const cur = d.currency || 'USD'
  const isStock = d.kind === 'Stock', isFund = d.kind === 'ETF' || d.kind === 'Fund'
  const toggle = () => {
    setWerr('')
    ;(watch ? cv.unwatch(tk) : cv.watch(tk)).then(() => setWatching(!watch)).catch((e: ApiError) => setWerr(e.message))
  }
  const fromHigh = d.price && d.high_52w ? (d.price / d.high_52w - 1) * 100 : null
  const divYears = d.dividends_by_year.filter((y) => y.year < new Date().getFullYear()).slice(-10)
  const growth = divYears.length >= 6 ? (Math.pow(divYears[divYears.length - 1].per_share / divYears[divYears.length - 6].per_share, 1 / 5) - 1) * 100 : null
  const years = d.fundamentals.slice(-10)
  const summary = d.summary.length > 420 && !more ? d.summary.slice(0, 400).replace(/\s+\S*$/, '') + '…' : d.summary

  return (
    <div className="cv-page">
      <Head title={d.ticker}>
        <span className="muted">{d.name} · {d.kind}{d.exchange ? ` · ${d.exchange}` : ''}</span>
        {d.held_id && <Link className="btn btn-small" to={`/conviction/holdings/${encodeURIComponent(d.held_id)}`}>Your holding <ArrowRight size={16} aria-hidden="true" /></Link>}
        <button className={watch ? 'btn btn-small' : 'btn btn-small cv-btn-primary'} onClick={toggle} aria-pressed={watch}>
          {watch ? <><EyeOff size={16} aria-hidden="true" /> Stop watching</> : <><Eye size={16} aria-hidden="true" /> Add to watchlist</>}
        </button>
      </Head>
      {werr && <p className="error small" role="alert">{werr}</p>}
      <div className="cv-quote">
        <b>{money(d.price, cur)}</b>
        {d.change_pct !== null && <span className={tone(d.change_pct)}>{pct(d.change_pct, true)} today</span>}
        {d.dividend_yield ? <span className="muted">{pct(d.dividend_yield)} dividend yield{d.dividend_rate ? ` · ${money(d.dividend_rate, cur)} a share a year` : ''}</span> : null}
        {watch && <span className="muted">On your watchlist{(watching ?? d.watch) && d.watch_source === 'buffet' ? ' (added by Buffet)' : ''}: news and yearly numbers are collected for it.</span>}
      </div>

      <div className="cv-stats">
        <Stat label={isFund ? 'Assets' : 'Market cap'} value={big(d.market_cap, cur)} sub={d.sector || d.category || undefined} />
        {isStock && <Stat label="P/E" value={num(d.pe)} sub={d.forward_pe ? `${num(d.forward_pe)} forward` : undefined} />}
        {isFund && <Stat label="Expense ratio" value={d.expense_ratio != null ? pct(d.expense_ratio) : '—'} sub={d.fund_family || undefined} />}
        <Stat label="52-week range" value={`${money(d.low_52w, cur)} – ${money(d.high_52w, cur)}`}
          sub={fromHigh !== null ? `${pct(fromHigh, true)} from the high` : undefined} subTone={tone(fromHigh)} />
        <Stat label="Dividend" value={d.dividend_yield ? pct(d.dividend_yield) : 'None'}
          sub={growth !== null ? `${pct(growth, true)} a year over 5 years` : d.ex_dividend ? `Ex-dividend ${dateLabel(d.ex_dividend)}` : undefined} subTone={tone(growth)} />
      </div>

      <Panel title="Price history" action={
        <div className="cv-chips" role="group" aria-label="Period">
          {RANGES.map((r) => <button key={r.id} className={range === r.id ? 'is-on' : ''} onClick={() => setRange(r.id)}>{r.label}</button>)}
        </div>
      }>
        <PriceChart d={d} range={range} />
      </Panel>

      <div className="cv-grid-2">
        <Panel title="Key figures">
          <dl className="cv-stock-figs">
            <Fig label="EPS (12 months)" value={money(d.eps, cur)} />
            <Fig label="PEG" value={num(d.peg, 2)} />
            <Fig label="Price to book" value={num(d.price_to_book)} />
            <Fig label="Beta" value={num(d.beta, 2)} />
            <Fig label="Profit margin" value={frac(d.profit_margin)} />
            <Fig label="Operating margin" value={frac(d.operating_margin)} />
            <Fig label="Return on equity" value={frac(d.roe)} />
            <Fig label="Revenue growth" value={frac(d.revenue_growth)} sub={d.revenue_growth != null ? 'year over year' : undefined} />
            <Fig label="Earnings growth" value={frac(d.earnings_growth)} />
            <Fig label="Revenue (12 months)" value={big(d.revenue, cur)} />
            <Fig label="Free cash flow" value={big(d.free_cash_flow, cur)} />
            <Fig label="Cash" value={big(d.total_cash, cur)} />
            <Fig label="Debt" value={big(d.total_debt, cur)} />
            <Fig label="Debt to equity" value={d.debt_to_equity != null ? pct(d.debt_to_equity) : '—'} />
            <Fig label="Payout ratio" value={frac(d.payout_ratio)} />
            <Fig label="5-year average yield" value={d.five_year_avg_yield != null ? pct(d.five_year_avg_yield) : '—'} />
            <Fig label="Ex-dividend date" value={dateLabel(d.ex_dividend)} />
            <Fig label="Dividend paid" value={dateLabel(d.dividend_date)} />
            <Fig label="Next earnings" value={dateLabel(d.next_earnings)} />
            <Fig label="50-day average" value={money(d.avg_50d, cur)} />
            <Fig label="200-day average" value={money(d.avg_200d, cur)} />
            <Fig label="Analysts" value={d.analyst_rating || '—'} sub={d.target_mean ? `target ${money(d.target_mean, cur)}` : undefined} />
          </dl>
        </Panel>
        <Panel title="About">
          {d.summary ? <p className="cv-stock-about">{summary}{d.summary.length > 420 && <> <button className="cv-row-btn" onClick={() => setMore(!more)}>{more ? 'Less' : 'More'}</button></>}</p>
            : <p className="muted">Yahoo Finance has no description for {d.ticker}.</p>}
          <dl className="cv-stock-figs">
            <Fig label="Sector" value={d.sector || '—'} />
            <Fig label="Industry" value={d.industry || '—'} />
            <Fig label="Category" value={d.category || '—'} />
            <Fig label="Country" value={d.country || '—'} />
            <Fig label="Employees" value={num(d.employees, 0)} />
          </dl>
          {d.website && <p><a href={d.website} target="_blank" rel="noreferrer noopener">{d.website.replace(/^https?:\/\//, '').replace(/\/$/, '')}</a></p>}
        </Panel>
      </div>

      {divYears.length > 0 && (
        <Panel title="Dividends per share by year">
          <Bars labels={divYears.map((y) => String(y.year))} series={[divYears.map((y) => Math.round(y.per_share * 100))]} names={['Per share']} />
        </Panel>
      )}

      {years.length > 0 && (
        <Panel title="Yearly results">
          <div className="cv-table-wrap">
            <table className="cv-table">
              <thead><tr><th>Fiscal year</th><th>Revenue</th><th>Net income</th><th>Free cash flow</th><th>Dividends paid</th><th>Shares</th></tr></thead>
              <tbody>
                {[...years].reverse().map((y) => (
                  <tr key={y.fiscal_end}>
                    <td>{dateLabel(y.fiscal_end)}</td><td>{big(y.revenue, cur)}</td><td>{big(y.net_income, cur)}</td><td>{big(y.fcf, cur)}</td>
                    <td>{y.dividends_paid != null ? big(Math.abs(y.dividends_paid), cur) : '—'}</td>
                    <td>{y.shares != null ? y.shares.toLocaleString(undefined, { notation: 'compact', maximumFractionDigits: 2 }) : '—'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Panel>
      )}

      {(watch || d.held_id) && <HoldingNews ticker={tk} />}
      <p className="cv-note muted">Free data from Yahoo Finance, delayed about 15 minutes. Prices and figures refresh every 15 minutes while you browse.</p>
    </div>
  )
}
