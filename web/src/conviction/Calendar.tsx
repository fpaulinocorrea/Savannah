import { useSearchParams } from 'react-router-dom'
import { cv, usd, type Payment } from './cvApi'
import { useCv } from './ConvictionApp'
import { Failed, Head, Loading, Panel, Stat, Tabs, useLoad, Welcome } from './Parts'

type View = 'month' | 'list'

function MonthGrid({ month, pays }: { month: string; pays: Payment[] }) {
  const first = new Date(month + '-01T12:00')
  const days = new Date(first.getFullYear(), first.getMonth() + 1, 0).getDate()
  const lead = (first.getDay() + 6) % 7 // weeks start Monday
  const cells = Array.from({ length: lead + days }, (_, i) => (i < lead ? null : i - lead + 1))
  const today = new Date()
  return (
    <div className="cv-cal" role="grid" aria-label={first.toLocaleDateString(undefined, { month: 'long', year: 'numeric' })}>
      {['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'].map((d) => <span key={d} className="cv-cal-dow" role="columnheader">{d}</span>)}
      {cells.map((d, i) => {
        if (d === null) return <span key={i} className="cv-cal-pad" />
        const iso = `${month}-${String(d).padStart(2, '0')}`
        const here = pays.filter((p) => p.date === iso)
        const isToday = today.getFullYear() === first.getFullYear() && today.getMonth() === first.getMonth() && today.getDate() === d
        return (
          <div key={i} className={`cv-cal-day ${here.length ? 'has' : ''} ${isToday ? 'is-today' : ''}`} role="gridcell">
            <span className="cv-cal-n">{d}</span>
            {here.map((p, k) => <span key={k} className="cv-cal-pay"><b>{p.ticker || p.name.slice(0, 10)}</b>{usd(p.cents)}</span>)}
          </div>
        )
      })}
    </div>
  )
}

export default function Calendar() {
  const { status, account } = useCv()
  const [params, setParams] = useSearchParams()
  const view = (params.get('view') as View) || 'month'
  const { data, error, reload } = useLoad(() => cv.dividends(account), [account])
  if (status.links.length === 0 && !status.has_assets) return <Welcome />
  if (error) return <Failed error={error} retry={reload} />
  if (!data) return <Loading />
  const months = data.future_months.map((m) => m.month)
  const now = new Date()
  const thisMonth = `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, '0')}`
  const allMonths = months.includes(thisMonth) ? months : [thisMonth, ...months]
  const m = params.get('m') && allMonths.includes(params.get('m')!) ? params.get('m')! : thisMonth
  const idx = allMonths.indexOf(m)
  const set = (k: string, v: string) => { const p = new URLSearchParams(params); p.set(k, v); setParams(p, { replace: true }) }
  const inMonth = data.calendar.filter((p) => p.date.startsWith(m))
  const total = data.calendar.reduce((a, p) => a + p.cents, 0)

  return (
    <div className="cv-page">
      <Head title="Dividend calendar">
        <Tabs label="View" value={view} onChange={(v) => set('view', v)} options={[{ id: 'month', label: 'Month' }, { id: 'list', label: 'List' }]} />
      </Head>
      <div className="cv-stats">
        <Stat label="Next 12 months" value={usd(total)} sub={status.settings.tax_pct ? `after ${status.settings.tax_pct}% tax` : 'before tax'} />
        <Stat label="Monthly average" value={usd(Math.round(total / 12))} />
        <Stat label="Payments" value={String(data.calendar.length)} sub="all estimated" />
      </div>
      {data.calendar.length === 0 ? (
        <Panel><p className="cv-state muted">No payments to forecast. Conviction estimates them from the dividends you received in the last 12 months.</p></Panel>
      ) : view === 'month' ? (
        <Panel title={new Date(m + '-15T12:00').toLocaleDateString(undefined, { month: 'long', year: 'numeric' })}
          action={
            <div className="cv-step">
              <button className="btn btn-small" disabled={idx <= 0} onClick={() => set('m', allMonths[idx - 1])} aria-label="Previous month">Previous</button>
              <span className="cv-num">{usd(inMonth.reduce((a, p) => a + p.cents, 0))}</span>
              <button className="btn btn-small" disabled={idx >= allMonths.length - 1} onClick={() => set('m', allMonths[idx + 1])} aria-label="Next month">Next</button>
            </div>
          }>
          <MonthGrid month={m} pays={inMonth} />
        </Panel>
      ) : (
        <Panel>
          <div className="cv-table-wrap">
            <table className="cv-table">
              <thead><tr><th>Date</th><th>Holding</th><th>Status</th><th className="num">Amount</th></tr></thead>
              <tbody>
                {data.calendar.map((p, i) => (
                  <tr key={i}>
                    <td>{new Date(p.date + 'T12:00').toLocaleDateString(undefined, { weekday: 'short', month: 'short', day: 'numeric', year: 'numeric' })}</td>
                    <td><b className="cv-ticker">{p.ticker || p.name}</b><small className="muted">{p.ticker ? p.name : ''}</small></td>
                    <td><span className="cv-tag">{p.status}</span></td>
                    <td className="num">{usd(p.cents)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Panel>
      )}
      <p className="muted small">Estimated: each payment from the last 12 months, a year later, for the shares you hold now. Real dates depend on Schwab and the company.</p>
    </div>
  )
}
