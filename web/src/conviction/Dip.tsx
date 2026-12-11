import { useEffect, useMemo, useState } from 'react'
import { SlidersHorizontal } from 'lucide-react'
import type { ApiError } from '../api'
import { Link, useSearchParams } from 'react-router-dom'
import { cv, pct, usd, type DipRow } from './cvApi'
import { useCv } from './ConvictionApp'
import { Failed, Head, Loading, Panel, Welcome, useLoad } from './Parts'

const WINDOWS = ['10', '50', '100', '200'] as const
type W = (typeof WINDOWS)[number]
const PAGES = [25, 50, 100]

const ABOUT = 'Holdings whose price has dropped below their average price over the last 10, 50, 100 or 200 trading days. '
  + 'A dip can be a bargain, but price is only one of many things to weigh before you buy. Cash, bonds and your own assets are left out.'

/** Arrow and size of the gap between today's price and the average. */
function Gap({ v }: { v: number | null }) {
  if (v === null) return <span className="muted" title="Not enough price history yet">—</span>
  const up = v >= 0
  return (
    <span className={up ? 'cv-up' : 'cv-down'} aria-label={`${up ? 'above' : 'below'} by ${pct(Math.abs(v))}`}>
      <span aria-hidden="true">{up ? '▲' : '▼'} </span>{pct(Math.abs(v))}
    </span>
  )
}

/** Columns hanging below zero, deepest dip first. Point at one for its figure. */
function DipChart({ rows, w }: { rows: DipRow[]; w: W }) {
  const [hot, setHot] = useState<number | null>(null)
  const dips = rows.filter((r) => (r.vs_sma[w] ?? 0) < 0).sort((a, b) => (a.vs_sma[w] ?? 0) - (b.vs_sma[w] ?? 0)).slice(0, 24)
  if (!dips.length) return <p className="cv-chart-empty muted">Nothing is below its {w}-day average right now.</p>
  const deepest = Math.abs(dips[0].vs_sma[w] ?? 0)
  const step = deepest > 40 ? 10 : deepest > 20 ? 5 : deepest > 8 ? 2 : 1
  const floor = Math.ceil(deepest / step) * step
  const ticks = Array.from({ length: floor / step + 1 }, (_, i) => -i * step)
  const W_ = 640, H = 220, left = 44, top = 6
  const band = (W_ - left) / dips.length
  const barW = Math.min(64, band * 0.6)
  const y = (v: number) => top + (Math.abs(v) / floor) * (H - top - 4)
  const h = hot !== null ? dips[hot] : null
  return (
    <figure className="cv-chart cv-dip-chart">
      <svg viewBox={`0 0 ${W_} ${H}`} role="img" aria-label={`How far each holding is below its ${w}-day average`}>
        {ticks.map((t) => (
          <g key={t}>
            <line x1={left} x2={W_} y1={y(t)} y2={y(t)} className={t === 0 ? 'cv-axis' : 'cv-grid'} />
            <text x={left - 6} y={y(t) + 4} className="cv-dip-tick">{t === 0 ? '0%' : `−${-t}%`}</text>
          </g>
        ))}
        {dips.map((r, i) => {
          const v = r.vs_sma[w] ?? 0
          return (
            <g key={r.id} onMouseEnter={() => setHot(i)} onMouseLeave={() => setHot(null)}>
              <rect x={left + i * band} y={0} width={band} height={H} fill="transparent" />
              <rect x={left + i * band + (band - barW) / 2} y={y(0)} width={barW} height={Math.max(1, y(v) - y(0))} rx="3"
                className="cv-dip-bar" opacity={hot === null || hot === i ? 1 : 0.45} />
            </g>
          )
        })}
      </svg>
      <div className="cv-ticks" aria-hidden="true" style={{ paddingLeft: `${(left / W_) * 100}%` }}>
        {dips.map((r) => <span key={r.id}>{r.ticker || r.name}</span>)}
      </div>
      <figcaption className="cv-chart-read" aria-live="polite">
        {h ? <><b>{h.ticker || h.name}</b><span>{usd(Math.round(h.price * 100), { whole: false })}</span><span className="cv-down">{pct(h.vs_sma[w], true)} vs the {w}-day average</span></>
          : <span className="muted">Point at a column for its figure.</span>}
      </figcaption>
    </figure>
  )
}

type Col = { key: string; label: string; num?: boolean; sort: (r: DipRow) => number | string; cell: (r: DipRow) => React.ReactNode }
const COLS: Col[] = [
  { key: 'asset', label: 'Asset', sort: (r) => (r.ticker || r.name).toLowerCase(),
    cell: (r) => <><Link to={`/conviction/holdings/${encodeURIComponent(r.id)}`} className="cv-ticker cv-row-link" title={r.name}>{r.name || r.ticker}</Link><small className="muted">{r.ticker || r.kind}{r.category ? ` · ${r.category}` : ''}</small></> },
  { key: 'price', label: 'Current price', num: true, sort: (r) => r.price, cell: (r) => usd(Math.round(r.price * 100), { whole: false }) },
  ...WINDOWS.map((w): Col => ({ key: w, label: `Current vs ${w}D SMA`, num: true, sort: (r) => r.vs_sma[w] ?? 999, cell: (r) => <Gap v={r.vs_sma[w]} /> })),
]

export default function Dip() {
  const { status, account } = useCv()
  const [params, setParams] = useSearchParams()
  const w = (WINDOWS as readonly string[]).includes(params.get('sma') || '') ? (params.get('sma') as W) : '200'
  const hideNoAlloc = params.get('alloc') === '1'
  const find = params.get('q') || ''
  const sortKey = params.get('sort') || 'asset'
  const desc = params.get('dir') === 'desc'
  const [per, setPer] = useState(25)
  const [page, setPage] = useState(0)
  const { data, error, reload } = useLoad(() => cv.dip(account), [account])
  const set = (kv: Record<string, string>) => {
    const p = new URLSearchParams(params)
    for (const [k, v] of Object.entries(kv)) { if (v) p.set(k, v); else p.delete(k) }
    setParams(p, { replace: true })
    setPage(0)
  }

  // Symbols you left out of this page: saved on the server, changed here at once so the boxes feel instant.
  const [out, setOut] = useState<Set<string>>(new Set())
  const [picking, setPicking] = useState(false)
  const [saveError, setSaveError] = useState('')
  useEffect(() => { if (data) setOut(new Set(data.holdings.filter((r) => r.excluded).map((r) => r.id))) }, [data])
  const leaveOut = (ids: string[], excluded: boolean) => {
    const before = out
    const next = new Set(out)
    ids.forEach((id) => (excluded ? next.add(id) : next.delete(id)))
    setOut(next)
    setSaveError('')
    cv.setDipExcluded(ids, excluded).catch((e: ApiError) => { setOut(before); setSaveError(e.message) })
  }

  const shown = useMemo(() => (data?.holdings ?? []).filter((r) => !out.has(r.id) && (!hideNoAlloc || r.target_pct > 0)), [data, hideNoAlloc, out])
  const rows = useMemo(() => {
    const col = COLS.find((c) => c.key === sortKey) ?? COLS[0]
    const f = find.toLowerCase()
    return shown
      .filter((r) => !f || r.ticker.toLowerCase().includes(f) || r.name.toLowerCase().includes(f))
      .sort((a, b) => {
        const x = col.sort(a), y = col.sort(b)
        const r = typeof x === 'string' ? x.localeCompare(String(y)) : x - (y as number)
        return desc ? -r : r
      })
  }, [shown, sortKey, desc, find])

  if (status.links.length === 0 && !status.has_assets) return <Welcome />
  if (error) return <Failed error={error} retry={reload} />
  if (!data) return <Loading />
  const pages = Math.max(1, Math.ceil(rows.length / per))
  const at = Math.min(page, pages - 1)
  const slice = rows.slice(at * per, at * per + per)

  return (
    <div className="cv-page">
      <Head title="Find the dip" />
      <Panel>
        <div className="cv-toolbar cv-dip-tools">
          <div>
            <p className="muted cv-dip-sub">Portfolio holdings whose value has fallen recently <span className="cv-info" tabIndex={0} title={ABOUT} aria-label={ABOUT}>ⓘ</span></p>
          </div>
          <div className="cv-head-tools">
            <label className="cv-dip-vs">
              <span className="muted small">Current price vs</span>
              <select className="cv-select" value={w} onChange={(e) => set({ sma: e.target.value === '200' ? '' : e.target.value })}>
                {WINDOWS.map((n) => <option key={n} value={n}>Average for {n} days ({n}D SMA)</option>)}
              </select>
            </label>
            <label className="cv-check" title="Hide the holdings whose target share is 0% in Rebalancing">
              <input type="checkbox" checked={hideNoAlloc} onChange={(e) => set({ alloc: e.target.checked ? '1' : '' })} />
              Hide no allocation
            </label>
            <button className="btn btn-small" aria-expanded={picking} aria-controls="cv-dip-pick" onClick={() => setPicking(!picking)}>
              <SlidersHorizontal size={16} aria-hidden="true" /> Leave out{out.size ? ` (${out.size})` : ''}
            </button>
          </div>
        </div>
        {picking && (
          <fieldset id="cv-dip-pick" className="cv-dip-pick">
            <legend>Tick the symbols you don’t want on this page. Saved for every account.</legend>
            <div className="cv-dip-pick-list">
              {[...data.holdings].sort((a, b) => (a.ticker || a.name).localeCompare(b.ticker || b.name)).map((r) => (
                <label key={r.id} className="cv-check" title={r.name}>
                  <input type="checkbox" checked={out.has(r.id)} onChange={(e) => leaveOut([r.id], e.target.checked)} />
                  <span><b>{r.ticker || r.name}</b>{r.ticker && <small className="muted"> {r.name}</small>}</span>
                </label>
              ))}
            </div>
            <div className="cv-dip-pick-foot">
              {out.size > 0 && <button className="btn btn-small" onClick={() => leaveOut([...out], false)}>Bring all back</button>}
              <button className="btn btn-small" onClick={() => setPicking(false)}>Done</button>
            </div>
          </fieldset>
        )}
        {saveError && <p className="cv-banner" role="alert">Couldn’t save that: {saveError}</p>}
        <DipChart rows={shown} w={w} />
      </Panel>
      <Panel>
        <div className="cv-toolbar">
          <span />
          <input className="cv-search" type="search" placeholder="Search…" value={find} onChange={(e) => set({ q: e.target.value })} aria-label="Find a holding" />
        </div>
        {rows.length === 0 ? (
          <p className="cv-state muted">{data.holdings.length ? out.size ? 'Nothing matches. Clear the search, untick Hide no allocation, or bring back symbols you left out.' : 'Nothing matches. Clear the search or untick Hide no allocation.' : 'No holdings with a price yet. They come in with the first sync.'}</p>
        ) : (
          <>
            <div className="cv-table-wrap">
              <table className="cv-table cv-table-sort cv-dip-table">
                <thead>
                  <tr>
                    {COLS.map((c) => (
                      <th key={c.key} className={`${c.num ? 'num' : ''}${c.key === w ? ' is-picked' : ''}`} aria-sort={sortKey === c.key ? (desc ? 'descending' : 'ascending') : 'none'}>
                        <button onClick={() => set({ sort: c.key === 'asset' ? '' : c.key, dir: sortKey === c.key && !desc ? 'desc' : '' })}>
                          {c.label}{sortKey === c.key ? (desc ? ' ↓' : ' ↑') : ''}
                        </button>
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {slice.map((r) => <tr key={r.id}>{COLS.map((c) => <td key={c.key} className={`${c.num ? 'num' : ''}${c.key === w ? ' is-picked' : ''}`}>{c.cell(r)}</td>)}</tr>)}
                </tbody>
              </table>
            </div>
            <div className="cv-pager cv-dip-pager">
              <select className="cv-select" value={per} onChange={(e) => { setPer(Number(e.target.value)); setPage(0) }} aria-label="Rows a page">
                {PAGES.map((n) => <option key={n} value={n}>{n}</option>)}
              </select>
              <span className="muted small">See {at * per + 1}–{at * per + slice.length} from {rows.length}</span>
              {pages > 1 && (
                <span className="cv-pager-go">
                  <button className="btn btn-small" disabled={at === 0} onClick={() => setPage(at - 1)}>Previous</button>
                  <button className="btn btn-small" disabled={at >= pages - 1} onClick={() => setPage(at + 1)}>Next</button>
                </span>
              )}
            </div>
          </>
        )}
      </Panel>
    </div>
  )
}
