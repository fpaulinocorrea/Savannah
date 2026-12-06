import { useCallback, useEffect, useRef, useState, type ReactNode } from 'react'
import { Check, CircleAlert, CircleCheck, FileText, House, PiggyBank } from 'lucide-react'
import { api, ApiError, money, shortDate, type EscrowCmp, type EscrowInfo, type EscrowResult } from '../api'

const longish = (iso: string) => new Date(iso + 'T12:00:00').toLocaleDateString(undefined, { month: 'short', day: 'numeric', year: 'numeric' })

/** In words: what reading a statement did (escrow payments added, and whether escrow now matches). */
export function escrowSummary(r: EscrowResult): { text: string; ok: boolean } {
  const parts: string[] = []
  if (r.added.length) {
    parts.push(`Added ${r.added.length} escrow payment${r.added.length === 1 ? '' : 's'}: ` +
      r.added.map((a) => `${a.label} ${money(a.cents)} (${shortDate(a.date)})${a.category ? '' : ' — pick a category in To review'}`).join(', ') + '.')
  }
  if (r.found.length) parts.push(`${r.found.length} already in the books.`)
  if (!r.added.length && !r.found.length) parts.push('No escrow payments on this statement.')
  const e = r.check?.escrow
  let ok = true
  if (e) {
    ok = e.matches
    parts.push(e.matches ? `Escrow matches the statement (${money(e.statement_cents)}).` : `Escrow is off by ${money(Math.abs(e.difference_cents))}.`)
  }
  parts.push(...r.notes)
  return { text: parts.join(' '), ok }
}

export default function EscrowCheck({ tick, onChange }: { tick: number; onChange: () => void }) {
  const [info, setInfo] = useState<EscrowInfo | null>(null)
  const [open, setOpen] = useState(false)
  const [reading, setReading] = useState(false)
  const [msg, setMsg] = useState<{ text: string; ok: boolean } | null>(null)
  const file = useRef<HTMLInputElement>(null)
  const load = useCallback(() => { api.escrow().then(setInfo).catch(() => setInfo(null)) }, [])
  useEffect(load, [load, tick])
  if (!info) return null

  const latest = info.statements[0]
  const off = latest ? [latest.escrow, latest.loan].filter((c) => c && !c.matches).length : 0

  async function read(f: File | undefined) {
    if (!f) return
    setReading(true); setMsg(null); setOpen(true)
    try {
      const r = await api.readMortgageStatement(f)
      setMsg(escrowSummary(r)); load(); onChange()
    } catch (e) { setMsg({ text: (e as ApiError).message, ok: false }) }
    setReading(false)
    if (file.current) file.current.value = ''
  }

  const chip = !latest ? 'Check escrow with a mortgage statement'
    : off === 0 ? `Escrow and loan match ${latest.lender || 'your lender'}`
    : `Mortgage: ${off === 2 ? 'escrow and loan are' : latest.escrow && !latest.escrow.matches ? 'escrow is' : 'loan is'} off`
  const history = [...info.statements].reverse()

  return (
    <section className="bal-check" aria-label="Do escrow and the loan match your mortgage statement?">
      <button className={`chip ${!latest ? '' : off === 0 ? 'chip-good' : 'chip-bad'}`} onClick={() => setOpen(!open)} aria-expanded={open}>
        {off === 0 ? <CircleCheck size={16} aria-hidden="true" /> : <CircleAlert size={16} aria-hidden="true" />}
        {chip}
        <span className="muted small">{open ? 'Hide' : 'See'}</span>
      </button>

      {open && (
        <div className="esc-box">
          <div className="esc-head">
            <span className="small muted">{latest ? `Last statement read: ${longish(latest.statement_date)}` : 'No statement read yet.'}</span>
            <input ref={file} type="file" accept="application/pdf,image/*" hidden onChange={(e) => read(e.target.files?.[0])} />
            <button className="btn btn-small" onClick={() => file.current?.click()} disabled={reading || !info.claude_connected}
              title={info.claude_connected ? undefined : 'Add your Claude key in Settings first'}>
              <FileText size={16} aria-hidden="true" /> {reading ? 'Reading…' : 'Read a mortgage statement'}
            </button>
          </div>
          {msg && <p className={msg.ok ? 'success small' : 'error small'} role="status">{msg.text}</p>}

          {latest && (
            <>
              <Row icon={<PiggyBank size={18} aria-hidden="true" />} title="Escrow" account={info.escrow_account} c={latest.escrow} />
              <Row icon={<House size={18} aria-hidden="true" />} title="Loan balance" account={info.loan_account} c={latest.loan} owed />
              {latest.disbursements.length > 0 && (
                <p className="small muted">
                  Paid from escrow on this statement: {latest.disbursements.map((d) => `${d.label} ${money(d.cents)} (${shortDate(d.date)})`).join(' · ')}
                </p>
              )}
            </>
          )}

          {history.length > 1 && (
            <div className="esc-strip" role="list" aria-label="Every statement read">
              {history.map((s) => (
                <div key={s.id} role="listitem" className="esc-month"
                  aria-label={`${longish(s.statement_date)}: escrow ${s.escrow?.matches ? 'matches' : 'off'}, loan ${s.loan?.matches ? 'matches' : 'off'}`}>
                  <span className="esc-dots">
                    <i className={s.escrow ? (s.escrow.matches ? 'ok' : 'bad') : ''} title="Escrow" />
                    <i className={s.loan ? (s.loan.matches ? 'ok' : 'bad') : ''} title="Loan" />
                  </span>
                  <span>{new Date(s.statement_date + 'T12:00:00').toLocaleDateString(undefined, { month: 'short' })}</span>
                  <small>{s.statement_date.slice(2, 4)}</small>
                </div>
              ))}
              <span className="esc-legend small muted"><i className="ok" /> matches · <i className="bad" /> off · top dot escrow, bottom dot loan</span>
            </div>
          )}
        </div>
      )}
    </section>
  )
}

function Row({ icon, title, account, c, owed }: { icon: ReactNode; title: string; account: string; c: EscrowCmp | null; owed?: boolean }) {
  if (!c) return null
  return (
    <div className={`bal-row ${c.matches ? 'is-ok' : ''}`}>
      <div className="bal-top">
        <span className="bal-name">{icon}{title}</span>
        {c.matches ? <span className="chip chip-good"><Check size={14} aria-hidden="true" /> Matches</span>
          : <span className="chip chip-bad">Off by {money(Math.abs(c.difference_cents))}</span>}
      </div>
      <div className={`bal-nums ${c.matches ? '' : 'bal-off'}`}>
        <div><span>Statement says{owed ? ' (owed)' : ''}</span><strong>{money(c.statement_cents)}</strong></div>
        <div><span>Savannah says</span><strong>{money(c.savannah_cents)}</strong></div>
        <div><span>In your books as</span><strong className="small">{account || '—'}</strong></div>
      </div>
      {c.hint && <p className="small">{c.hint}</p>}
      {c.note && <p className="small muted">Matches {c.note}.</p>}
    </div>
  )
}
