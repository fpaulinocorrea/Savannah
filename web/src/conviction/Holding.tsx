import { useEffect, useId, useMemo, useState, type FormEvent } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { ArrowLeft, Trash2 } from 'lucide-react'
import { cv, pct, qty, tone, usd, type Decision, type HoldingAccount, type HoldingDetail, type NewsMarker, type TradeEvent } from './cvApi'
import { useCv } from './ConvictionApp'
import { Failed, Head, Loading, Panel, Stat, Tabs, useLoad } from './Parts'
import { ACTION_LABEL, HoldingDecisions } from './Decisions'
import { HoldingNews } from './News'

type Range = '7d' | '1m' | '3m' | '6m' | 'ytd' | '1y' | '5y' | '10y' | 'all'
const RANGES: { id: Range; label: string }[] = [
  { id: '7d', label: '7D' }, { id: '1m', label: '1M' }, { id: '3m', label: '3M' }, { id: '6m', label: '6M' }, { id: 'ytd', label: 'YTD' },
  { id: '1y', label: '1Y' }, { id: '5y', label: '5Y' }, { id: '10y', label: '10Y' }, { id: 'all', label: 'All' },
]
const DAY = 86400000
const t = (d: string) => new Date(d + 'T12:00:00').getTime()
const dateLabel = (d: string) => new Date(d + 'T12:00:00').toLocaleDateString(undefined, { month: 'short', day: 'numeric', year: 'numeric' })
const money = (v: number) => usd(Math.round(v * 100), { whole: false })
const KIND: Record<string, string> = { buy: 'Bought', sell: 'Sold', transfer: 'Moved' }

function rangeStart(range: Range, first: number, end: number) {
  const now = new Date(end)
  const back = { '7d': 7, '1m': 31, '3m': 92, '6m': 183, '1y': 365, '5y': 5 * 365, '10y': 10 * 365 } as Record<string, number>
  if (range === 'all') return first - 14 * DAY
  if (range === 'ytd') return new Date(now.getFullYear(), 0, 1).getTime()
  return end - back[range] * DAY
}

type Hot = { kind: 'trade' | 'day' | 'decision' | 'news'; i: number } | null
export type Layer = 'trades' | 'decisions' | 'overrides' | 'important' | 'imminent'
export const LAYERS: { id: Layer; label: string }[] = [
  { id: 'trades', label: 'Buys & sales' }, { id: 'decisions', label: 'Decisions' }, { id: 'overrides', label: 'Overrides' },
  { id: 'important', label: 'Important news' }, { id: 'imminent', label: 'Imminent threats' },
]
const diamond = (cx: number, cy: number, s = 7) => `M${cx},${cy - s}L${cx + s},${cy}L${cx},${cy + s}L${cx - s},${cy}Z`

/** Daily price, every buy and sale as a dot on it, and your average cost as a step line.
 *  Decisions, overrides and important news can be switched on as markers. */
function TradeChart({ d, range, layers, decisions, news }: { d: HoldingDetail; range: Range; layers: Set<Layer>; decisions: Decision[]; news: NewsMarker[] }) {
  const id = useId()
  const navigate = useNavigate()
  const [hot, setHot] = useState<Hot>(null)
  const end = Date.now()
  // All = the whole price history (up to 10 years), or back to your first trade if that is earlier
  const firsts = [d.events[0]?.date, d.prices[0]?.date].filter(Boolean).map((s) => t(s as string))
  const first = firsts.length ? Math.min(...firsts) : end - 365 * DAY
  const start = rangeStart(range, first, end)
  const inRange = (s: string) => t(s) >= start
  const ev = layers.has('trades') ? d.events.filter((e) => inRange(e.date)) : []
  const prices = d.prices.filter((p) => inRange(p.date))
  const decs = decisions.filter((x) => inRange(x.decided_on) && (layers.has('decisions') || (x.override && layers.has('overrides'))))
  const nws = news.filter((n) => inRange(n.date) && layers.has(n.importance === 'imminent_threat' ? 'imminent' : 'important'))
  // where a decision sits: on the price line that day (or the last price before it)
  const priceOn = (day: string) => {
    let best: number | null = null
    for (const p of d.prices) { if (p.date > day) break; best = p.price }
    return best ?? d.prices[0]?.price ?? null
  }
  // the average cost in force when the window opens, then each change after
  const before = [...d.avg].reverse().find((a) => !inRange(a.date))
  const avg = [...(before ? [{ ...before, date: new Date(start).toISOString().slice(0, 10) }] : []), ...d.avg.filter((a) => inRange(a.date))]
  const ys = [...prices.map((p) => p.price), ...ev.filter((e) => e.price).map((e) => e.price), ...avg.flatMap((a) => (a.avg_cost ? [a.avg_cost] : []))]
  if (!ys.length) return <p className="cv-chart-empty muted">Nothing in this period.</p>
  const W = 960, H = 320, L = 64, R = 16, T = 22, B = 30
  const hi = Math.max(...ys), lo = Math.min(...ys)
  const span = hi - lo || hi * 0.1 || 1
  const max = hi + span * 0.08, min = Math.max(0, lo - span * 0.12)
  const x = (ms: number) => L + ((ms - start) / (end - start || 1)) * (W - L - R)
  const y = (v: number) => T + (1 - (v - min) / (max - min || 1)) * (H - T - B)
  const pricePath = prices.map((p, i) => `${i ? 'L' : 'M'}${x(t(p.date)).toFixed(1)},${y(p.price).toFixed(1)}`).join('')
  // step line: flat until the next change, broken while nothing is held
  let avgPath = ''
  avg.forEach((a, i) => {
    if (a.avg_cost === null) return
    const x0 = x(Math.max(start, t(a.date)))
    const x1 = i + 1 < avg.length ? x(t(avg[i + 1].date)) : x(end)
    avgPath += `M${x0.toFixed(1)},${y(a.avg_cost).toFixed(1)}H${x1.toFixed(1)}`
    const nxt = avg[i + 1]
    if (nxt && nxt.avg_cost !== null) avgPath += `V${y(nxt.avg_cost).toFixed(1)}`
  })
  const maxCents = Math.max(1, ...ev.map((e) => Math.abs(e.cents)))
  const r = (e: TradeEvent) => (e.kind === 'transfer' ? 4 : 4 + Math.sqrt(Math.abs(e.cents) / maxCents) * 9)
  const yTicks = [0, 0.25, 0.5, 0.75, 1].map((f) => min + (max - min) * f)
  // a label every month, or every few months, or every year, so there are about ten
  const months = (new Date(end).getFullYear() - new Date(start).getFullYear()) * 12 + new Date(end).getMonth() - new Date(start).getMonth()
  const step = months <= 14 ? 1 : months <= 30 ? 3 : months <= 60 ? 6 : 12
  const ticks: { ms: number; label: string }[] = []
  if (months < 2) {
    for (let k = 0; k <= 4; k++) { const ms = start + ((end - start) * k) / 4; ticks.push({ ms, label: new Date(ms).toLocaleDateString(undefined, { month: 'short', day: 'numeric' }) }) }
  } else {
    for (let m = new Date(new Date(start).getFullYear(), new Date(start).getMonth() + 1, 1); m.getTime() <= end; m.setMonth(m.getMonth() + 1)) {
      if (m.getMonth() % step) continue
      ticks.push({ ms: m.getTime(), label: m.getMonth() === 0 ? String(m.getFullYear()) : m.toLocaleDateString(undefined, { month: 'short' }) })
    }
  }
  const pMax = prices.length ? prices.reduce((a, p) => (p.price > a.price ? p : a)) : null
  const pMin = prices.length ? prices.reduce((a, p) => (p.price < a.price ? p : a)) : null
  const change = prices.length > 1 ? prices[prices.length - 1].price - prices[0].price : null
  const changePct = change !== null && prices[0].price ? (change / prices[0].price) * 100 : null
  const avgAt = (ms: number) => [...d.avg].reverse().find((a) => t(a.date) <= ms)?.avg_cost ?? null
  const ht = hot?.kind === 'trade' ? ev[hot.i] : null
  const hd = hot?.kind === 'day' ? prices[hot.i] : null
  const hdec = hot?.kind === 'decision' ? decs[hot.i] : null
  const hn = hot?.kind === 'news' ? nws[hot.i] : null
  const last = d.avg.length ? d.avg[d.avg.length - 1] : null
  const lastPrice = d.prices.length ? d.prices[d.prices.length - 1].price : null
  const hx = ht ? x(t(ht.date)) : hd ? x(t(hd.date)) : hdec ? x(t(hdec.decided_on)) : hn ? x(t(hn.date)) : null
  return (
    <figure className="cv-chart cv-trade-chart">
      <div className="cv-trade-change">
        {change !== null && (
          <span className={tone(change)}>
            {usd(Math.round(change * 100), { sign: true, whole: false })} ({pct(changePct, true)})
          </span>
        )}
        <span className="muted">{dateLabel(new Date(Math.max(start, t(prices[0]?.date ?? '')) || start).toISOString().slice(0, 10))} – today</span>
      </div>
      <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={`Price, buys and sales, and average cost of ${d.security.ticker || d.security.name}`}
        onMouseLeave={() => setHot(null)}
        onMouseMove={(e) => {
          const b = (e.currentTarget as SVGSVGElement).getBoundingClientRect()
          const mx = ((e.clientX - b.left) / b.width) * W
          const my = ((e.clientY - b.top) / b.height) * H
          const nearest = (xs: number[], within: number) => {
            let best = -1, dist = within
            xs.forEach((v, i) => { const dd = Math.abs(v - mx); if (dd < dist) { dist = dd; best = i } })
            return best
          }
          // the news band along the bottom first, then trades, then decisions
          if (my > H - B - 22) {
            const ni = nearest(nws.map((n) => x(t(n.date))), 6)
            if (ni >= 0) return setHot({ kind: 'news', i: ni })
          }
          const best = nearest(ev.map((v) => x(t(v.date))), 10)
          if (best >= 0) return setHot({ kind: 'trade', i: best })
          const di = nearest(decs.map((v) => x(t(v.decided_on))), 10)
          if (di >= 0) return setHot({ kind: 'decision', i: di })
          if (!prices.length) return setHot(null)
          let bi = 0, bd = Infinity
          prices.forEach((p, i) => { const dd = Math.abs(x(t(p.date)) - mx); if (dd < bd) { bd = dd; bi = i } })
          setHot({ kind: 'day', i: bi })
        }}>
        <defs>
          <linearGradient id={id} x1="0" x2="0" y1="0" y2="1">
            <stop offset="0" stopColor="var(--viz-6)" stopOpacity="0.16" />
            <stop offset="1" stopColor="var(--viz-6)" stopOpacity="0" />
          </linearGradient>
        </defs>
        {yTicks.map((v) => (
          <g key={v}>
            <line x1={L} x2={W - R} y1={y(v)} y2={y(v)} className="cv-grid" />
            <text x={L - 8} y={y(v) + 4} textAnchor="end" className="cv-axis-label cv-usd-svg">{v >= 1000 ? `$${Math.round(v).toLocaleString()}` : `$${v.toFixed(v < 10 ? 2 : 0)}`}</text>
          </g>
        ))}
        {ticks.map((k) => (
          <text key={k.ms} x={x(k.ms)} y={H - 8} textAnchor="middle" className={`cv-axis-label${k.label.length === 4 ? ' is-year' : ''}`}>{k.label}</text>
        ))}
        {pricePath && prices.length > 1 && <path d={`${pricePath}L${x(t(prices[prices.length - 1].date)).toFixed(1)},${H - B}L${x(t(prices[0].date)).toFixed(1)},${H - B}Z`} fill={`url(#${id})`} />}
        {pricePath && <path d={pricePath} className={d.daily ? 'cv-price-line is-daily' : 'cv-price-line'} />}
        {avgPath && <path d={avgPath} className="cv-avg-line" />}
        {pMax && d.daily && <text x={W - R} y={y(pMax.price) - 6} textAnchor="end" className="cv-axis-label cv-usd-svg">max {money(pMax.price)}</text>}
        {pMin && d.daily && <text x={W - R} y={Math.min(H - B - (nws.length ? 24 : 4), y(pMin.price) + 16)} textAnchor="end" className="cv-axis-label cv-usd-svg">min {money(pMin.price)}</text>}
        {hx !== null && <line x1={hx} x2={hx} y1={T} y2={H - B} className="cv-cursor" />}
        {hd && <circle cx={x(t(hd.date))} cy={y(hd.price)} r="4" className="cv-dot-day" />}
        {nws.map((n, i) => (
          <g key={n.id} className={`cv-news-tick is-${n.importance}${hn === n ? ' is-hot' : ''}`} tabIndex={0} role="link"
            onFocus={() => setHot({ kind: 'news', i })} onBlur={() => setHot(null)}
            onClick={() => window.open(n.url, '_blank', 'noopener,noreferrer')}
            onKeyDown={(k) => { if (k.key === 'Enter') window.open(n.url, '_blank', 'noopener,noreferrer') }}>
            <line x1={x(t(n.date))} x2={x(t(n.date))} y1={H - B - 14} y2={H - B} />
            <circle cx={x(t(n.date))} cy={H - B - 16} r="3" />
            <title>{`${n.importance === 'imminent_threat' ? 'Imminent threat' : 'Important'}: ${n.headline}`}</title>
          </g>
        ))}
        {decs.map((dc, i) => {
          const py = priceOn(dc.decided_on)
          if (py === null) return null
          const cx = x(t(dc.decided_on)), cy = y(py)
          return (
            <g key={dc.id} className={`cv-dec-mark${dc.override ? ' is-override' : ''}${hdec === dc ? ' is-hot' : ''}`} tabIndex={0} role="link"
              onFocus={() => setHot({ kind: 'decision', i })} onBlur={() => setHot(null)}
              onClick={() => navigate('/conviction/decisions')} onKeyDown={(k) => { if (k.key === 'Enter') navigate('/conviction/decisions') }}>
              {dc.override && <circle cx={cx} cy={cy} r="11" className="cv-dec-ring" />}
              <path d={diamond(cx, cy)} />
              <title>{`${ACTION_LABEL[dc.action]} decision on ${dateLabel(dc.decided_on)}${dc.override ? ' (override)' : ''}`}</title>
            </g>
          )
        })}
        {ev.map((e, i) => {
          const py = e.price || (e.avg_cost_after ?? null)
          if (!py) return null
          return (
            <circle key={e.id} cx={x(t(e.date))} cy={y(py)} r={r(e)} tabIndex={0}
              className={`cv-dot cv-dot-${e.kind}${ht === e ? ' is-hot' : ''}`}
              onFocus={() => setHot({ kind: 'trade', i })} onBlur={() => setHot(null)}>
              <title>{`${KIND[e.kind]} ${qty(Math.abs(e.quantity))} on ${dateLabel(e.date)}`}</title>
            </circle>
          )
        })}
      </svg>
      <figcaption className="cv-chart-read" aria-live="polite">
        {ht ? (
          <>
            <b>{dateLabel(ht.date)}</b>
            <span className={ht.kind === 'buy' ? 'cv-up' : ht.kind === 'sell' ? 'cv-down' : 'muted'}>
              {KIND[ht.kind]} {qty(Math.abs(ht.quantity))}{ht.price ? ` at ${money(ht.price)}` : ''}{ht.cents && ht.kind !== 'transfer' ? ` · ${usd(Math.abs(ht.cents), { whole: false })}` : ''}
            </span>
            <span className="muted">{ht.account}</span>
            {ht.realized_cents != null && <span className={tone(ht.realized_cents)}>Realized {usd(ht.realized_cents, { sign: true })}</span>}
            <span>Average cost after: <b>{ht.avg_cost_after === null ? '—' : money(ht.avg_cost_after)}</b> on {qty(ht.shares_after)}</span>
          </>
        ) : hdec ? (
          <>
            <b>{dateLabel(hdec.decided_on)}</b>
            <span className="cv-dec-tags"><span className={`cv-action cv-action-${hdec.action}`}>{ACTION_LABEL[hdec.action]}</span>
              {hdec.override && <span className="cv-flag cv-flag-override">Override</span>}</span>
            <span className="cv-chart-text">{hdec.rationale}</span>
            {hdec.override && <span className="cv-down">Broke rule {hdec.broken_rules.join(', ')}: {hdec.override_reason}</span>}
          </>
        ) : hn ? (
          <>
            <b>{dateLabel(hn.date)}</b>
            <span className={`cv-flag ${hn.importance === 'imminent_threat' ? 'cv-flag-override' : 'cv-flag-important'}`}>{hn.importance === 'imminent_threat' ? 'Imminent threat' : 'Important'}</span>
            <a className="cv-chart-text" href={hn.url} target="_blank" rel="noreferrer noopener">{hn.headline}</a>
            <span className="muted">{hn.source}</span>
          </>
        ) : hd ? (
          <>
            <b>{dateLabel(hd.date)}</b>
            <span className="cv-key"><i className="cv-key-price" />{money(hd.price)}</span>
            {avgAt(t(hd.date)) !== null && <span className="cv-key"><i className="cv-key-avg" />Average cost {money(avgAt(t(hd.date))!)}</span>}
          </>
        ) : (
          <>
            <span className="cv-key"><i className="cv-key-price" />Price{lastPrice ? ` ${money(lastPrice)}` : ''}</span>
            <span className="cv-key"><i className="cv-key-avg" />Your average cost{last?.avg_cost ? ` ${money(last.avg_cost)}` : ''}</span>
            {layers.has('trades') && <>
              <span className="cv-key"><i className="cv-key-buy" />Buy</span>
              <span className="cv-key"><i className="cv-key-sell" />Sale</span>
              <span className="cv-key"><i className="cv-key-move" />Moved between accounts</span>
            </>}
            {layers.has('decisions') && <span className="cv-key"><i className="cv-key-dec" />Decision</span>}
            {(layers.has('decisions') || layers.has('overrides')) && decs.some((x) => x.override) && <span className="cv-key"><i className="cv-key-override" />Override</span>}
            {layers.has('important') && <span className="cv-key"><i className="cv-key-imp" />Important news</span>}
            {layers.has('imminent') && <span className="cv-key"><i className="cv-key-threat" />Imminent threat</span>}
            {(decs.length > 0 || nws.length > 0) && <span className="muted">Point at a marker for details</span>}
          </>
        )}
      </figcaption>
    </figure>
  )
}

/** Snowball's "My positions" card, one per account holding it. */
function PositionCard({ a }: { a: HoldingAccount }) {
  const row = (label: string, value: React.ReactNode, cls = '') => <div className="cv-pos-row"><dt>{label}</dt><dd className={cls}>{value}</dd></div>
  return (
    <section className="cv-pos-card" aria-label={a.account}>
      <h3>{a.account}</h3>
      <div className="cv-pos-cols">
        <dl>
          <dt className="cv-pos-head">General</dt><dd />
          {row('Shares', qty(a.quantity))}
          {row('Current value', usd(a.value_cents, { whole: false }))}
          {row('Cost per share', a.avg_cost === null ? '—' : money(a.avg_cost))}
          {row('Cost basis', a.cost_cents === null ? 'not shared' : usd(a.cost_cents, { whole: false }))}
          {row('Share in account', a.share_pct === null ? '—' : pct(a.share_pct))}
        </dl>
        <dl>
          <dt className="cv-pos-head">Dividends</dt><dd />
          {row('Next 12 months', a.next_12m_cents ? usd(a.next_12m_cents, { whole: false }) : '—')}
          {row('Yield on cost', a.yield_on_cost_pct === null ? '—' : pct(a.yield_on_cost_pct))}
          {row('Received', a.received_cents ? usd(a.received_cents, { sign: true, whole: false }) : '—', tone(a.received_cents))}
          {row('Tax', pct(a.tax_pct))}
        </dl>
        <dl>
          <dt className="cv-pos-head">Returns</dt><dd />
          {row('Total profit', <>{usd(a.profit_cents, { sign: true, whole: false })} <small>({pct(a.profit_pct, true)})</small></>, tone(a.profit_cents))}
          {row('Capital gain', a.gain_cents === null ? '—' : <>{usd(a.gain_cents, { sign: true, whole: false })} <small>({pct(a.gain_pct, true)})</small></>, tone(a.gain_cents))}
        </dl>
      </div>
    </section>
  )
}

function Notes({ id, notes, reload }: { id: string; notes: HoldingDetail['notes']; reload: () => void }) {
  const [text, setText] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  async function add(e: FormEvent) {
    e.preventDefault()
    if (!text.trim()) return
    setBusy(true); setError('')
    try { await cv.addNote(id, text); setText(''); reload() } catch (err) { setError((err as Error).message) } finally { setBusy(false) }
  }
  return (
    <Panel title="Notes">
      <form className="cv-note-form" onSubmit={add}>
        <textarea value={text} onChange={(e) => setText(e.target.value)} rows={2} placeholder="Why you hold it, what would make you sell…" aria-label="New note" />
        <button className="btn btn-small cv-btn-primary" disabled={busy || !text.trim()}>{busy ? 'Saving…' : 'Add note'}</button>
      </form>
      {error && <p className="cv-down" role="alert">{error}</p>}
      {notes.length > 0 && (
        <ul className="cv-notes">
          {notes.map((n) => (
            <li key={n.id}>
              <p>{n.text}</p>
              <small className="muted">{new Date(n.created_at).toLocaleDateString(undefined, { month: 'short', day: 'numeric', year: 'numeric' })}</small>
              <button className="cv-icon-btn" aria-label="Delete note" onClick={async () => { await cv.deleteNote(id, n.id); reload() }}><Trash2 size={15} /></button>
            </li>
          ))}
        </ul>
      )}
    </Panel>
  )
}

type ListTab = 'trades' | 'incomes'

function History({ d, price }: { d: HoldingDetail; price: number }) {
  const [tab, setTab] = useState<ListTab>('trades')
  const [size, setSize] = useState(25)
  const [page, setPage] = useState(0)
  const trades = useMemo(() => [...d.events].reverse(), [d])
  const incomes = useMemo(() => [...d.income].reverse(), [d])
  const rows = tab === 'trades' ? trades : incomes
  const pages = Math.max(1, Math.ceil(rows.length / size))
  const at = Math.min(page, pages - 1)
  const shown = rows.slice(at * size, at * size + size)
  // a buy's profit: what those shares are worth today against what they cost; a sale's: what it realized
  const lotProfit = (e: TradeEvent) => (e.kind === 'buy' && price && e.price ? Math.round((price - e.price) * e.quantity * 100) - (e.fees_cents || 0) : e.realized_cents)
  const spent = d.events.filter((e) => e.kind === 'buy').reduce((a, e) => a + Math.max(0, e.cents), 0)
  const shares = d.avg.length ? d.avg[d.avg.length - 1].shares : 0
  const lotTotal = trades.reduce((a, e) => a + (lotProfit(e) ?? 0), 0)
  const got = incomes.reduce((a, i) => a + i.cents, 0)
  return (
    <Panel>
      <div className="cv-toolbar">
        <Tabs label="History" value={tab} onChange={(v) => { setTab(v); setPage(0) }}
          options={[{ id: 'trades', label: `Transactions (${trades.length})` }, { id: 'incomes', label: `Incomes (${incomes.length})` }]} />
        <span className="muted cv-history-sum">{tab === 'trades' ? `Bought ${usd(spent, { whole: false })}` : `Received ${usd(got, { whole: false })}`}</span>
      </div>
      {rows.length === 0 ? <p className="cv-state muted">{tab === 'trades' ? 'No buys or sales in the history Conviction has.' : 'No dividends or interest from this holding yet.'}</p> : (
        <div className="cv-table-wrap">
          {tab === 'trades' ? (
            <table className="cv-table">
              <thead><tr><th>Operation</th><th>Date</th><th>Account</th><th className="num">Shares</th><th className="num">Price</th><th className="num">Fee</th><th className="num">Amount</th><th className="num">Profit</th><th className="num">Average cost after</th><th>Note</th></tr></thead>
              <tbody>
                {(shown as TradeEvent[]).map((e) => {
                  const lp = lotProfit(e)
                  const base = e.kind === 'buy' ? Math.max(0, e.cents) : null
                  return (
                    <tr key={e.id} className={e.kind === 'transfer' ? 'is-quiet' : ''}>
                      <td className={e.kind === 'buy' ? 'cv-up' : e.kind === 'sell' ? 'cv-down' : ''}>{e.kind === 'buy' ? 'Buy' : e.kind === 'sell' ? 'Sell' : e.quantity > 0 ? 'Moved in' : 'Moved out'}</td>
                      <td className="cv-nowrap">{dateLabel(e.date)}</td>
                      <td>{e.account}</td>
                      <td className="num">{qty(Math.abs(e.quantity))}</td>
                      <td className="num">{e.price && e.kind !== 'transfer' ? money(e.price) : ''}</td>
                      <td className="num">{e.kind === 'transfer' ? '' : usd(e.fees_cents || 0, { whole: false })}</td>
                      <td className="num">{e.kind === 'transfer' ? '' : usd(-e.cents, { whole: false, sign: true })}</td>
                      <td className={`num ${tone(lp)}`}>{lp == null ? '' : <>{usd(lp, { sign: true, whole: false })}{base ? <small>{pct((lp / base) * 100, true)}</small> : null}</>}</td>
                      <td className="num">{e.avg_cost_after === null ? '—' : money(e.avg_cost_after)}</td>
                      <td className="cv-note-cell" title={e.note}>{e.note}</td>
                    </tr>
                  )
                })}
              </tbody>
              <tfoot><tr><td>Total</td><td /><td /><td className="num">{qty(shares)}</td><td /><td /><td /><td className={`num ${tone(lotTotal)}`}>{usd(lotTotal, { sign: true, whole: false })}</td><td /><td /></tr></tfoot>
            </table>
          ) : (
            <table className="cv-table">
              <thead><tr><th>Date</th><th>Kind</th><th>Account</th><th className="num">Amount</th><th>Note</th></tr></thead>
              <tbody>
                {(shown as HoldingDetail['income']).map((i) => (
                  <tr key={i.id}><td className="cv-nowrap">{dateLabel(i.date)}</td><td>{i.kind ? i.kind[0].toUpperCase() + i.kind.slice(1) : 'Income'}</td><td>{i.account}</td>
                    <td className="num cv-up">{usd(i.cents, { sign: true, whole: false })}</td><td className="cv-note-cell" title={i.note}>{i.note}</td></tr>
                ))}
              </tbody>
              <tfoot><tr><td>Total</td><td /><td /><td className="num cv-up">{usd(got, { sign: true, whole: false })}</td><td /></tr></tfoot>
            </table>
          )}
        </div>
      )}
      {rows.length > 25 && (
        <div className="cv-pager">
          <span className="muted">{at * size + 1}–{Math.min(rows.length, at * size + size)} of {rows.length}</span>
          <button className="btn btn-small" disabled={at === 0} onClick={() => setPage(at - 1)}>Previous</button>
          <button className="btn btn-small" disabled={at >= pages - 1} onClick={() => setPage(at + 1)}>Next</button>
          <label className="muted">Rows <select value={size} onChange={(e) => { setSize(Number(e.target.value)); setPage(0) }}>
            {[25, 50, 100].map((n) => <option key={n} value={n}>{n}</option>)}
          </select></label>
        </div>
      )}
    </Panel>
  )
}

export default function Holding() {
  const { id = '' } = useParams()
  const { account, refresh } = useCv()
  const [range, setRange] = useState<Range>('1y')
  const { data, error, reload } = useLoad(() => cv.holding(id, account), [id, account])
  // Every chart opens with buys and sales only; the rest are switched on by hand.
  const [layers, setLayers] = useState<Set<Layer>>(() => new Set(['trades']))
  const [marks, setMarks] = useState<{ decisions: Decision[]; news: NewsMarker[] }>({ decisions: [], news: [] })
  const tk = data?.security.ticker?.toUpperCase() ?? ''
  useEffect(() => {
    if (!data) return
    let live = true
    Promise.all([cv.decisions(id).then((r) => r.decisions).catch(() => [] as Decision[]),
      tk ? cv.newsMarkers(tk).then((r) => r.markers).catch(() => [] as NewsMarker[]) : Promise.resolve([] as NewsMarker[])])
      .then(([decisions, news]) => live && setMarks({ decisions, news }))
    return () => { live = false }
  }, [id, tk, data])
  const toggle = (l: Layer) => setLayers((s) => { const n = new Set(s); if (n.has(l)) n.delete(l); else n.add(l); return n })
  if (error) return <Failed error={error} retry={reload} />
  if (!data) return <Loading rows={5} />
  const s = data.security, p = data.position
  const received = data.income.reduce((a, i) => a + i.cents, 0)
  const ours = data.avg.length ? data.avg[data.avg.length - 1].avg_cost : null
  const differs = p?.avg_cost && ours && Math.abs(ours - p.avg_cost) / p.avg_cost > 0.005
  const profit = (p?.gain_cents ?? 0) + data.realized_cents + received
  const price = p?.price || (data.prices.length ? data.prices[data.prices.length - 1].price : 0)
  const dv = data.dividends
  const day = p?.day_change_pct ?? null

  return (
    <div className="cv-page">
      <Link to={`/conviction/holdings${account ? `?account=${encodeURIComponent(account)}` : ''}`} className="cv-back"><ArrowLeft size={16} aria-hidden="true" />Holdings</Link>
      <Head title={s.ticker || s.name}>
        <span className="muted">{s.ticker ? s.name : ''} · {s.kind}</span>
        {data.category.choices.length > 0 && (
          <select className="cv-select" value={data.category.id ?? ''} aria-label="Category"
            onChange={(e) => cv.setTarget(s.id, e.target.value ? Number(e.target.value) : null, data.category.target_in_category_pct).then(() => { reload(); refresh() })}>
            <option value="">No category</option>
            {data.category.choices.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
          </select>
        )}
      </Head>
      <div className="cv-quote">
        <b>{price ? money(price) : '—'}</b>
        {day !== null && <span className={tone(day)}>{pct(day, true)} today</span>}
        {dv.annual_cents > 0 && <span className="muted">{dv.frequency} dividend · {dv.per_share ? `${money(dv.per_share)} a share a year` : ''}{p?.yield_pct ? ` · ${pct(p.yield_pct)} yield` : ''}</span>}
        {p?.category && (
          <span className="muted">
            {p.category}: {pct(p.category_share_pct)} of the category{p.target_in_category_pct !== null ? ` (target ${pct(p.target_in_category_pct)})` : ''}
            {' · '}{pct(p.weight_pct)} of the portfolio{p.target_pct !== null ? ` (target ${pct(p.target_pct)})` : ''}
          </span>
        )}
        {dv.next && <span className="muted">Next payment about {dateLabel(dv.next.date)} ({usd(dv.next.cents, { whole: false })})</span>}
      </div>
      <div className="cv-stats">
        <Stat label="Value" value={p ? usd(p.value_cents) : usd(0)} sub={p ? `${qty(p.quantity)} at ${money(p.price)}` : 'Not held now'} />
        <Stat label="Average cost" value={p?.avg_cost ? money(p.avg_cost) : ours ? money(ours) : '—'}
          sub={p?.has_cost ? `${usd(p.cost_cents)} invested` : undefined} />
        <Stat label="Capital gain" value={<span className={tone(p?.gain_cents)}>{p?.gain_cents == null ? '—' : usd(p.gain_cents, { sign: true })}</span>}
          sub={p ? pct(p.gain_pct, true) : undefined} subTone={tone(p?.gain_pct)} />
        <Stat label="Total profit" value={<span className={tone(profit)}>{usd(profit, { sign: true })}</span>}
          sub={`${p?.profit_pct != null ? `${pct(p.profit_pct, true)} · ` : ''}${data.realized_cents ? `${usd(data.realized_cents, { sign: true })} from sales · ` : ''}${usd(received)} dividends`} />
      </div>
      <Panel title="Price history" action={
        <div className="cv-chips" role="group" aria-label="Period">
          {RANGES.map((r) => <button key={r.id} className={range === r.id ? 'is-on' : ''} onClick={() => setRange(r.id)}>{r.label}</button>)}
        </div>
      }>
        <div className="cv-chips cv-layer-chips" role="group" aria-label="Show on the chart">
          {LAYERS.map((l) => {
            const n = l.id === 'decisions' ? marks.decisions.length : l.id === 'overrides' ? marks.decisions.filter((x) => x.override).length
              : l.id === 'important' ? marks.news.filter((x) => x.importance === 'important').length : l.id === 'imminent' ? marks.news.filter((x) => x.importance === 'imminent_threat').length : null
            return (
              <button key={l.id} aria-pressed={layers.has(l.id)} className={`${layers.has(l.id) ? 'is-on' : ''} cv-layer-${l.id}`} onClick={() => toggle(l.id)}>
                <i aria-hidden="true" />{l.label}{n !== null ? ` (${n})` : ''}
              </button>
            )
          })}
        </div>
        <TradeChart d={data} range={range} layers={layers} decisions={marks.decisions} news={marks.news} />
        <p className="cv-note muted">
          {data.daily
            ? 'Daily closing prices from Yahoo Finance, up to 10 years back (Coinbase for crypto Yahoo lacks). '
            : 'No daily price history for this one, so the line joins the prices of your own trades and each day Conviction synced. '}
          {differs ? `Your broker reports an average cost of ${money(p!.avg_cost!)}; the step line is worked out from your trades (${money(ours!)}).` : ''}
        </p>
      </Panel>
      {data.accounts.length > 0 && (
        <Panel title="My positions">
          <div className="cv-pos-list">{data.accounts.map((a) => <PositionCard key={a.account} a={a} />)}</div>
        </Panel>
      )}
      <HoldingDecisions securityId={s.id} ticker={s.ticker || s.name} />
      {s.ticker && <HoldingNews ticker={s.ticker.toUpperCase()} />}
      <Notes id={s.id} notes={data.notes} reload={reload} />
      <History d={data} price={price} />
    </div>
  )
}
