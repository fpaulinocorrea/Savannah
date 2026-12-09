import { useId, useState } from 'react'
import { Link } from 'react-router-dom'
import { compact, usd, type Slice } from './cvApi'

const SERIES = ['var(--viz-1)', 'var(--viz-2)', 'var(--viz-3)', 'var(--viz-4)', 'var(--viz-5)', 'var(--viz-6)', 'var(--viz-7)', 'var(--viz-8)']
export const seriesColor = (i: number) => (i < SERIES.length ? SERIES[i] : 'var(--viz-rest)')

/** Columns, one or two series (this year vs last). Hover or focus a column for its figure. */
export function Bars({ labels, series, names, height = 180, empty = 'Nothing here yet.' }: {
  labels: string[]; series: number[][]; names?: string[]; height?: number; empty?: string
}) {
  const [hot, setHot] = useState<number | null>(null)
  const max = Math.max(0, ...series.flat())
  if (!max) return <p className="cv-chart-empty muted">{empty}</p>
  const W = 640, H = height, pad = 2, n = labels.length, gap = 0.28
  const band = W / n
  const barW = (band * (1 - gap)) / series.length
  const y = (v: number) => H - pad - (v / max) * (H - pad - 18)
  const every = n > 14 ? 3 : n > 8 ? 2 : 1
  return (
    <figure className="cv-chart">
      <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={names ? names.join(' and ') : 'Column chart'} preserveAspectRatio="none">
        <line x1="0" x2={W} y1={H - pad} y2={H - pad} className="cv-axis" />
        {labels.map((l, i) => (
          <g key={l + i} onMouseEnter={() => setHot(i)} onMouseLeave={() => setHot(null)}>
            <rect x={i * band} y="0" width={band} height={H - pad} fill="transparent" />
            {series.map((s, k) => (
              <rect key={k} x={i * band + (band * gap) / 2 + k * barW} y={y(s[i] || 0)} width={Math.max(1, barW - 2)}
                height={Math.max(0, H - pad - y(s[i] || 0))} rx="3"
                fill={series.length > 1 && k === 0 ? 'var(--viz-muted)' : 'var(--invest)'} opacity={hot === null || hot === i ? 1 : 0.45} />
            ))}
          </g>
        ))}
      </svg>
      <div className="cv-ticks" aria-hidden="true">{labels.map((l, i) => <span key={l + i}>{i % every === 0 ? l : ''}</span>)}</div>
      <figcaption className="cv-chart-read" aria-live="polite">
        {hot !== null ? (
          <><b>{labels[hot]}</b>{series.map((s, k) => <span key={k}>{names?.[k] ? `${names[k]} ` : ''}{usd(s[hot] || 0)}</span>)}</>
        ) : names && names.length > 1 ? (
          names.map((nm, k) => <span key={nm} className="cv-key"><i style={{ background: k === 0 ? 'var(--viz-muted)' : 'var(--invest)' }} />{nm}</span>)
        ) : <span className="muted">Point at a column for its amount.</span>}
      </figcaption>
    </figure>
  )
}

/** Ring with the biggest slices named beside it. */
export function Donut({ rows, total, label }: { rows: Slice[]; total: number; label: string }) {
  const [hot, setHot] = useState<number | null>(null)
  const sum = rows.reduce((a, r) => a + Math.max(0, r.cents), 0)
  if (!sum) return <p className="cv-chart-empty muted">Nothing to show yet.</p>
  const top = rows.slice(0, 8)
  const rest = rows.slice(8).reduce((a, r) => a + Math.max(0, r.cents), 0)
  const shown: Slice[] = rest ? [...top, { label: `${rows.length - 8} more`, cents: rest }] : top
  const R = 70, C = 2 * Math.PI * R
  let at = 0
  const h = hot !== null ? shown[hot] : null
  return (
    <div className="cv-donut">
      <svg viewBox="0 0 180 180" role="img" aria-label={label}>
        <g transform="rotate(-90 90 90)">
          {shown.map((r, i) => {
            const len = (Math.max(0, r.cents) / sum) * C
            const el = (
              <circle key={r.label} cx="90" cy="90" r={R} fill="none" stroke={seriesColor(i)} strokeWidth={hot === i ? 26 : 22}
                strokeDasharray={`${Math.max(0, len - 1.5)} ${C}`} strokeDashoffset={-at}
                onMouseEnter={() => setHot(i)} onMouseLeave={() => setHot(null)} />
            )
            at += len
            return el
          })}
        </g>
        <text x="90" y="86" textAnchor="middle" className={`cv-donut-big${h ? '' : ' cv-usd-svg'}`}>{h ? `${((h.cents / sum) * 100).toFixed(1)}%` : compact(total)}</text>
        <text x="90" y="106" textAnchor="middle" className="cv-donut-small">{h ? h.label.slice(0, 18) : 'total'}</text>
      </svg>
      <ul className="cv-legend">
        {shown.map((r, i) => (
          <li key={r.label} onMouseEnter={() => setHot(i)} onMouseLeave={() => setHot(null)} className={hot === i ? 'is-hot' : ''}>
            <i style={{ background: seriesColor(i) }} />
            <span className="cv-legend-name">
              {r.to ? <Link className="cv-row-link" to={r.to}>{r.label}</Link>
                : r.onPick ? <button className="cv-row-btn cv-legend-btn" onClick={r.onPick}>{r.label}</button> : r.label}
            </span>
            <span className="cv-num">{((r.cents / sum) * 100).toFixed(1)}%</span>
          </li>
        ))}
      </ul>
    </div>
  )
}

/** Value over time, with what you put in as a second, quieter line. */
export function Line({ points, height = 220, goal }: {
  points: { x: string; a: number; b?: number }[]; height?: number; goal?: number
}) {
  const id = useId()
  const [hot, setHot] = useState<number | null>(null)
  if (points.length < 2) return <p className="cv-chart-empty muted">The chart starts once Conviction has seen two days. It records your value every day it syncs.</p>
  const W = 640, H = height, pad = 2
  const vals = points.flatMap((p) => [p.a, p.b ?? p.a]).concat(goal ? [goal] : [])
  const hi = Math.max(...vals), lo = Math.min(...vals)
  const max = hi + (hi - lo) * 0.08, min = Math.max(0, lo - (hi - lo) * 0.15)
  const x = (i: number) => (i / (points.length - 1)) * W
  const y = (v: number) => H - pad - ((v - min) / (max - min || 1)) * (H - pad - 12)
  const path = (k: 'a' | 'b') => points.map((p, i) => `${i ? 'L' : 'M'}${x(i).toFixed(1)},${y((k === 'a' ? p.a : p.b) ?? 0).toFixed(1)}`).join('')
  const hasB = points.some((p) => p.b !== undefined)
  const p = hot !== null ? points[hot] : points[points.length - 1]
  return (
    <figure className="cv-chart">
      <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label="Line chart" preserveAspectRatio="none"
        onMouseLeave={() => setHot(null)}
        onMouseMove={(e) => {
          const r = (e.currentTarget as SVGSVGElement).getBoundingClientRect()
          setHot(Math.round(((e.clientX - r.left) / r.width) * (points.length - 1)))
        }}>
        <defs>
          <linearGradient id={id} x1="0" x2="0" y1="0" y2="1">
            <stop offset="0" stopColor="var(--invest)" stopOpacity="0.18" />
            <stop offset="1" stopColor="var(--invest)" stopOpacity="0" />
          </linearGradient>
        </defs>
        <line x1="0" x2={W} y1={H - pad} y2={H - pad} className="cv-axis" />
        {goal ? <line x1="0" x2={W} y1={y(goal)} y2={y(goal)} className="cv-goal-line" /> : null}
        <path d={`${path('a')}L${W},${H - pad}L0,${H - pad}Z`} fill={`url(#${id})`} />
        {hasB && <path d={path('b')} className="cv-line-b" />}
        <path d={path('a')} className="cv-line-a" />
        {hot !== null && <line x1={x(hot)} x2={x(hot)} y1="0" y2={H - pad} className="cv-cursor" />}
      </svg>
      <div className="cv-ticks cv-ticks-ends" aria-hidden="true"><span>{points[0].x}</span><span>{points[points.length - 1].x}</span></div>
      <figcaption className="cv-chart-read">
        <b>{p.x}</b>
        <span className="cv-key"><i style={{ background: 'var(--invest)' }} />{usd(p.a)}</span>
        {p.b !== undefined && <span className="cv-key"><i style={{ background: 'var(--viz-muted)' }} />{usd(p.b)}</span>}
      </figcaption>
    </figure>
  )
}

/** A horizontal bar per row, for "now vs target" and gains. */
export function Meter({ now, target }: { now: number; target?: number }) {
  const w = Math.max(0, Math.min(100, now))
  return (
    <span className="cv-meter" aria-hidden="true">
      <span className="cv-meter-fill" style={{ transform: `scaleX(${w / 100})` }} />
      {target !== undefined && target > 0 && <span className="cv-meter-target" style={{ left: `${Math.min(100, target)}%` }} />}
    </span>
  )
}
