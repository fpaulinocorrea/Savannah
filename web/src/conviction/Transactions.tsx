import { useMemo } from 'react'
import { useSearchParams } from 'react-router-dom'
import { cv, qty, tone, usd } from './cvApi'
import { useCv } from './ConvictionApp'
import { Failed, Head, Loading, Panel, useLoad, Welcome } from './Parts'

const TYPES = [
  { id: '', label: 'All' }, { id: 'buy', label: 'Buys' }, { id: 'sell', label: 'Sells' },
  { id: 'income', label: 'Dividends' }, { id: 'cash', label: 'Cash moves' }, { id: 'fee', label: 'Fees' },
]
const INCOME = /dividend|interest|capital gain|return of capital/

export default function Transactions() {
  const { status, account } = useCv()
  const [params, setParams] = useSearchParams()
  const type = params.get('type') || ''
  const find = params.get('q') || ''
  const { data, error, reload } = useLoad(() => cv.transactions(account), [account])
  const set = (k: string, v: string) => { const p = new URLSearchParams(params); if (v) p.set(k, v); else p.delete(k); setParams(p, { replace: true }) }
  const rows = useMemo(() => {
    const f = find.toLowerCase()
    return (data?.transactions ?? []).filter((t) => {
      const isIncome = INCOME.test(t.subtype)
      const ok = !type || (type === 'income' ? isIncome : type === 'cash' ? t.type === 'cash' && !isIncome : t.type === type)
      return ok && (!f || t.ticker.toLowerCase().includes(f) || t.name.toLowerCase().includes(f))
    })
  }, [data, type, find])

  if (status.links.length === 0) return status.has_assets ? <Panel><p className="cv-state muted">Your own assets have no transactions. Connect an account for buys, sells and dividends.</p></Panel> : <Welcome />
  if (error) return <Failed error={error} retry={reload} />
  if (!data) return <Loading />
  const shown = rows.slice(0, 500)
  return (
    <div className="cv-page">
      <Head title="Transactions">
        <input className="cv-search" type="search" placeholder="Find by ticker or name" value={find} onChange={(e) => set('q', e.target.value)} aria-label="Find a transaction" />
      </Head>
      <Panel>
        <div className="cv-toolbar">
          <div className="cv-chips" role="group" aria-label="Type">
            {TYPES.map((t) => <button key={t.id} className={type === t.id ? 'is-on' : ''} onClick={() => set('type', t.id)}>{t.label}</button>)}
          </div>
          <span className="muted small">{rows.length.toLocaleString()} {rows.length === 1 ? 'transaction' : 'transactions'}</span>
        </div>
        {shown.length === 0 ? (
          <p className="cv-state muted">{data.transactions.length ? 'Nothing matches.' : 'No transactions yet. Plaid shares up to 24 months of history; it arrives with the first sync.'}</p>
        ) : (
          <div className="cv-table-wrap">
            <table className="cv-table">
              <thead><tr><th>Date</th><th>Holding</th><th>Type</th><th>Account</th><th className="num">Quantity</th><th className="num">Price</th><th className="num">Amount</th></tr></thead>
              <tbody>
                {shown.map((t) => (
                  <tr key={t.id}>
                    <td>{new Date(t.date + 'T12:00').toLocaleDateString(undefined, { month: 'short', day: 'numeric', year: 'numeric' })}</td>
                    <td><b className="cv-ticker">{t.ticker || ''}</b><small className="muted">{t.name}</small></td>
                    <td><span className="cv-tag">{t.subtype || t.type}</span></td>
                    <td className="muted">{t.account}</td>
                    <td className="num">{t.quantity ? qty(t.quantity) : ''}</td>
                    <td className="num">{t.price ? usd(Math.round(t.price * 100), { whole: false }) : ''}</td>
                    <td className={`num ${tone(t.cents)}`}>{usd(t.cents, { sign: true, whole: false })}{t.fees_cents ? <small className="muted">fee {usd(t.fees_cents, { whole: false })}</small> : null}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        {rows.length > shown.length && <p className="muted small">Showing the latest 500. Search or filter to find older ones.</p>}
      </Panel>
    </div>
  )
}
