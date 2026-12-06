import { useCallback, useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { Check, ChevronDown, ChevronLeft, CircleAlert, Download, FileUp, Plus, Undo2, UserCheck, UserPlus, UserX, X } from 'lucide-react'
import {
  api, ApiError, money, shortDate,
  type Contractor, type ContractorFields, type ContractorPayment, type ContractorsOverview, type PossibleContractor,
} from '../api'

const METHOD: Record<ContractorPayment['method'], string> = { zelle: 'Zelle', check: 'Check', bank: 'Bank', card: 'Card' }

export default function Contractors() {
  const [year, setYear] = useState(new Date().getFullYear())
  const [data, setData] = useState<ContractorsOverview | null>(null)
  const [error, setError] = useState('')
  const [open, setOpen] = useState<number | null>(null)
  const [adding, setAdding] = useState(false)
  const [flash, setFlash] = useState('')

  const load = useCallback(() => {
    api.contractors(year).then((d) => { setData(d); setError('') }).catch((e: ApiError) => setError(e.message))
  }, [year])
  useEffect(load, [load])

  const say = (m: string) => { setFlash(m); setTimeout(() => setFlash(''), 6000) }

  if (error && !data) return <p className="error" role="alert">{error}</p>
  if (!data) return null

  const limit = money(data.threshold_cents).replace('.00', '')
  const due = data.contractors.filter((c) => c.needs_1099)
  const dueMissing = due.filter((c) => c.w9_missing.length > 0)

  return (
    <div className="acc ctr">
      <header className="acc-head">
        <div className="acc-title">
          <Link to="/books" className="acc-back"><ChevronLeft size={16} aria-hidden="true" /> Books</Link>
          <h1 className="display">Contractors</h1>
          <p className="muted">Who you paid for work, and what you need for their 1099-NEC.</p>
        </div>
        <div className="btn-row">
          <select className="cat-select" value={year} onChange={(e) => { setYear(Number(e.target.value)); setOpen(null) }} aria-label="Tax year">
            {data.years.map((y) => <option key={y} value={y}>{y}</option>)}
          </select>
          <button className="btn btn-small" onClick={() => setAdding(true)}><Plus size={16} aria-hidden="true" /> Add contractor</button>
        </div>
      </header>

      {!data.has_import && <ImportVendors onDone={(m) => { say(m); load() }} />}

      <section className="ctr-summary" aria-label={`${year} summary`}>
        <div>
          <strong>{due.length === 0 ? 'No 1099-NEC needed yet' : `${due.length} need${due.length === 1 ? 's' : ''} a 1099-NEC`}</strong>
          <span className="muted small">
            for {year}: anyone you paid {limit} or more by Zelle, check or bank transfer.
            Card payments don't count (the card company reports them).
          </span>
          {dueMissing.length > 0 && (
            <span className="error small"><CircleAlert size={14} aria-hidden="true" /> Missing W-9 details: {dueMissing.map((c) => c.name).join(', ')}</span>
          )}
        </div>
        <a className={`btn btn-small ${due.length ? 'btn-money' : ''}`} href={`/api/contractors/export.csv?year=${year}${due.length ? '' : '&all=true'}`} download>
          <Download size={16} aria-hidden="true" /> {due.length ? 'Export for filing (CSV)' : 'Export all (CSV)'}
        </a>
      </section>
      <p className="muted small ctr-fine">
        The {limit} line is for payments made in {year}{year >= 2026 ? ' (it was $600 through 2025)' : ''}. Check with your accountant before you file.
      </p>

      {flash && <p className="success" role="status"><Check size={16} aria-hidden="true" /> {flash}</p>}
      {adding && <AddContractor onCancel={() => setAdding(false)} onDone={(id) => { setAdding(false); setOpen(id); load() }} />}

      <ul className="ctr-list">
        {data.contractors.map((c) => (
          <ContractorRow key={c.id} c={c} year={year} limit={limit} open={open === c.id}
            onToggle={() => setOpen(open === c.id ? null : c.id)} onChange={load}
            onRemoved={() => { setOpen(null); say(`${c.name} is no longer on your contractor list.`); load() }} />
        ))}
        {data.contractors.length === 0 && <li className="muted">No contractors yet.</li>}
      </ul>

      {data.possible.length > 0 && (
        <section className="ctr-possible" aria-label="People you paid who aren't sorted yet">
          <h2>Paid by Zelle or check in {year}, not sorted yet</h2>
          <p className="muted small">Is each one a contractor, the same person as one you already have, or not a contractor (a refund, a friend, yourself)?</p>
          <ul>
            {data.possible.map((p) => (
              <PossibleRow key={p.key} p={p} contractors={data.contractors}
                onDone={(m) => { say(m); load() }} />
            ))}
          </ul>
        </section>
      )}

      {data.ignored.length > 0 && (
        <details className="ctr-ignored">
          <summary className="muted small">Not contractors ({data.ignored.length})</summary>
          <ul>
            {data.ignored.map((x) => (
              <li key={x.id}>
                {x.name}
                <button className="link-btn" onClick={() => api.restoreContractor(x.id).then(load)}><Undo2 size={14} aria-hidden="true" /> Make a contractor</button>
              </li>
            ))}
          </ul>
        </details>
      )}

      {data.has_import && (
        <details className="ctr-ignored">
          <summary className="muted small">Bring in the QuickBooks vendor list again</summary>
          <ImportVendors onDone={(m) => { say(m); load() }} />
        </details>
      )}
    </div>
  )
}

function ContractorRow({ c, year, limit, open, onToggle, onChange, onRemoved }: {
  c: Contractor; year: number; limit: string; open: boolean
  onToggle: () => void; onChange: () => void; onRemoved: () => void
}) {
  return (
    <li className={`ctr-card ${open ? 'is-open' : ''}`}>
      <button className="ctr-top" onClick={onToggle} aria-expanded={open}>
        <span className="ctr-name">
          <strong>{c.name}</strong>
          <span className="muted small">{[c.company, `${c.count} payment${c.count === 1 ? '' : 's'}`].filter(Boolean).join(' · ')}</span>
        </span>
        <span className="ctr-chips">
          {c.needs_1099 ? <span className="chip chip-bad">Needs 1099-NEC</span>
            : c.near ? <span className="chip chip-busy">Getting close to {limit}</span>
            : <span className="chip">Under {limit}</span>}
          {c.w9_missing.length === 0
            ? <span className="chip chip-good"><Check size={13} aria-hidden="true" /> W-9 · {c.tin_type} ••{c.tax_last4}</span>
            : <span className={`chip ${c.needs_1099 ? 'chip-bad' : ''}`}>No {c.w9_missing.join(' or ')}</span>}
        </span>
        <span className="ctr-total">{money(c.total_cents)}</span>
        <ChevronDown size={18} aria-hidden="true" className="ctr-caret" />
      </button>
      {open && <ContractorDetail c={c} year={year} onChange={onChange} onRemoved={onRemoved} />}
    </li>
  )
}

function ContractorDetail({ c, year, onChange, onRemoved }: { c: Contractor; year: number; onChange: () => void; onRemoved: () => void }) {
  const [f, setF] = useState<ContractorFields>({ name: c.name, company: c.company, email: c.email, phone: c.phone, street: c.street, city: c.city, state: c.state, zip: c.zip })
  const [tin, setTin] = useState('')
  const [msg, setMsg] = useState<{ text: string; bad?: boolean } | null>(null)
  const [pays, setPays] = useState<ContractorPayment[] | null>(null)
  const [alias, setAlias] = useState('')

  const loadPays = useCallback(() => { api.contractorPayments(c.id, year).then(setPays).catch(() => setPays([])) }, [c.id, year])
  useEffect(loadPays, [loadPays])

  async function save() {
    try {
      await api.editContractor(c.id, tin.trim() ? { ...f, tax_id: tin } : f)
      setTin('')
      setMsg({ text: 'Saved.' })
      onChange()
    } catch (e) { setMsg({ text: (e as ApiError).message, bad: true }) }
  }

  async function addAlias() {
    try {
      await api.addAlias(c.id, alias)
      setAlias('')
      onChange(); loadPays()
    } catch (e) { setMsg({ text: (e as ApiError).message, bad: true }) }
  }

  const field = (k: keyof ContractorFields, label: string, extra?: string) => (
    <label className={`field ${extra || ''}`}>
      <span>{label}</span>
      <input value={(f[k] as string) || ''} onChange={(e) => setF({ ...f, [k]: e.target.value })} />
    </label>
  )

  return (
    <div className="ctr-detail">
      <section aria-label="W-9 details">
        <h3>W-9 details</h3>
        <div className="ctr-form">
          {field('name', 'Name on the W-9', 'span2')}
          {field('company', 'Business name (if any)', 'span2')}
          <label className="field span2">
            <span>Tax ID</span>
            <input value={tin} onChange={(e) => setTin(e.target.value)} autoComplete="off"
              placeholder={c.tax_last4 ? `${c.tin_type} ending in ${c.tax_last4} (type to replace)` : '123-45-6789 or 12-3456789'} />
          </label>
          {field('street', 'Street', 'span2')}
          {field('city', 'City')}
          {field('state', 'State')}
          {field('zip', 'ZIP')}
          {field('email', 'Email')}
        </div>
        <div className="btn-row">
          <button className="btn btn-small btn-money" onClick={save}><Check size={16} aria-hidden="true" /> Save</button>
          {msg && <span className={msg.bad ? 'error small' : 'success small'} role="status">{msg.text}</span>}
        </div>
      </section>

      <section aria-label="Names the bank uses">
        <h3>Names the bank uses</h3>
        <p className="muted small">Payments whose description has any of these count for {c.name}.</p>
        <ul className="ctr-aliases">
          {c.aliases.map((a) => (
            <li key={a.id}>
              {a.text}
              <button className="link-btn" aria-label={`Remove ${a.text}`} onClick={() => api.removeAlias(c.id, a.id).then(() => { onChange(); loadPays() })}><X size={14} aria-hidden="true" /></button>
            </li>
          ))}
        </ul>
        <div className="pick-inline">
          <input className="always-text" value={alias} onChange={(e) => setAlias(e.target.value)} placeholder="e.g. maria hernandez andujo" aria-label="Another name the bank uses"
            onKeyDown={(e) => e.key === 'Enter' && alias.trim() && addAlias()} />
          <button className="btn btn-small" onClick={addAlias} disabled={!alias.trim()}><Plus size={15} aria-hidden="true" /> Add name</button>
        </div>
      </section>

      <section aria-label={`Payments in ${year}`}>
        <h3>Payments in {year}</h3>
        {pays && pays.length === 0 && <p className="muted small">None found in {year}.</p>}
        {pays && pays.length > 0 && (
          <ul className="ctr-pays">
            {pays.map((p) => (
              <li key={p.id} className={p.counts ? '' : 'is-out'}>
                <span className="txn-date">{shortDate(p.date)}</span>
                <span className="ctr-pay-desc" title={p.description}>{p.description}</span>
                <span className="muted small">{METHOD[p.method]}</span>
                <span className="amount">{money(-p.amount_cents)}</span>
                {p.method === 'card'
                  ? <span className="muted small ctr-count">Not counted (card)</span>
                  : (
                    <label className="ctr-count small">
                      <input type="checkbox" checked={p.counts}
                        onChange={(e) => api.skipPayment(p.id, !e.target.checked).then(() => { loadPays(); onChange() })} />
                      Counts
                    </label>
                  )}
              </li>
            ))}
          </ul>
        )}
      </section>

      <button className="link-btn ctr-remove" onClick={() => api.removeContractor(c.id).then(onRemoved)}>
        <UserX size={15} aria-hidden="true" /> Not a contractor
      </button>
    </div>
  )
}

function PossibleRow({ p, contractors, onDone }: { p: PossibleContractor; contractors: Contractor[]; onDone: (m: string) => void }) {
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')
  const go = (action: 'add' | 'merge' | 'ignore', into?: number) => {
    setBusy(true); setErr('')
    const target = contractors.find((c) => c.id === into)?.name
    api.sortPossible(p.key, action, into)
      .then(() => onDone(action === 'add' ? `${p.label} is now a contractor.` : action === 'merge' ? `${p.label}'s payments now count for ${target}.` : `${p.label} isn't a contractor.`))
      .catch((e: ApiError) => { setErr(e.message); setBusy(false) })
  }
  return (
    <li className="ctr-maybe">
      <span className="ctr-name">
        <strong>{p.label}</strong>
        <span className="muted small">{[p.company, `${p.count} payment${p.count === 1 ? '' : 's'}`, p.last && `last ${shortDate(p.last)}`].filter(Boolean).join(' · ')}</span>
      </span>
      <span className="ctr-total">{money(p.total_cents)}</span>
      <span className="pick-inline">
        <button className="btn btn-small" disabled={busy} onClick={() => go('add')}><UserPlus size={15} aria-hidden="true" /> Contractor</button>
        {contractors.length > 0 && (
          <select className="cat-select" value="" disabled={busy} onChange={(e) => e.target.value && go('merge', Number(e.target.value))} aria-label={`Same person as`}>
            <option value="">Same person as…</option>
            {contractors.map((c) => <option key={c.id} value={c.id}>{c.name}{c.company ? ` (${c.company})` : ''}</option>)}
          </select>
        )}
        <button className="link-btn" disabled={busy} onClick={() => go('ignore')}><UserX size={15} aria-hidden="true" /> Not a contractor</button>
      </span>
      {err && <span className="error small">{err}</span>}
    </li>
  )
}

function AddContractor({ onCancel, onDone }: { onCancel: () => void; onDone: (id: number) => void }) {
  const [name, setName] = useState('')
  const [err, setErr] = useState('')
  return (
    <div className="panel ctr-add">
      <h2><UserCheck size={20} aria-hidden="true" /> Add a contractor</h2>
      <label className="field">
        <span>Name, as the bank shows it</span>
        <input value={name} onChange={(e) => setName(e.target.value)} autoFocus placeholder="e.g. Ruben Gomez" />
      </label>
      {err && <p className="error small">{err}</p>}
      <div className="btn-row">
        <button className="btn btn-small btn-money" disabled={!name.trim()}
          onClick={() => api.addContractor({ name }).then((r) => onDone(r.id)).catch((e: ApiError) => setErr(e.message))}>
          <Check size={16} aria-hidden="true" /> Add
        </button>
        <button className="btn btn-small" onClick={onCancel}>Cancel</button>
      </div>
    </div>
  )
}

function ImportVendors({ onDone }: { onDone: (m: string) => void }) {
  const [files, setFiles] = useState<{ name: string; kind: string }[] | null>(null)
  const [err, setErr] = useState('')
  const [busy, setBusy] = useState('')
  useEffect(() => { api.importFiles().then((r) => setFiles(r.files.filter((f) => f.kind === 'vendors'))).catch(() => setFiles([])) }, [])
  if (!files) return null
  return (
    <section className="panel ctr-import">
      <h2><FileUp size={20} aria-hidden="true" /> QuickBooks vendor list</h2>
      {files.length === 0 ? (
        <p className="muted small">In QuickBooks, open Reports → Vendor Contact List, add the Tax ID, Track 1099 and address columns, export it to Excel, and put it in Savannah's imports folder (or upload it under Books → Setup).</p>
      ) : (
        <ul className="file-list">
          {files.map((f) => (
            <li key={f.name}>
              {f.name}
              <button className="btn btn-small" disabled={!!busy} onClick={() => {
                setBusy(f.name); setErr('')
                api.importVendors(f.name)
                  .then((r) => onDone(`Brought in ${r.added + r.updated} vendors. ${r.tracked} are marked for 1099s in QuickBooks.`))
                  .catch((e: ApiError) => setErr(e.message))
                  .finally(() => setBusy(''))
              }}>{busy === f.name ? 'Reading…' : 'Bring it in'}</button>
            </li>
          ))}
        </ul>
      )}
      {err && <p className="error small">{err}</p>}
    </section>
  )
}
