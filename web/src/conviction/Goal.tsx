import { useState, type FormEvent } from 'react'
import { ApiError } from '../api'
import { cv, pct, usd, type CvSettings } from './cvApi'
import { useCv } from './ConvictionApp'
import { Line } from './Charts'
import { Failed, Head, Loading, Panel, Stat, Tabs, useLoad, Welcome } from './Parts'

const dollars = (cents: number) => (cents ? String(Math.round(cents / 100)) : '')
const toCents = (s: string) => Math.round((parseFloat(s.replace(/[^0-9.]/g, '')) || 0) * 100)

export default function Goal() {
  const { status, account, refresh } = useCv()
  const { data, error, reload } = useLoad(() => cv.overview(account), [account])
  const s = status.settings
  const [form, setForm] = useState({
    kind: s.goal_kind, value: dollars(s.goal_value_cents), income: dollars(s.goal_income_cents), topup: dollars(s.monthly_topup_cents),
    price: String(s.price_growth_pct), div: String(s.div_growth_pct), reinvest: s.reinvest,
  })
  const [busy, setBusy] = useState(false)
  const [msg, setMsg] = useState('')

  async function save(e: FormEvent) {
    e.preventDefault()
    setBusy(true)
    setMsg('')
    const body: Partial<CvSettings> = {
      goal_kind: form.kind, goal_value_cents: toCents(form.value), goal_income_cents: toCents(form.income), monthly_topup_cents: toCents(form.topup),
      price_growth_pct: parseFloat(form.price) || 0, div_growth_pct: parseFloat(form.div) || 0, reinvest: form.reinvest,
    }
    try {
      await cv.saveSettings(body)
      refresh()
      reload()
      setMsg('Saved.')
    } catch (err) { setMsg((err as ApiError).message) }
    setBusy(false)
  }

  if (status.links.length === 0 && !status.has_assets) return <Welcome />
  if (error) return <Failed error={error} retry={reload} />
  if (!data) return <Loading />
  const g = data.goal
  const year = new Date().getFullYear()
  const field = (k: keyof typeof form, label: string, hint: string, prefix = '') => (
    <label className="field cv-field">
      <span>{label}</span>
      <span className="cv-input">{prefix && <i>{prefix}</i>}<input inputMode="decimal" value={String(form[k])} onChange={(e) => setForm({ ...form, [k]: e.target.value })} /></span>
      <small>{hint}</small>
    </label>
  )

  return (
    <div className="cv-page">
      <Head title="My goal" />
      <div className="cv-goal">
        <Panel title="The plan">
          <form className="cv-form" onSubmit={save}>
            <Tabs label="Goal type" value={form.kind} onChange={(v) => setForm({ ...form, kind: v })}
              options={[{ id: 'value', label: 'Portfolio value' }, { id: 'income', label: 'Yearly income' }]} />
            {form.kind === 'value'
              ? field('value', 'Reach a portfolio of', 'Everything in the portfolio you picked at the top.', '$')
              : field('income', 'Reach a yearly income of', 'Dividends and interest, after the tax in Settings.', '$')}
            {field('topup', 'I add every month', 'New money you put in.', '$')}
            <div className="cv-form-row">
              {field('price', 'Price growth a year', 'A plan, not a forecast.', '%')}
              {field('div', 'Dividend growth a year', 'How fast payouts rise.', '%')}
            </div>
            <label className="cv-check"><input type="checkbox" checked={form.reinvest} onChange={(e) => setForm({ ...form, reinvest: e.target.checked })} /> Reinvest dividends</label>
            <div className="cv-form-actions">
              <button className="btn cv-btn-primary" disabled={busy}>{busy ? 'Saving…' : 'Save the plan'}</button>
              {msg && <span className="small" role="status">{msg}</span>}
            </div>
          </form>
        </Panel>
        <Panel title="Where it leads">
          {g.goal_cents ? (
            <>
              <div className="cv-figs">
                <Stat label="Progress" value={pct(g.progress_pct)} sub={`${usd(g.current_cents)} of ${usd(g.goal_cents)}`} />
                <Stat label="Reached" value={g.reach_year ? (g.reach_year <= year ? 'Now' : String(g.reach_year)) : 'Not within 30 years'}
                  sub={g.reach_year && g.reach_year > year ? `in ${g.reach_year - year} ${g.reach_year - year === 1 ? 'year' : 'years'}` : undefined} />
              </div>
              <div className="cv-progress" aria-hidden="true"><span style={{ transform: `scaleX(${Math.min(1, (g.progress_pct ?? 0) / 100)})` }} /></div>
              <Line points={g.years.map((y) => ({ x: String(y.year), a: g.kind === 'income' ? y.income_cents : y.value_cents }))} goal={g.goal_cents} />
              <div className="cv-table-wrap">
                <table className="cv-table">
                  <thead><tr><th>Year</th><th className="num">Value</th><th className="num">Income a year</th></tr></thead>
                  <tbody>
                    {g.years.map((y) => (
                      <tr key={y.year} className={y.year === g.reach_year ? 'is-goal' : ''}>
                        <td>{y.year}{y.year === g.reach_year ? <small className="cv-up">goal reached</small> : null}</td>
                        <td className="num">{usd(y.value_cents)}</td>
                        <td className="num">{usd(y.income_cents)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </>
          ) : (
            <p className="cv-state muted">Set an amount and save. The projection uses your monthly top-up and the growth rates you choose, the same every year.</p>
          )}
        </Panel>
      </div>
    </div>
  )
}
