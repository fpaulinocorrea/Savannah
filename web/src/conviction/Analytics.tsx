import { useSearchParams } from 'react-router-dom'
import { cv, monthLabel, pct, tone, usd, type Position } from './cvApi'
import { useCv } from './ConvictionApp'
import { Bars, Donut, Line, Meter } from './Charts'
import { Failed, GainCell, gainPair, Head, Loading, Panel, Stat, Tabs, useLoad, usePctGains, Welcome } from './Parts'

type Tab = 'diversification' | 'dividends' | 'growth'

function Diversification() {
  const { account } = useCv()
  const { data, error, reload } = useLoad(() => cv.overview(account), [account])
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
        {c.categories.some((x) => x.label !== 'No category') && <Panel title="Categories"><Donut rows={c.categories} total={total} label="By category" /></Panel>}
      </div>
    </div>
  )
}

function DividendAnalytics() {
  const { account, status } = useCv()
  const { data, error, reload } = useLoad(() => cv.dividends(account), [account])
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

function Growth() {
  const { account } = useCv()
  const { data, error, reload } = useLoad(() => cv.growth(account), [account])
  const [showPct] = usePctGains()
  if (error) return <Failed error={error} retry={reload} />
  if (!data) return <Loading />
  const size = (p: Position) => (showPct ? p.gain_pct ?? 0 : p.gain_cents ?? 0)
  const perf = data.holdings.filter((p: Position) => p.gain_cents !== null && !p.is_cash).sort((a, b) => size(b) - size(a))
  const maxAbs = Math.max(showPct ? 0.01 : 1, ...perf.map((p) => Math.abs(size(p))))
  const t = data.totals
  return (
    <div className="cv-dash">
      <div className="cv-stats">
        <Stat label="Value" value={usd(t.value_cents)} />
        <Stat label="Unrealized" value={<span className={tone(t.unrealized_cents)}>{gainPair(t.unrealized_cents, t.unrealized_pct, showPct)[0]}</span>} sub={gainPair(t.unrealized_cents, t.unrealized_pct, showPct)[1]} subTone={tone(t.unrealized_pct)} />
        <Stat label="Dividends" value={usd(t.dividends_cents, { sign: true })} />
        <Stat label="Yearly return (IRR)" value={<span className={tone(t.irr_pct)}>{pct(t.irr_pct, true)}</span>} />
      </div>
      <Panel title="Portfolio value">
        <Line points={data.history.map((h) => ({ x: new Date(h.day + 'T12:00').toLocaleDateString(undefined, { month: 'short', day: 'numeric', year: '2-digit' }), a: h.value_cents, b: h.invested_cents }))} />
        <p className="muted small">Blue is value, grey is what you put in. Conviction records both every day it syncs, so this line grows from the day you connected.</p>
      </Panel>
      <Panel title="Holdings performance">
        <ul className="cv-perf">
          {perf.map((p) => {
            const g = p.gain_cents ?? 0
            return (
              <li key={p.id}>
                <span className="cv-ticker">{p.ticker || p.name}</span>
                <span className="cv-perf-track">
                  <span className={`cv-perf-bar ${g >= 0 ? 'is-up' : 'is-down'}`} style={{ transform: `scaleX(${Math.abs(size(p)) / maxAbs})` }} />
                </span>
                <span className={`cv-num ${tone(g)}`}><GainCell cents={g} pct={p.gain_pct} /></span>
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
  if (status.links.length === 0 && !status.has_assets) return <Welcome />
  return (
    <div className="cv-page">
      <Head title="Analytics">
        <Tabs label="Analytics" value={tab}
          onChange={(v) => { const p = new URLSearchParams(params); p.set('tab', v); setParams(p) }}
          options={[{ id: 'diversification', label: 'Diversification' }, { id: 'dividends', label: 'Dividends' }, { id: 'growth', label: 'Growth' }]} />
      </Head>
      {tab === 'dividends' ? <DividendAnalytics /> : tab === 'growth' ? <Growth /> : <Diversification />}
    </div>
  )
}
