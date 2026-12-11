import { useSearchParams } from 'react-router-dom'
import { cv, monthLabel, pct, tone, usd, type Position } from './cvApi'
import { useCv } from './ConvictionApp'
import { Bars, Donut, Line, Meter } from './Charts'
import { Failed, Head, Loading, Panel, Stat, Tabs, useLoad, Welcome } from './Parts'

type Tab = 'diversification' | 'dividends' | 'growth'

function Diversification({ cat }: { cat: string }) {
  const { account } = useCv()
  const { data, error, reload } = useLoad(() => cv.overview(account, cat), [account, cat])
  if (error) return <Failed error={error} retry={reload} />
  if (!data) return <Loading />
  const c = data.composition
  const total = data.totals.value_cents
  return (
    <div className="cv-grid-2">
      <Panel title="All holdings">
        <ul className="cv-shares">
          {c.holdings.map((h) => (
            <li key={h.label}><span>{h.label}</span><span className="cv-num">{pct(total ? (h.cents / total) * 100 : 0)}</span><Meter now={total ? (h.cents / total) * 100 : 0} /></li>
          ))}
        </ul>
      </Panel>
      <div className="cv-stack">
        <Panel title="Asset classes"><Donut rows={c.kinds} total={total} label="By asset class" /></Panel>
        <Panel title="Accounts"><Donut rows={c.accounts} total={total} label="By account" /></Panel>
        {!cat && c.categories.some((x) => x.label !== 'No category') && <Panel title="Categories"><Donut rows={c.categories} total={total} label="By category" /></Panel>}
      </div>
    </div>
  )
}

function DividendAnalytics({ cat }: { cat: string }) {
  const { account, status } = useCv()
  const { data, error, reload } = useLoad(() => cv.dividends(account, cat), [account, cat])
  if (error) return <Failed error={error} retry={reload} />
  if (!data) return <Loading />
  const t = data.totals
  const tax = status.settings.tax_pct
  const before = tax < 100 ? t.annual_income_cents / (1 - tax / 100) : 0
  const payers = [...data.payers].sort((a, b) => b.annual_income_cents - a.annual_income_cents).slice(0, 20)
  const maxIncome = Math.max(1, ...payers.map((p) => p.annual_income_cents))
  return (
    <div className="cv-dash">
      <div className="cv-stats">
        <Stat label="Yield, after tax" value={pct(t.yield_pct)} sub={tax ? `${pct(t.value_cents - t.cash_cents ? (before / (t.value_cents - t.cash_cents)) * 100 : 0)} before ${tax}% tax` : 'set your tax in Settings'} />
        <Stat label="Yield on cost" value={pct(t.invested_cents ? (t.annual_income_cents / t.invested_cents) * 100 : 0)} sub="on what you paid" />
        <Stat label="Dividends a year" value={usd(t.annual_income_cents)} sub={`${usd(t.monthly_income_cents)} a month on average`} />
        <Stat label="Average yearly growth" value={<span className={tone(data.avg_growth_pct)}>{pct(data.avg_growth_pct, true)}</span>} sub="full calendar years in Plaid’s history" />
      </div>
      <Panel title="Current annual dividends">
        {payers.length === 0 ? <p className="muted">No holding paid a dividend in the last 12 months.</p> : (
          <div className="cv-table-wrap">
            <table className="cv-table">
              <thead><tr><th>Holding</th><th>Income a year</th><th className="num">Yield</th><th className="num">Yield on cost</th><th className="num">Pays</th></tr></thead>
              <tbody>
                {payers.map((p) => (
                  <tr key={p.id}>
                    <td><b className="cv-ticker">{p.ticker || p.name}</b><small className="muted">{p.ticker ? p.name : ''}</small></td>
                    <td className="cv-bar-cell"><span className="cv-num">{usd(p.annual_income_cents)}</span><Meter now={(p.annual_income_cents / maxIncome) * 100} /></td>
                    <td className="num">{pct(p.yield_pct)}</td>
                    <td className="num">{pct(p.yield_on_cost_pct)}</td>
                    <td className="num">{p.frequency}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Panel>
      <div className="cv-grid-2">
        <Panel title="Future payments, next 12 months">
          <Bars labels={data.future_months.map((m) => monthLabel(m.month))} series={[data.future_months.map((m) => m.cents)]} />
        </Panel>
        <Panel title="Received by year">
          <Bars labels={data.income_years.map((y) => String(y.year))} series={[data.income_years.map((y) => y.cents)]} />
        </Panel>
      </div>
      <Panel title="Received by month">
        <Bars labels={data.income_months.map((m) => monthLabel(m.month, true))} series={[data.income_months.map((m) => m.cents)]} />
      </Panel>
    </div>
  )
}

function Growth({ cat }: { cat: string }) {
  const { account } = useCv()
  const { data, error, reload } = useLoad(() => cv.growth(account, cat), [account, cat])
  if (error) return <Failed error={error} retry={reload} />
  if (!data) return <Loading />
  const perf = data.holdings.filter((p: Position) => p.gain_cents !== null && !p.is_cash).sort((a, b) => (b.gain_cents ?? 0) - (a.gain_cents ?? 0))
  const maxAbs = Math.max(1, ...perf.map((p) => Math.abs(p.gain_cents ?? 0)))
  const t = data.totals
  return (
    <div className="cv-dash">
      <div className="cv-stats">
        <Stat label="Value" value={usd(t.value_cents)} />
        <Stat label="Unrealized" value={<span className={tone(t.unrealized_cents)}>{usd(t.unrealized_cents, { sign: true })}</span>} sub={pct(t.unrealized_pct, true)} subTone={tone(t.unrealized_pct)} />
        <Stat label="Dividends" value={usd(t.dividends_cents, { sign: true })} />
        <Stat label="Yearly return (IRR)" value={<span className={tone(t.irr_pct)}>{pct(t.irr_pct, true)}</span>} />
      </div>
      {cat ? <Panel title="Portfolio value"><p className="muted small">Conviction keeps its daily values per account, not per category, so this line is for the whole portfolio only. Pick “Everything” to see it.</p></Panel> : <Panel title="Portfolio value">
        <Line points={data.history.map((h) => ({ x: new Date(h.day + 'T12:00').toLocaleDateString(undefined, { month: 'short', day: 'numeric', year: '2-digit' }), a: h.value_cents, b: h.invested_cents }))} />
        <p className="muted small">Blue is value, grey is what you put in. Conviction records both every day it syncs, so this line grows from the day you connected.</p>
      </Panel>}
      <Panel title="Holdings performance">
        <ul className="cv-perf">
          {perf.map((p) => {
            const g = p.gain_cents ?? 0
            return (
              <li key={p.id}>
                <span className="cv-ticker">{p.ticker || p.name}</span>
                <span className="cv-perf-track">
                  <span className={`cv-perf-bar ${g >= 0 ? 'is-up' : 'is-down'}`} style={{ transform: `scaleX(${Math.abs(g) / maxAbs})` }} />
                </span>
                <span className={`cv-num ${tone(g)}`}>{usd(g, { sign: true })}<small>{pct(p.gain_pct, true)}</small></span>
              </li>
            )
          })}
        </ul>
      </Panel>
    </div>
  )
}

export default function Analytics() {
  const { status } = useCv()
  const [params, setParams] = useSearchParams()
  const tab = (params.get('tab') as Tab) || 'diversification'
  // Snowball's "Choose a category": every tab then counts only that category's holdings
  const cat = params.get('cat') || ''
  const setParam = (k: string, v: string) => { const p = new URLSearchParams(params); if (v) p.set(k, v); else p.delete(k); setParams(p) }
  if (status.links.length === 0 && !status.has_assets) return <Welcome />
  return (
    <div className="cv-page">
      <Head title="Analytics">
        <Tabs label="Analytics" value={tab}
          onChange={(v) => setParam('tab', v)}
          options={[{ id: 'diversification', label: 'Diversification' }, { id: 'dividends', label: 'Dividends' }, { id: 'growth', label: 'Growth' }]} />
        {status.categories.length > 0 && (
          <select className="cv-select" value={cat} onChange={(e) => setParam('cat', e.target.value)} aria-label="Category">
            <option value="">Everything</option>
            {status.categories.map((c) => <option key={c.id} value={String(c.id)}>{c.name}</option>)}
            <option value="none">No category</option>
          </select>
        )}
      </Head>
      {tab === 'dividends' ? <DividendAnalytics key={cat} cat={cat} /> : tab === 'growth' ? <Growth key={cat} cat={cat} /> : <Diversification key={cat} cat={cat} />}
    </div>
  )
}
