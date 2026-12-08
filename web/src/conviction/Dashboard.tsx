import { Link } from 'react-router-dom'
import { cv, monthLabel, pct, tone, usd, type Position } from './cvApi'
import { useCv } from './ConvictionApp'
import { Bars, Donut, Line, Meter, seriesColor } from './Charts'
import { Failed, Loading, Panel, Stat, useLoad, Welcome } from './Parts'

function Movers({ title, rows }: { title: string; rows: Position[] }) {
  return (
    <Panel title={title}>
      {rows.length === 0 ? (
        <p className="muted small">Shows up after the second day Conviction syncs prices.</p>
      ) : (
        <ul className="cv-movers">
          {rows.map((p) => (
            <li key={p.id}>
              <span className="cv-ticker">{p.ticker || p.name.slice(0, 6)}</span>
              <span className="cv-movers-name">{p.name}<small className="muted">{usd(p.value_cents)}</small></span>
              <span className={`cv-num ${tone(p.day_change_pct)}`}>{pct(p.day_change_pct, true)}<small>{usd(p.day_change_cents ?? 0, { sign: true })}</small></span>
            </li>
          ))}
        </ul>
      )}
    </Panel>
  )
}

export default function Dashboard() {
  const { status, account } = useCv()
  const { data, error, reload } = useLoad(() => cv.overview(account), [account])
  if (status.links.length === 0 && !status.has_assets) return <Welcome />
  if (error) return <Failed error={error} retry={reload} />
  if (!data) return <Loading rows={4} />
  const t = data.totals
  const keep = account ? `?account=${encodeURIComponent(account)}` : ''
  const last12 = data.income_months.slice(-12)
  const prev12 = data.income_months.slice(0, 12)
  const thisYear = new Date().getFullYear()
  const byMonth = (y: number) => Array.from({ length: 12 }, (_, m) => data.income_months.find((r) => r.month === `${y}-${String(m + 1).padStart(2, '0')}`)?.cents ?? 0)
  const received12 = last12.reduce((a, r) => a + r.cents, 0)
  const prevReceived = prev12.reduce((a, r) => a + r.cents, 0)
  const future = data.future_months.reduce((a, r) => a + r.cents, 0)
  const g = data.goal

  return (
    <div className="cv-dash">
      <div className="cv-stats">
        <Stat label="Value" value={usd(t.value_cents)} sub={`${usd(t.invested_cents)} invested`} />
        <Stat label="Total profit" value={<span className={tone(t.profit_cents)}>{usd(t.profit_cents, { sign: true })}</span>}
          sub={<>{pct(t.profit_pct, true)}{t.day_change_cents ? `, ${usd(t.day_change_cents, { sign: true })} today` : ''}</>}
          subTone={tone(t.profit_pct)} />
        <Stat label="Passive income" value={`${pct(t.yield_pct)}`} sub={`${usd(t.annual_income_cents)} a year`} />
        <Stat label="Yearly return (IRR)" value={<span className={tone(t.irr_pct)}>{pct(t.irr_pct, true)}</span>}
          sub={t.since ? `since ${new Date(t.since + 'T12:00').toLocaleDateString(undefined, { month: 'short', year: 'numeric' })}` : 'needs transactions'} />
      </div>

      <Panel title="Portfolio" className="cv-portfolio"
        action={<Link className="cv-more" to={(data.groups.length ? '/conviction/rebalance' : '/conviction/holdings') + keep}>{data.groups.length ? 'Categories' : 'All holdings'}</Link>}>
        <div className="cv-portfolio-body">
          <Donut rows={data.groups.length ? data.groups.map((x) => ({ label: x.name, cents: x.value_cents })) : data.composition.holdings} total={t.value_cents} label="Portfolio make-up" />
          <div className="cv-table-wrap">
            <table className="cv-table">
              <thead><tr><th>Name</th><th className="num">Value / invested</th><th className="num">Gain</th><th className="num">Allocation</th></tr></thead>
              <tbody>
                {data.groups.length
                  ? data.groups.map((x, i) => (
                    <tr key={x.name}>
                      <td><span className="cv-swatch" style={{ background: seriesColor(i) }} /><b>{x.name}</b><small className="muted">{x.items} {x.items === 1 ? 'item' : 'items'}</small></td>
                      <td className="num">{usd(x.value_cents)}<small className="muted">{usd(x.cost_cents)}</small></td>
                      <td className={`num ${tone(x.gain_cents)}`}>{usd(x.gain_cents, { sign: true })}<small>{pct(x.gain_pct, true)}</small></td>
                      <td className="num">{pct(x.now_pct)}<small className="muted">{x.target_pct !== null ? `target ${pct(x.target_pct)}` : 'no target'}</small><Meter now={x.now_pct} target={x.target_pct ?? undefined} /></td>
                    </tr>
                  ))
                  : data.positions.map((p, i) => (
                    <tr key={p.id}>
                      <td><span className="cv-swatch" style={{ background: seriesColor(i) }} /><b>{p.ticker || p.name}</b><small className="muted">{p.ticker ? p.name : p.kind}</small></td>
                      <td className="num">{usd(p.value_cents)}<small className="muted">{usd(p.cost_cents)}</small></td>
                      <td className={`num ${tone(p.gain_cents)}`}>{p.gain_cents === null ? '' : usd(p.gain_cents, { sign: true })}<small>{pct(p.gain_pct, true)}</small></td>
                      <td className="num">{pct(p.weight_pct)}<Meter now={p.weight_pct} /></td>
                    </tr>
                  ))}
              </tbody>
            </table>
          </div>
        </div>
      </Panel>

      <div className="cv-grid-2">
        <Movers title="Top day gainers" rows={data.gainers} />
        <Movers title="Top day losers" rows={data.losers} />
      </div>

      <div className="cv-grid-2">
        <Panel title="Future payments" action={<Link className="cv-more" to={'/conviction/calendar' + keep}>Calendar</Link>}>
          <div className="cv-figs"><Stat label="Next 12 months" value={usd(future)} /><Stat label="Monthly" value={usd(Math.round(future / 12))} /></div>
          <Bars labels={data.future_months.map((m) => monthLabel(m.month))} series={[data.future_months.map((m) => m.cents)]} empty="No dividends in the last year to forecast from." />
        </Panel>
        <Panel title="Dividends received">
          <div className="cv-figs">
            <Stat label="12 trailing months" value={usd(received12)} />
            <Stat label="Change" value={<span className={tone(received12 - prevReceived)}>{prevReceived ? pct(((received12 - prevReceived) / prevReceived) * 100, true) : ''}</span>} />
          </div>
          <Bars labels={last12.map((m) => monthLabel(m.month))} series={[last12.map((m) => m.cents)]} empty="No dividends in the last 12 months." />
        </Panel>
      </div>

      <div className="cv-grid-2">
        <Panel title="Dividend growth">
          <Bars labels={Array.from({ length: 12 }, (_, m) => new Date(2000, m, 15).toLocaleDateString(undefined, { month: 'short' }))}
            series={[byMonth(thisYear - 1), byMonth(thisYear)]} names={[String(thisYear - 1), String(thisYear)]} empty="Needs a year of dividends." />
        </Panel>
        <Panel title="My goal" action={<Link className="cv-more" to={'/conviction/goal' + keep}>{g.goal_cents ? 'More' : 'Set a goal'}</Link>}>
          {g.goal_cents ? (
            <>
              <div className="cv-figs">
                <Stat label={g.kind === 'income' ? 'Yearly income' : 'Value'} value={pct(g.progress_pct)} sub={`${usd(g.current_cents)} of ${usd(g.goal_cents)}`} />
                <Stat label="Reached" value={g.reach_year ? (g.reach_year <= thisYear ? 'Now' : `in ${g.reach_year - thisYear} ${g.reach_year - thisYear === 1 ? 'year' : 'years'}`) : 'Not in 30 years'} sub={g.reach_year ? `by ${g.reach_year}` : 'raise the top-up'} />
              </div>
              <Line points={g.years.map((y) => ({ x: String(y.year), a: g.kind === 'income' ? y.income_cents : y.value_cents }))} goal={g.goal_cents} height={160} />
            </>
          ) : (
            <p className="muted">Pick a value or a yearly income to aim for. Conviction works out when you get there with your monthly top-up.</p>
          )}
        </Panel>
      </div>

      {data.upcoming.length > 0 && (
        <Panel title="Upcoming payments" action={<Link className="cv-more" to={'/conviction/calendar' + keep}>See all</Link>}>
          <ul className="cv-events">
            {data.upcoming.map((u, i) => {
              const d = new Date(u.date + 'T12:00')
              return (
                <li key={u.security_id + u.date + i}>
                  <span className="cv-date"><b>{d.getDate()}</b>{d.toLocaleDateString(undefined, { month: 'short' })}</span>
                  <span><b className="cv-ticker">{u.ticker || u.name}</b> <span className="muted">{u.ticker ? u.name : ''}</span></span>
                  <span className="cv-num">{usd(u.cents)}<small className="muted">estimated</small></span>
                </li>
              )
            })}
          </ul>
        </Panel>
      )}
    </div>
  )
}
