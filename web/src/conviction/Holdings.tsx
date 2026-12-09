import { useMemo } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { cv, pct, qty, tone, usd, type Position } from './cvApi'
import { useCv } from './ConvictionApp'
import { Meter } from './Charts'
import { Failed, GainCell, gainPair, Head, Loading, Panel, Stat, Tabs, useLoad, usePctGains, Welcome } from './Parts'

type Tab = 'general' | 'dividends' | 'profit'
type Col = { key: string; label: string; num?: boolean; sort: (p: Position) => number | string; cell: (p: Position) => React.ReactNode }

const name: Col = {
  key: 'name', label: 'Holding', sort: (p) => (p.ticker || p.name).toLowerCase(),
  cell: (p) => <>{p.id.startsWith('asset:') ? <b className="cv-ticker">{p.name}</b> : <Link to={`/conviction/holdings/${encodeURIComponent(p.id)}`} className="cv-ticker cv-row-link">{p.ticker || p.name}</Link>}<small className="muted">{p.ticker ? p.name : p.kind}</small></>,
}
const value: Col = { key: 'value', label: 'Value', num: true, sort: (p) => p.value_cents, cell: (p) => usd(p.value_cents) }
const weight: Col = { key: 'weight', label: 'Share', num: true, sort: (p) => p.weight_pct, cell: (p) => <>{pct(p.weight_pct)}<Meter now={p.weight_pct} /></> }

const COLS: Record<Tab, Col[]> = {
  general: [
    name,
    { key: 'kind', label: 'Kind', sort: (p) => p.kind, cell: (p) => p.kind },
    { key: 'acct', label: 'Account', sort: (p) => p.accounts.join(), cell: (p) => p.accounts.join(', ') },
    { key: 'qty', label: 'Quantity', num: true, sort: (p) => p.quantity, cell: (p) => qty(p.quantity) },
    { key: 'price', label: 'Price', num: true, sort: (p) => p.price, cell: (p) => usd(Math.round(p.price * 100), { whole: false }) },
    { key: 'day', label: 'Today', num: true, sort: (p) => p.day_change_pct ?? -999, cell: (p) => <span className={tone(p.day_change_pct)}>{pct(p.day_change_pct, true)}</span> },
    value, weight,
  ],
  dividends: [
    name,
    { key: 'freq', label: 'Pays', sort: (p) => p.frequency, cell: (p) => p.frequency || '' },
    { key: 'annual', label: 'A year', num: true, sort: (p) => p.annual_income_cents, cell: (p) => (p.annual_income_cents ? usd(p.annual_income_cents) : '') },
    { key: 'yield', label: 'Yield', num: true, sort: (p) => p.yield_pct, cell: (p) => (p.yield_pct ? pct(p.yield_pct) : '') },
    { key: 'yoc', label: 'Yield on cost', num: true, sort: (p) => p.yield_on_cost_pct, cell: (p) => (p.yield_on_cost_pct ? pct(p.yield_on_cost_pct) : '') },
    { key: 'recv', label: 'Received', num: true, sort: (p) => p.dividends_cents, cell: (p) => (p.dividends_cents ? usd(p.dividends_cents) : '') },
    value,
  ],
  profit: [
    name,
    { key: 'avg', label: 'Average cost', num: true, sort: (p) => p.avg_cost ?? 0, cell: (p) => (p.avg_cost === null ? '' : usd(Math.round(p.avg_cost * 100), { whole: false })) },
    { key: 'cost', label: 'Invested', num: true, sort: (p) => p.cost_cents, cell: (p) => (p.has_cost ? usd(p.cost_cents) : <span className="muted">not shared</span>) },
    value,
    { key: 'gain', label: 'Gain', num: true, sort: (p) => p.gain_cents ?? 0, cell: (p) => <span className={tone(p.gain_cents)}>{p.gain_cents === null ? '' : <GainCell cents={p.gain_cents} pct={p.gain_pct} />}</span> },
    { key: 'gainpct', label: 'Gain %', num: true, sort: (p) => p.gain_pct ?? -999, cell: (p) => <span className={tone(p.gain_pct)}>{pct(p.gain_pct, true)}</span> },
    { key: 'div', label: 'Total profit', num: true, sort: (p) => p.profit_cents,
      cell: (p) => <span className={tone(p.profit_cents)} title="Gain on what you hold, plus sales and dividends, against everything you paid for it"><GainCell cents={p.profit_cents} pct={p.profit_pct} /></span> },
  ],
}

export default function Holdings() {
  const { status, account } = useCv()
  const [params, setParams] = useSearchParams()
  const tab = (params.get('tab') as Tab) || 'general'
  const sortKey = params.get('sort') || 'value'
  const desc = params.get('dir') !== 'asc'
  const find = params.get('q') || ''
  const kind = params.get('kind') || ''
  const { data, error, reload } = useLoad(() => cv.holdings(account), [account])
  const [showPct] = usePctGains()
  const setMany = (kv: Record<string, string>) => {
    const p = new URLSearchParams(params)
    for (const [k, v] of Object.entries(kv)) { if (v) p.set(k, v); else p.delete(k) }
    setParams(p, { replace: true })
  }
  const set = (k: string, v: string) => setMany({ [k]: v })

  const cols = COLS[tab]
  const rows = useMemo(() => {
    if (!data) return []
    const col = cols.find((c) => c.key === sortKey) ?? value
    const f = find.toLowerCase()
    return data.holdings
      .filter((p) => (!kind || p.kind === kind) && (!f || p.ticker.toLowerCase().includes(f) || p.name.toLowerCase().includes(f)))
      .sort((a, b) => {
        const x = col.sort(a), y = col.sort(b)
        const r = typeof x === 'string' ? x.localeCompare(String(y)) : x - (y as number)
        return desc ? -r : r
      })
  }, [data, cols, sortKey, desc, find, kind])

  if (status.links.length === 0 && !status.has_assets) return <Welcome />
  if (error) return <Failed error={error} retry={reload} />
  if (!data) return <Loading />
  const kinds = [...new Set(data.holdings.map((p) => p.kind))]
  const t = data.totals

  return (
    <div className="cv-page">
      <Head title="Holdings">
        <input className="cv-search" type="search" placeholder="Find a holding" value={find} onChange={(e) => set('q', e.target.value)} aria-label="Find a holding" />
      </Head>
      <div className="cv-stats">
        <Stat label="Value" value={usd(t.value_cents)} sub={`${usd(t.invested_cents)} invested`} />
        <Stat label="Unrealized gain" value={<span className={tone(t.unrealized_cents)}>{gainPair(t.unrealized_cents, t.unrealized_pct, showPct)[0]}</span>} sub={gainPair(t.unrealized_cents, t.unrealized_pct, showPct)[1]} subTone={tone(t.unrealized_pct)} />
        <Stat label="Cash" value={usd(t.cash_cents)} sub={t.value_cents ? `${pct((t.cash_cents / t.value_cents) * 100)} of the portfolio` : undefined} />
        <Stat label="Dividends received" value={usd(t.dividends_cents)} sub={t.since ? 'in Plaid’s history' : undefined} />
      </div>
      <Panel>
        <div className="cv-toolbar">
          <Tabs label="Columns" value={tab} onChange={(v) => set('tab', v === 'general' ? '' : v)}
            options={[{ id: 'general', label: 'General' }, { id: 'dividends', label: 'Dividends' }, { id: 'profit', label: 'Profit' }]} />
          <div className="cv-chips" role="group" aria-label="Kind">
            <button className={!kind ? 'is-on' : ''} onClick={() => set('kind', '')}>All</button>
            {kinds.map((k) => <button key={k} className={kind === k ? 'is-on' : ''} onClick={() => set('kind', k)}>{k}</button>)}
          </div>
        </div>
        {rows.length === 0 ? (
          <p className="cv-state muted">{data.holdings.length ? 'Nothing matches. Clear the search or pick All.' : 'No holdings yet. They come in with the first sync.'}</p>
        ) : (
          <div className="cv-table-wrap">
            <table className="cv-table cv-table-sort">
              <thead>
                <tr>
                  {cols.map((c) => (
                    <th key={c.key} className={c.num ? 'num' : ''} aria-sort={sortKey === c.key ? (desc ? 'descending' : 'ascending') : 'none'}>
                      <button onClick={() => setMany({ sort: c.key, dir: sortKey === c.key && desc ? 'asc' : '' })}>
                        {c.label}{sortKey === c.key ? (desc ? ' ↓' : ' ↑') : ''}
                      </button>
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {rows.map((p) => <tr key={p.id}>{cols.map((c) => <td key={c.key} className={c.num ? 'num' : ''}>{c.cell(p)}</td>)}</tr>)}
              </tbody>
            </table>
          </div>
        )}
      </Panel>
    </div>
  )
}
