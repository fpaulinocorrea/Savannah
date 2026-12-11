import { useState, type FormEvent } from 'react'
import { useSearchParams } from 'react-router-dom'
import { Trash2 } from 'lucide-react'
import { ApiError } from '../api'
import { cv, pct, qty, tone, usd, type Category, type TargetRow } from './cvApi'
import { useCv } from './ConvictionApp'
import { Meter } from './Charts'
import { Failed, Head, Loading, Panel, Stat, useLoad, Welcome } from './Parts'

function CategoryRow({ c, onChange }: { c: Category; onChange: () => void }) {
  const [name, setName] = useState(c.name)
  const [target, setTarget] = useState(String(c.target_pct))
  const [asking, setAsking] = useState(false)
  const dirty = name !== c.name || target !== String(c.target_pct)
  return (
    <tr>
      <td><input className="cv-cell-input" value={name} onChange={(e) => setName(e.target.value)} aria-label="Category name" /><small className="muted">{c.items} {c.items === 1 ? 'item' : 'items'}</small></td>
      <td className="num">{usd(c.value_cents)}<small className="muted">{usd(c.cost_cents)}</small></td>
      <td className={`num ${tone(c.gain_cents)}`}>{c.items ? <>{usd(c.gain_cents, { sign: true })}<small>{pct(c.gain_pct, true)}</small></> : ''}</td>
      <td className="num">{pct(c.now_pct)}<Meter now={c.now_pct} target={parseFloat(target) || 0} /></td>
      <td className="num"><span className="cv-input cv-input-pct"><input inputMode="decimal" value={target} onChange={(e) => setTarget(e.target.value)} aria-label={`Target for ${c.name}`} /><i>%</i></span></td>
      <td className="cv-row-actions">
        {dirty && <button className="btn btn-small" onClick={() => cv.changeCategory(c.id, name, parseFloat(target) || 0).then(onChange)}>Save</button>}
        {asking ? (
          <>
            <button className="btn btn-small cv-btn-danger" onClick={() => cv.deleteCategory(c.id).then(onChange)}>Remove</button>
            <button className="btn btn-small" onClick={() => setAsking(false)}>Keep</button>
          </>
        ) : (
          <button className="cv-icon-btn" onClick={() => setAsking(true)} aria-label={`Remove ${c.name}`} title="Remove"><Trash2 size={16} aria-hidden="true" /></button>
        )}
      </td>
    </tr>
  )
}

function HoldingRow({ h, cats, onChange }: { h: TargetRow; cats: Category[]; onChange: () => void }) {
  const label = h.ticker || h.name
  return (
    <tr>
      <td><b className="cv-ticker">{label}</b><small className="muted">{h.ticker ? h.name : h.kind}</small></td>
      <td>
        <select className="cv-select" value={h.category_id ?? ''} aria-label={`Category for ${label}`}
          onChange={(e) => cv.setTarget(h.id, e.target.value ? Number(e.target.value) : null, h.target_in_category_pct).then(onChange)}>
          <option value="">No category</option>
          {cats.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
        </select>
      </td>
      <td className="num">{usd(h.value_cents)}<small className="muted">{usd(h.cost_cents)}</small></td>
      <td className="num">{h.category_share_pct === null ? '' : pct(h.category_share_pct)}</td>
      <td className="num">
        {h.category_id !== null && (
          <span className="cv-input cv-input-pct">
            <input inputMode="decimal" defaultValue={String(h.target_in_category_pct)} aria-label={`Target in its category for ${label}`}
              onBlur={(e) => { const v = parseFloat(e.target.value) || 0; if (v !== h.target_in_category_pct) cv.setTarget(h.id, h.category_id, v).then(onChange) }} />
            <i>%</i>
          </span>
        )}
      </td>
      <td className="num">{pct(h.now_pct)}<small className="muted">{h.target_pct !== null ? `target ${pct(h.target_pct)}` : ''}</small></td>
    </tr>
  )
}

export default function Targets() {
  const { status, account, refresh } = useCv()
  const [params, setParams] = useSearchParams()
  const amount = parseInt(params.get('amount') || '0', 10) || 0
  const [draft, setDraft] = useState(amount ? String(amount / 100) : '')
  const { data, error, reload: load } = useLoad(() => cv.targets(account, amount), [account, amount])
  const reload = () => { load(); refresh() }
  const [newName, setNewName] = useState('')
  const [newTarget, setNewTarget] = useState('')
  const [msg, setMsg] = useState('')

  if (status.links.length === 0 && !status.has_assets) return <Welcome />
  if (error) return <Failed error={error} retry={reload} />
  if (!data) return <Loading />

  const catSum = data.categories.reduce((a, c) => a + c.target_pct, 0)
  const run = (e: FormEvent) => {
    e.preventDefault()
    const p = new URLSearchParams(params)
    const c = Math.round((parseFloat(draft.replace(/[^0-9.]/g, '')) || 0) * 100)
    if (c) p.set('amount', String(c)); else p.delete('amount')
    setParams(p, { replace: true })
  }
  const add = async (e: FormEvent) => {
    e.preventDefault()
    setMsg('')
    try {
      await cv.addCategory(newName, parseFloat(newTarget) || 0)
      setNewName(''); setNewTarget('')
      reload()
    } catch (err) { setMsg((err as ApiError).message) }
  }
  const sumIn = (id: number) => data.holdings.filter((h) => h.category_id === id).reduce((a, h) => a + h.target_in_category_pct, 0)

  return (
    <div className="cv-page">
      <Head title="Categories and rebalancing" />

      <Panel title="Add money and balance">
        <form className="cv-rebal-form" onSubmit={run}>
          <label className="field cv-field">
            <span>How much are you adding?</span>
            <span className="cv-input"><i>$</i><input inputMode="decimal" value={draft} onChange={(e) => setDraft(e.target.value)} placeholder="1000" /></span>
          </label>
          <button className="btn cv-btn-primary">Plan the buys</button>
        </form>
        {amount > 0 && (data.plan.length === 0 ? (
          <p className="cv-state muted">Set targets below first: the plan buys what sits furthest under its target.</p>
        ) : (
          <div className="cv-table-wrap">
            <table className="cv-table">
              <thead><tr><th>Holding</th><th>Category</th><th className="num">Now</th><th className="num">Target</th><th className="num">Buy</th><th className="num">About</th><th className="num">After</th></tr></thead>
              <tbody>
                {data.plan.map((r) => (
                  <tr key={r.id} className={r.buy_cents ? '' : 'is-quiet'}>
                    <td><b className="cv-ticker">{r.ticker || r.name}</b><small className="muted">{r.ticker ? r.name : ''}</small></td>
                    <td>{r.category || <span className="muted">No category</span>}</td>
                    <td className="num">{pct(r.now_pct)}</td>
                    <td className="num">{pct(r.target_pct)}</td>
                    <td className="num"><b>{r.buy_cents ? usd(r.buy_cents, { whole: false }) : ''}</b></td>
                    <td className="num muted">{r.buy_cents && r.shares ? `${qty(r.shares)} sh` : ''}</td>
                    <td className="num">{pct(r.after_pct)}<Meter now={r.after_pct} target={r.target_pct} /></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ))}
      </Panel>

      <Panel title="Categories" action={
        <button className="btn btn-small" onClick={() => cv.categoriesByKind().then(reload).catch((e: ApiError) => setMsg(e.message))}>
          {data.categories.length ? 'Start over from what I own' : 'Start from what I own'}
        </button>
      }>
        <div className="cv-figs">
          <Stat label="Targets add up to" value={<span className={Math.abs(catSum - 100) < 0.05 || !data.categories.length ? '' : 'cv-warn'}>{pct(catSum)}</span>}
            sub={data.categories.length && Math.abs(catSum - 100) >= 0.05 ? 'Aim for 100%.' : 'of the portfolio'} />
          <Stat label="Portfolio, cash included" value={usd(data.total_cents)} sub="what the targets are shares of" />
        </div>
        {data.categories.length > 0 && (
          <div className="cv-table-wrap">
            <table className="cv-table">
              <thead><tr><th>Category</th><th className="num">Value / invested</th><th className="num">Gain</th><th className="num">Now</th><th className="num">Target</th><th><span className="sr-only">Actions</span></th></tr></thead>
              <tbody>{data.categories.map((c) => <CategoryRow key={`${c.id}-${c.name}-${c.target_pct}`} c={c} onChange={reload} />)}</tbody>
            </table>
          </div>
        )}
        <form className="cv-inline-add" onSubmit={add}>
          <input placeholder="New category, like Dividend growth" value={newName} onChange={(e) => setNewName(e.target.value)} aria-label="New category name" />
          <span className="cv-input cv-input-pct"><input inputMode="decimal" placeholder="20" value={newTarget} onChange={(e) => setNewTarget(e.target.value)} aria-label="Target percent" /><i>%</i></span>
          <button className="btn btn-small" disabled={!newName.trim()}>Add</button>
          {msg && <span className="error small" role="alert">{msg}</span>}
        </form>
      </Panel>

      <Panel title="Holdings in each category">
        {data.holdings.length === 0 ? <p className="cv-state muted">No holdings yet.</p> : (
          <div className="cv-table-wrap">
            <table className="cv-table">
              <thead><tr><th>Holding</th><th>Category</th><th className="num">Value / invested</th><th className="num">Share in category</th><th className="num">Target in category</th><th className="num">Of the portfolio</th></tr></thead>
              {[...data.categories.map((c) => ({ key: String(c.id), name: c.name, rows: data.holdings.filter((h) => h.category_id === c.id), sum: sumIn(c.id) })),
                { key: 'none', name: 'No category', rows: data.holdings.filter((h) => h.category_id === null), sum: 100 }]
                .filter((g) => g.rows.length)
                .map((g) => (
                  <tbody key={g.key}>
                    <tr className="cv-group-row">
                      <th colSpan={6} scope="rowgroup">
                        {g.name}
                        {g.key !== 'none' && g.sum > 0 && Math.abs(g.sum - 100) >= 0.05 && <small className="cv-warn"> targets inside add up to {pct(g.sum)}</small>}
                      </th>
                    </tr>
                    {g.rows.map((h) => <HoldingRow key={`${h.id}-${h.category_id}-${h.target_in_category_pct}`} h={h} cats={data.categories} onChange={reload} />)}
                  </tbody>
                ))}
            </table>
          </div>
        )}
      </Panel>
    </div>
  )
}
