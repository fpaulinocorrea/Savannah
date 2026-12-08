import { useId, useMemo, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { ArrowLeft } from 'lucide-react'
import { cv, pct, qty, tone, usd, type HoldingDetail, type TradeEvent } from './cvApi'
import { useCv } from './ConvictionApp'
import { Failed, Head, Loading, Panel, Stat, useLoad } from './Parts'

type Range = '1m' | '3m' | '6m' | 'ytd' | '1y' | '5y' | 'all'
const RANGES: { id: Range; label: string }[] = [
  { id: '1m', label: '1M' }, { id: '3m', label: '3M' }, { id: '6m', label: '6M' }, { id: 'ytd', label: 'YTD' },
  { id: '1y', label: '1Y' }, { id: '5y', label: '5Y' }, { id: 'all', label: 'All' },
]
const DAY = 86400000
const t = (d: string) => new Date(d + 'T12:00:00').getTime()
const dateLabel = (d: string) => new Date(d + 'T12:00:00').toLocaleDateString(undefined, { month: 'short', day: 'numeric', year: 'numeric' })
const money = (v: number) => usd(Math.round(v * 100), { whole: false })
const KIND: Record<string, string> = { buy: 'Bought', sell: 'Sold', transfer: 'Moved' }

function rangeStart(range: Range, first: number, end: number) {
  const now = new Date(end)
  const back = { '1m': 31, '3m': 92, '6m': 183, '1y': 365, '5y': 5 * 365 } as Record<string, number>
  if (range === 'all') return first - 14 * DAY
  if (range === 'ytd') return new Date(now.getFullYear(), 0, 1).getTime()
  return end - back[range] * DAY
}

type Hot = { kind: 'trade'; i: number } | { kind: 'day'; i: number } | null

/** Daily price, every buy and sale as a dot on it, and your average cost as a step line. */
function TradeChart({ d, range }: { d: HoldingDetail; range: Range }) {
  const id = useId()
  const [hot, setHot] = useState<Hot>(null)
  const end = Date.now()
  const first = d.events.length ? t(d.events[0].date) : d.prices.length ? t(d.prices[0].date) : end - 365 * DAY
  const start = rangeStart(range, first, end)
  const inRange = (s: string) => t(s) >= start
  const ev = d.events.filter((e) => inRange(e.date))
  const prices = d.prices.filter((p) => inRange(p.date))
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
  const last = d.avg.length ? d.avg[d.avg.length - 1] : null
  const lastPrice = d.prices.length ? d.prices[d.prices.length - 1].price : null
  const hx = ht ? x(t(ht.date)) : hd ? x(t(hd.date)) : null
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
          let best = -1, dist = 10
          ev.forEach((v, i) => { const dd = Math.abs(x(t(v.date)) - mx); if (dd < dist) { dist = dd; best = i } })
          if (best >= 0) return setHot({ kind: 'trade', i: best })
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
            <text x={L - 8} y={y(v) + 4} textAnchor="end" className="cv-axis-label">{v >= 1000 ? `$${Math.round(v).toLocaleString()}` : `$${v.toFixed(v < 10 ? 2 : 0)}`}</text>
          </g>
        ))}
        {ticks.map((k) => (
          <text key={k.ms} x={x(k.ms)} y={H - 8} textAnchor="middle" className={`cv-axis-label${k.label.length === 4 ? ' is-year' : ''}`}>{k.label}</text>
        ))}
        {pricePath && prices.length > 1 && <path d={`${pricePath}L${x(t(prices[prices.length - 1].date)).toFixed(1)},${H - B}L${x(t(prices[0].date)).toFixed(1)},${H - B}Z`} fill={`url(#${id})`} />}
        {pricePath && <path d={pricePath} className={d.daily ? 'cv-price-line is-daily' : 'cv-price-line'} />}
        {avgPath && <path d={avgPath} className="cv-avg-line" />}
        {pMax && d.daily && <text x={W - R} y={y(pMax.price) - 6} textAnchor="end" className="cv-axis-label">max {money(pMax.price)}</text>}
        {pMin && d.daily && <text x={W - R} y={Math.min(H - B - 4, y(pMin.price) + 16)} textAnchor="end" className="cv-axis-label">min {money(pMin.price)}</text>}
        {hx !== null && <line x1={hx} x2={hx} y1={T} y2={H - B} className="cv-cursor" />}
        {hd && <circle cx={x(t(hd.date))} cy={y(hd.price)} r="4" className="cv-dot-day" />}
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
            <span className="cv-key"><i className="cv-key-buy" />Buy</span>
            <span className="cv-key"><i className="cv-key-sell" />Sale</span>
            <span className="cv-key"><i className="cv-key-move" />Moved between accounts</span>
          </>
        )}
      </figcaption>
    </figure>
  )
}

export default function Holding() {
  const { id = '' } = useParams()
  const { account } = useCv()
  const [range, setRange] = useState<Range>('all')
  const { data, error, reload } = useLoad(() => cv.holding(id, account), [id, account])
  const rows = useMemo(() => (data ? [...data.events].reverse() : []), [data])
  if (error) return <Failed error={error} retry={reload} />
  if (!data) return <Loading rows={5} />
  const s = data.security, p = data.position
  const bought = data.events.filter((e) => e.kind === 'buy')
  const spent = bought.reduce((a, e) => a + Math.max(0, e.cents), 0)
  const received = data.income.reduce((a, i) => a + i.cents, 0)
  const ours = data.avg.length ? data.avg[data.avg.length - 1].avg_cost : null
  const differs = p?.avg_cost && ours && Math.abs(ours - p.avg_cost) / p.avg_cost > 0.005
  const profit = (p?.gain_cents ?? 0) + data.realized_cents + received
  const invested = p?.has_cost ? p.cost_cents : 0

  return (
    <div className="cv-page">
      <Link to={`/conviction/holdings${account ? `?account=${encodeURIComponent(account)}` : ''}`} className="cv-back"><ArrowLeft size={16} aria-hidden="true" />Holdings</Link>
      <Head title={s.ticker || s.name}>
        <span className="muted">{s.ticker ? s.name : ''} · {s.kind}</span>
      </Head>
      <div className="cv-stats">
        <Stat label="Value" value={p ? usd(p.value_cents) : usd(0)} sub={p ? `${qty(p.quantity)} at ${money(p.price)}` : 'Not held now'} />
        <Stat label="Average cost" value={p?.avg_cost ? money(p.avg_cost) : ours ? money(ours) : '—'}
          sub={p?.has_cost ? `${usd(p.cost_cents)} invested` : undefined} />
        <Stat label="Capital gain" value={<span className={tone(p?.gain_cents)}>{p?.gain_cents == null ? '—' : usd(p.gain_cents, { sign: true })}</span>}
          sub={p ? pct(p.gain_pct, true) : undefined} subTone={tone(p?.gain_pct)} />
        <Stat label="Total profit" value={<span className={tone(profit)}>{usd(profit, { sign: true })}</span>}
          sub={`${data.realized_cents ? `${usd(data.realized_cents, { sign: true })} from sales · ` : ''}${usd(received)} dividends`}
          subTone={invested ? '' : undefined} />
      </div>
      <Panel title="Price, buys and your average cost" action={
        <div className="cv-chips" role="group" aria-label="Period">
          {RANGES.map((r) => <button key={r.id} className={range === r.id ? 'is-on' : ''} onClick={() => setRange(r.id)}>{r.label}</button>)}
        </div>
      }>
        <TradeChart d={data} range={range} />
        <p className="cv-note muted">
          {data.daily
            ? 'Daily closing prices from free public sources (Coinbase for crypto, Yahoo Finance for stocks and funds). '
            : 'No daily price history for this one, so the line joins the prices of your own trades and each day Conviction synced. '}
          {bought.length} buys, {usd(spent)} spent.
          {differs ? ` Your broker reports an average cost of ${money(p!.avg_cost!)}; the step line is worked out from your trades (${money(ours!)}).` : ''}
        </p>
      </Panel>
      {data.accounts.length > 1 && (
        <div className="cv-stats">
          {data.accounts.map((a) => (
            <div key={a.account} className="cv-stat">
              <span className="cv-stat-label">{a.account}</span>
              <b className="cv-stat-value">{usd(a.value_cents)}</b>
              <span className="cv-stat-sub muted">{qty(a.quantity)}{a.avg_cost !== null ? ` · ${money(a.avg_cost)} average cost` : ''}</span>
              {a.cost_cents !== null && <span className={`cv-stat-sub ${tone(a.value_cents - a.cost_cents)}`}>{usd(a.value_cents - a.cost_cents, { sign: true })}</span>}
            </div>
          ))}
        </div>
      )}
      <Panel title="Trades">
        {rows.length === 0 ? <p className="cv-state muted">No buys or sales in the history Conviction has.</p> : (
          <div className="cv-table-wrap">
            <table className="cv-table">
              <thead><tr><th>Date</th><th>What</th><th>Account</th><th className="num">Shares</th><th className="num">Price</th><th className="num">Amount</th><th className="num">Realized</th><th className="num">Average cost after</th></tr></thead>
              <tbody>
                {rows.map((e) => (
                  <tr key={e.id} className={e.kind === 'transfer' ? 'is-quiet' : ''}>
                    <td>{dateLabel(e.date)}</td>
                    <td className={e.kind === 'buy' ? 'cv-up' : e.kind === 'sell' ? 'cv-down' : ''}>{KIND[e.kind]}{e.kind === 'transfer' ? (e.quantity > 0 ? ' in' : ' out') : ''}</td>
                    <td>{e.account}</td>
                    <td className="num">{qty(Math.abs(e.quantity))}</td>
                    <td className="num">{e.price && e.kind !== 'transfer' ? money(e.price) : ''}</td>
                    <td className="num">{e.kind === 'transfer' ? '' : usd(Math.abs(e.cents), { whole: false })}</td>
                    <td className={`num ${tone(e.realized_cents)}`}>{e.realized_cents == null ? '' : usd(e.realized_cents, { sign: true })}</td>
                    <td className="num">{e.avg_cost_after === null ? '—' : money(e.avg_cost_after)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Panel>
    </div>
  )
}
