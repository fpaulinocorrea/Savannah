import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { ChevronRight, DollarSign, Eye, EyeOff } from 'lucide-react'
import { cv, monthLabel, pct, tone, usd, type MonthCents, type Overview, type Position } from './cvApi'
import { useCv } from './ConvictionApp'
import { Bars, Donut, Line, Meter, seriesColor } from './Charts'
import { Failed, Loading, Panel, Stat, useLoad, Welcome } from './Parts'
import { useHiddenDollars } from './hideDollars'

const holdingLink = (p: { id: string }) => (p.id.startsWith('asset:') ? '' : `/conviction/holdings/${encodeURIComponent(p.id)}`)

/** Blur every figure in Conviction, for when someone is looking over your shoulder. Remembered on this device. */
export function useHiddenValues(): [boolean, () => void] {
  const [hidden, setHidden] = useState(() => localStorage.getItem('cv-hide') === '1')
  useEffect(() => {
    if (hidden) document.documentElement.dataset.cvHide = ''
    else delete document.documentElement.dataset.cvHide
  }, [hidden])
  return [hidden, () => { localStorage.setItem('cv-hide', hidden ? '0' : '1'); setHidden(!hidden) }]
}

function Movers({ title, rows }: { title: string; rows: Position[] }) {
  return (
    <Panel title={title}>
      {rows.length === 0 ? (
        <p className="muted small">Shows up after the second day Conviction has prices for.</p>
      ) : (
        <ul className="cv-movers">
          {rows.map((p) => (
            <li key={p.id}>
              <span className="cv-ticker">{holdingLink(p) ? <Link className="cv-row-link" to={holdingLink(p)}>{p.ticker || p.name.slice(0, 6)}</Link> : p.ticker || p.name.slice(0, 6)}</span>
              <span className="cv-movers-name">{p.name}<small className="muted">{usd(p.value_cents)}</small></span>
              <span className={`cv-num ${tone(p.day_change_pct)}`}>{pct(p.day_change_pct, true)}<small>{usd(p.day_change_cents ?? 0, { sign: true })}</small></span>
            </li>
          ))}
        </ul>
      )}
    </Panel>
  )
}

/** Categories (or holdings), and a click on a category shows what's in it. */
function Portfolio({ data, keep }: { data: Overview; keep: string }) {
  const [open, setOpen] = useState<string | null>(null)
  const t = data.totals
  const group = data.groups.find((g) => g.name === open) ?? null
  const byId = new Map(data.positions.map((p) => [p.id, p]))
  const holdings = group ? group.ids.map((id) => byId.get(id)).filter((p): p is Position => !!p) : data.groups.length ? [] : data.positions.slice(0, 12)
  // the legend opens what it names: a holding's page, or a category's holdings
  const donut = group || !data.groups.length
    ? (group ? holdings : data.positions).map((p) => ({ label: p.ticker || p.name, cents: p.value_cents, to: holdingLink(p) || undefined }))
    : data.groups.map((x) => ({ label: x.name, cents: x.value_cents, onPick: () => setOpen(x.name) }))
  return (
    <Panel title={group ? undefined : 'Portfolio'} className="cv-portfolio"
      action={<Link className="cv-more" to={(data.groups.length ? '/conviction/rebalance' : '/conviction/holdings') + keep}>{data.groups.length ? 'Categories' : 'All holdings'}</Link>}>
      {group && (
        <nav className="cv-crumbs" aria-label="Breadcrumb">
          <button onClick={() => setOpen(null)}>Portfolio</button><ChevronRight size={14} aria-hidden="true" /><b>{group.name}</b>
        </nav>
      )}
      <div className="cv-portfolio-body">
        <Donut rows={donut} total={group ? group.value_cents : t.value_cents} label={group ? `${group.name} make-up` : 'Portfolio make-up'} />
        <div className="cv-table-wrap">
          <table className="cv-table">
            <thead><tr><th>Name</th><th className="num">Value / invested</th><th className="num">Gain</th><th className="num">{group ? 'Share' : 'Allocation'}</th></tr></thead>
            <tbody>
              {!group && data.groups.length
                ? data.groups.map((x, i) => (
                  <tr key={x.name} className="cv-row-open" onClick={() => setOpen(x.name)}>
                    <td>
                      <span className="cv-swatch" style={{ background: seriesColor(i) }} />
                      <button className="cv-row-btn" onClick={(e) => { e.stopPropagation(); setOpen(x.name) }}>{x.name}</button>
                      <small className="muted">{x.items} {x.items === 1 ? 'item' : 'items'}</small>
                    </td>
                    <td className="num">{usd(x.value_cents)}<small className="muted">{usd(x.cost_cents)}</small></td>
                    <td className={`num ${tone(x.gain_cents)}`}>{usd(x.gain_cents, { sign: true })}<small>{pct(x.gain_pct, true)}</small></td>
                    <td className="num">{pct(x.now_pct)}<small className="muted">{x.target_pct !== null ? `target ${pct(x.target_pct)}` : 'no target'}</small><Meter now={x.now_pct} target={x.target_pct ?? undefined} /></td>
                  </tr>
                ))
                : holdings.map((p, i) => {
                  const share = group && group.value_cents ? (p.value_cents / group.value_cents) * 100 : p.weight_pct
                  return (
                    <tr key={p.id}>
                      <td>
                        <span className="cv-swatch" style={{ background: seriesColor(i) }} />
                        {holdingLink(p) ? <Link className="cv-row-link cv-ticker" to={holdingLink(p)}>{p.ticker || p.name}</Link> : <b>{p.name}</b>}
                        <small className="muted">{p.ticker ? p.name : p.kind}</small>
                      </td>
                      <td className="num">{usd(p.value_cents)}<small className="muted">{usd(p.cost_cents)}</small></td>
                      <td className={`num ${tone(p.gain_cents)}`}>{p.gain_cents === null ? '' : usd(p.gain_cents, { sign: true })}<small>{pct(p.gain_pct, true)}</small></td>
                      <td className="num">{pct(share)}<small className="muted">{group ? `${pct(p.weight_pct)} of all` : ''}</small><Meter now={share} /></td>
                    </tr>
                  )
                })}
            </tbody>
          </table>
        </div>
      </div>
    </Panel>
  )
}

type Period = '12m' | 'year' | 'last' | 'all'
const PERIODS: { id: Period; label: string }[] = [
  { id: '12m', label: '12 trailing months' }, { id: 'year', label: 'This year' }, { id: 'last', label: 'Last year' }, { id: 'all', label: 'All time' },
]

function Received({ data }: { data: Overview }) {
  const [period, setPeriod] = useState<Period>('12m')
  const [by, setBy] = useState<'month' | 'year'>('month')
  const y = new Date().getFullYear()
  const all = data.income_months_all
  const months: MonthCents[] = period === '12m' ? data.income_months.slice(-12)
    : period === 'year' ? all.filter((m) => m.month.startsWith(`${y}-`))
      : period === 'last' ? all.filter((m) => m.month.startsWith(`${y - 1}-`)) : all
  const total = months.reduce((a, m) => a + m.cents, 0)
  const years = new Map<string, number>()
  months.forEach((m) => years.set(m.month.slice(0, 4), (years.get(m.month.slice(0, 4)) ?? 0) + m.cents))
  const labels = by === 'month' ? months.map((m) => monthLabel(m.month, period === 'all' || period === '12m')) : [...years.keys()]
  const values = by === 'month' ? months.map((m) => m.cents) : [...years.values()]
  return (
    <Panel title="Dividends received" action={
      <div className="cv-selects">
        <select value={period} onChange={(e) => setPeriod(e.target.value as Period)} aria-label="Period">
          {PERIODS.map((p) => <option key={p.id} value={p.id}>{p.label}</option>)}
        </select>
        <select value={by} onChange={(e) => setBy(e.target.value as 'month' | 'year')} aria-label="Group by">
          <option value="month">Monthly</option><option value="year">Yearly</option>
        </select>
      </div>
    }>
      <div className="cv-figs"><Stat label="Total" value={usd(total)} /></div>
      <Bars labels={labels} series={[values]} empty="No dividends in this period." />
    </Panel>
  )
}

export default function Dashboard() {
  const { status, account } = useCv()
  const [hidden, toggleHidden] = useHiddenValues()
  const [noDollars, toggleDollars] = useHiddenDollars()
  const [tenYears, setTenYears] = useState(false)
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
  const incomeGrowth = prevReceived ? ((received12 - prevReceived) / prevReceived) * 100 : null
  const future = data.future_months.reduce((a, r) => a + r.cents, 0)
  const g = data.goal

  return (
    <div className="cv-dash">
      <div className="cv-stats">
        <div className="cv-stat">
          <span className="cv-stat-label cv-stat-label-row">
            Value
            <button className="cv-icon-btn cv-eye" onClick={toggleHidden} aria-pressed={hidden} aria-label={hidden ? 'Show values' : 'Hide values'} title={hidden ? 'Show values' : 'Hide values'}>
              {hidden ? <EyeOff size={15} /> : <Eye size={15} />}
            </button>
            <button className={`cv-icon-btn cv-eye cv-usd-btn${noDollars ? ' is-off' : ''}`} onClick={toggleDollars} aria-pressed={noDollars}
              aria-label={noDollars ? 'Show dollar amounts' : 'Hide dollar amounts, keep percentages'} title={noDollars ? 'Show dollar amounts' : 'Hide dollar amounts, keep percentages'}>
              <DollarSign size={15} />
            </button>
            <button className="cv-chip-btn" onClick={() => setTenYears(!tenYears)} aria-expanded={tenYears}>Worth in 10 years?</button>
          </span>
          <b className="cv-stat-value">{usd(t.value_cents)}</b>
          <span className="cv-stat-sub">{usd(t.invested_cents)} invested</span>
          {tenYears && (
            <span className="cv-stat-sub cv-ten">
              About <b>{usd(g.ten_years_cents)}</b> in {thisYear + 10}, with your growth and top-up settings.{' '}
              <Link className="cv-more" to={'/conviction/goal' + keep}>Change</Link>
            </span>
          )}
        </div>
        <Stat label="Total profit" value={<span className={tone(t.profit_cents)}>{usd(t.profit_cents, { sign: true })}</span>}
          sub={<>{pct(t.profit_pct, true)}{t.day_change_cents ? `, ${usd(t.day_change_cents, { sign: true })} today` : ''}</>}
          subTone={tone(t.profit_pct)} />
        <Stat label="Passive income" value={<>{pct(t.yield_pct)} {incomeGrowth !== null && <small className={`cv-stat-delta ${tone(incomeGrowth)}`}>{pct(incomeGrowth, true)}</small>}</>}
          sub={`${usd(t.annual_income_cents)} a year${incomeGrowth !== null ? ' · change vs the year before' : ''}`} />
        <Stat label="Yearly return (IRR)" value={<span className={tone(t.irr_pct)}>{pct(t.irr_pct, true)}</span>}
          sub={t.since ? `since ${new Date(t.since + 'T12:00').toLocaleDateString(undefined, { month: 'short', year: 'numeric' })}` : 'needs transactions'} />
      </div>

      <Portfolio data={data} keep={keep} />

      <div className="cv-grid-2">
        <Movers title="Top day gainers" rows={data.gainers} />
        <Movers title="Top day losers" rows={data.losers} />
      </div>

      <div className="cv-grid-2">
        <Panel title="Future payments" action={<Link className="cv-more" to={'/conviction/calendar' + keep}>Calendar</Link>}>
          <div className="cv-figs"><Stat label="Next 12 months" value={usd(future)} /><Stat label="Monthly" value={usd(Math.round(future / 12))} /></div>
          <Bars labels={data.future_months.map((m) => monthLabel(m.month))} series={[data.future_months.map((m) => m.cents)]} empty="No dividends in the last year to forecast from." />
        </Panel>
        <Received data={data} />
      </div>

      <div className="cv-grid-2">
        <Panel title="Dividend growth">
          <Bars labels={Array.from({ length: 12 }, (_, m) => new Date(2000, m, 15).toLocaleDateString(undefined, { month: 'short' }))}
            series={[byMonth(thisYear - 1), byMonth(thisYear)]} names={[String(thisYear - 1), String(thisYear)]} empty="Needs a year of dividends." />
        </Panel>
        <Panel title="My goal" action={<Link className="cv-more" to={'/conviction/goal' + keep}>{g.goal_cents ? 'More' : 'Set a goal'}</Link>}>
          {g.goal_cents ? (
            <>
              <div className="cv-goal-bar" role="progressbar" aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.min(100, g.progress_pct ?? 0)} aria-label="Progress to your goal">
                <span style={{ transform: `scaleX(${Math.min(100, g.progress_pct ?? 0) / 100})` }} />
              </div>
              <div className="cv-figs">
                <Stat label={g.kind === 'income' ? 'Yearly income' : 'Value'} value={pct(g.progress_pct)} sub={`${usd(g.current_cents)} of ${usd(g.goal_cents)}`} />
                <Stat label="Achievable" value={g.reach_year ? (g.reach_year <= thisYear ? 'Now' : `in ${g.reach_year - thisYear} ${g.reach_year - thisYear === 1 ? 'year' : 'years'}`) : 'Not in 30 years'} sub={g.reach_year ? `by ${g.reach_year}` : 'raise the top-up'} />
              </div>
              <Line points={g.years.map((y) => ({ x: String(y.year), a: g.kind === 'income' ? y.income_cents : y.value_cents, b: g.kind === 'income' ? y.safe_income_cents : y.safe_value_cents }))}
                goal={g.goal_cents} height={160} />
              <p className="cv-note muted">Solid line: your plan. Dashed: a safe scenario with half the growth.</p>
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
              const link = holdingLink({ id: u.security_id })
              return (
                <li key={u.security_id + u.date + i}>
                  <span className="cv-date"><b>{d.getDate()}</b>{d.toLocaleDateString(undefined, { month: 'short' })}</span>
                  <span>
                    {link ? <Link className="cv-row-link cv-ticker" to={link}>{u.ticker || u.name}</Link> : <b className="cv-ticker">{u.name}</b>}{' '}
                    <span className="muted">{u.ticker ? u.name : ''}</span>
                    <small className="muted cv-event-sub">Dividend payout{u.per_share ? ` · ${usd(Math.round(u.per_share * 100), { whole: false })}/share` : ''}{u.frequency ? `, ${u.frequency}` : ''}</small>
                  </span>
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
