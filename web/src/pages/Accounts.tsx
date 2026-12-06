import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import { Link } from 'react-router-dom'
import { ArrowDown, ArrowUp, ChevronLeft, Eye, EyeOff, GitMerge, Link2, List, Lock, PencilLine, Plus, Undo2, X } from 'lucide-react'
import {
  api, ApiError, money, shortDate,
  type ChartAccount, type ChartDetail, type ChartInfo, type ChartSide,
} from '../api'

type Tab = 'balance' | 'categories'

const SIDE: Record<ChartSide, { label: string; color: string }> = {
  own: { label: 'You own', color: 'var(--chart-in)' },
  owe: { label: 'You owe', color: 'var(--chart-out)' },
  yours: { label: 'Yours', color: 'var(--chart-eq)' },
  income: { label: 'Money in', color: 'var(--chart-in)' },
  expense: { label: 'Money out', color: 'var(--chart-out)' },
}

// Groups inside each side, in the order they show.
const GROUPS: { side: ChartSide; keys: string[]; title: string }[] = [
  { side: 'own', keys: ['bank'], title: 'Bank accounts' },
  { side: 'own', keys: ['current_asset'], title: 'Other current assets' },
  { side: 'own', keys: ['fixed'], title: 'Property and equipment' },
  { side: 'own', keys: ['ar'], title: 'Money owed to you' },
  { side: 'own', keys: ['other_asset'], title: 'Other assets' },
  { side: 'owe', keys: ['card'], title: 'Credit cards' },
  { side: 'owe', keys: ['long_liab'], title: 'Loans and mortgages' },
  { side: 'owe', keys: ['current_liab'], title: 'Short-term debt' },
  { side: 'owe', keys: ['ap'], title: 'Bills to pay' },
  { side: 'yours', keys: ['equity'], title: "Owner's equity" },
  { side: 'income', keys: ['income'], title: 'Income' },
  { side: 'income', keys: ['other_income'], title: 'Other income' },
  { side: 'expense', keys: ['expense'], title: 'Expenses' },
  { side: 'expense', keys: ['cogs'], title: 'Cost of goods sold' },
  { side: 'expense', keys: ['other_expense'], title: 'Other expenses' },
]

const BALANCE_SIDES: ChartSide[] = ['own', 'owe', 'yours']
const familyOf = (side: ChartSide): Tab => (BALANCE_SIDES.includes(side) ? 'balance' : 'categories')

export function parseMoney(s: string): number | null {
  const t = s.replace(/[$,\s]/g, '')
  if (!t) return null
  const neg = /^[-−(]/.test(t)
  const n = Number(t.replace(/[-−()]/g, ''))
  if (!Number.isFinite(n)) return null
  return Math.round(n * 100) * (neg ? -1 : 1)
}

const today = () => new Date().toLocaleDateString('en-CA') // YYYY-MM-DD, local

export default function Accounts() {
  const [info, setInfo] = useState<ChartInfo | null>(null)
  const [error, setError] = useState('')
  const [tab, setTab] = useState<Tab>('balance')
  const [showHidden, setShowHidden] = useState(false)
  const [panel, setPanel] = useState<{ kind: 'new' } | { kind: 'account'; id: number } | null>(null)
  const [flash, setFlash] = useState('')

  const load = useCallback(() => {
    api.chart().then((x) => { setInfo(x); setError('') }).catch((e: ApiError) => setError(e.message))
  }, [])
  useEffect(load, [load])

  if (error && !info) return <p className="error" role="alert">{error}</p>
  if (!info) return null

  const visible = info.accounts.filter((a) => familyOf(a.side) === tab && (a.active || showHidden))
  const hiddenCount = info.accounts.filter((a) => familyOf(a.side) === tab && !a.active).length
  const done = (msg: string) => { setFlash(msg); load() }

  return (
    <div className="acc">
      <header className="acc-head">
        <div className="acc-title">
          <Link to="/books" className="acc-back"><ChevronLeft size={16} aria-hidden="true" /> Books</Link>
          <h1 className="display">Accounts</h1>
          <p className="muted">{tab === 'balance' ? "What you own, what you owe, and what's left for you." : `Where money comes from and goes, in ${info.year} so far.`}</p>
        </div>
        <button className="btn btn-money" onClick={() => setPanel({ kind: 'new' })}>
          <Plus size={18} strokeWidth={2.4} aria-hidden="true" /> {tab === 'balance' ? 'New account' : 'New category'}
        </button>
      </header>

      <div className="tabs" role="tablist">
        <button role="tab" aria-selected={tab === 'balance'} className={tab === 'balance' ? 'is-on' : ''} onClick={() => setTab('balance')}>Balance accounts</button>
        <button role="tab" aria-selected={tab === 'categories'} className={tab === 'categories' ? 'is-on' : ''} onClick={() => setTab('categories')}>Categories</button>
      </div>

      {flash && <p className="success" role="status">{flash}</p>}

      {tab === 'balance' ? <BalanceTotals info={info} /> : <CategoryTotals info={info} />}

      <div className="acc-cols">
        {tab === 'balance' ? (
          <>
            <SideCard side="own" total={info.totals.own} accounts={visible} onOpen={(id) => setPanel({ kind: 'account', id })} />
            <div className="acc-stack">
              <SideCard side="owe" total={info.totals.owe} accounts={visible} onOpen={(id) => setPanel({ kind: 'account', id })} />
              <SideCard side="yours" total={info.totals.yours} accounts={visible} onOpen={(id) => setPanel({ kind: 'account', id })}>
                <div className="acc-profit">
                  <span><span>Profit so far</span><small>Worked out from income and expenses</small></span>
                  <span className="acc-amt">{signed(info.profit_so_far)}</span>
                </div>
              </SideCard>
            </div>
          </>
        ) : (
          <>
            <SideCard side="income" total={info.totals.income} accounts={visible} onOpen={(id) => setPanel({ kind: 'account', id })} />
            <SideCard side="expense" total={info.totals.expense} accounts={visible} onOpen={(id) => setPanel({ kind: 'account', id })} />
          </>
        )}
      </div>

      {hiddenCount > 0 && (
        <button className="acc-hidden-btn" onClick={() => setShowHidden((v) => !v)}>
          {showHidden ? <Eye size={18} aria-hidden="true" /> : <EyeOff size={18} aria-hidden="true" />}
          {hiddenCount} hidden {hiddenCount === 1 ? (tab === 'balance' ? 'account' : 'category') : (tab === 'balance' ? 'accounts' : 'categories')} · {showHidden ? 'Hide them again' : 'Show'}
        </button>
      )}

      {panel?.kind === 'new' && (
        <NewPanel info={info} tab={tab} onClose={() => setPanel(null)}
          onDone={(name) => { setPanel(null); done(`Added “${name}”.`) }} />
      )}
      {panel?.kind === 'account' && (
        <AccountPanel key={panel.id} id={panel.id} info={info} onClose={() => setPanel(null)}
          onChanged={(msg, close) => { if (close) setPanel(null); done(msg) }} />
      )}
    </div>
  )
}

function signed(cents: number) {
  return cents < 0 ? `−${money(cents)}` : money(cents)
}

// ---------- the totals band ----------

function BalanceTotals({ info }: { info: ChartInfo }) {
  const own = Math.max(info.totals.own, 1)
  const owePct = Math.min(100, Math.max(0, (info.totals.owe / own) * 100))
  const yoursPct = Math.max(0, 100 - owePct)
  return (
    <section className="acc-totals" aria-label="Totals">
      <div className="acc-tiles">
        <Tile side="own" cents={info.totals.own} />
        <Tile side="owe" cents={info.totals.owe} />
        <Tile side="yours" cents={info.totals.yours} label="Yours (owner's share)" />
      </div>
      <div className="acc-bar" role="img" aria-label={`Of what you own, ${Math.round(owePct)}% is owed and ${Math.round(yoursPct)}% is yours`}>
        <span style={{ width: `${owePct}%`, background: 'var(--chart-out)' }} />
        <span style={{ width: `${yoursPct}%`, background: 'var(--chart-eq)' }} />
      </div>
      <p className="small muted">
        Of every $1 you own, <b>{Math.round(owePct)}¢ is owed</b> and <b>{Math.round(yoursPct)}¢ is yours</b>.
      </p>
    </section>
  )
}

function CategoryTotals({ info }: { info: ChartInfo }) {
  const max = Math.max(info.totals.income, info.totals.expense, 1)
  const profit = info.totals.income - info.totals.expense
  return (
    <section className="acc-totals" aria-label="This year">
      <div className="acc-tiles">
        <Tile side="income" cents={info.totals.income} />
        <Tile side="expense" cents={info.totals.expense} />
        <div className="acc-tile">
          <span className="acc-tile-label">{profit >= 0 ? 'Profit' : 'Loss'} in {info.year}</span>
          <span className="acc-tile-value">{signed(profit)}</span>
        </div>
      </div>
      <div className="acc-bars">
        <div className="bar-row"><span className="bar-name">In</span><span className="bar"><span className="bar-in" style={{ width: `${(info.totals.income / max) * 100}%` }} /></span></div>
        <div className="bar-row"><span className="bar-name">Out</span><span className="bar"><span className="bar-out" style={{ width: `${(info.totals.expense / max) * 100}%` }} /></span></div>
      </div>
    </section>
  )
}

function Tile({ side, cents, label }: { side: ChartSide; cents: number; label?: string }) {
  return (
    <div className="acc-tile">
      <span className="acc-tile-label"><i className="acc-dot" style={{ background: SIDE[side].color }} />{label ?? SIDE[side].label}</span>
      <span className="acc-tile-value">{signed(cents)}</span>
    </div>
  )
}

// ---------- one side (own / owe / yours / in / out) ----------

type Row = ChartAccount & { depth: number; rolled: number; label: string }

function treeRows(accounts: ChartAccount[]): Row[] {
  const byName = new Map(accounts.map((a) => [a.name, a]))
  const depth = (a: ChartAccount): number => (a.parent && byName.has(a.parent) ? depth(byName.get(a.parent)!) + 1 : 0)
  return [...accounts]
    .sort((a, b) => a.name.localeCompare(b.name, undefined, { sensitivity: 'base', numeric: true }))
    .map((a) => {
      const d = depth(a)
      const rolled = a.cents + accounts.filter((x) => x.name.startsWith(a.name + ':')).reduce((s, x) => s + x.cents, 0)
      return { ...a, depth: d, rolled, label: d > 0 ? a.short : a.name }
    })
}

function SideCard({ side, total, accounts, onOpen, children }: {
  side: ChartSide; total: number; accounts: ChartAccount[]; onOpen: (id: number) => void; children?: ReactNode
}) {
  const groups = GROUPS.filter((g) => g.side === side)
    .map((g) => ({ ...g, rows: treeRows(accounts.filter((a) => g.keys.includes(a.type_key))) }))
    .filter((g) => g.rows.length > 0)
  // Groups with money first; quiet ones at the bottom.
  const busy = groups.filter((g) => g.rows.some((r) => r.rolled !== 0))
  const quiet = groups.filter((g) => !g.rows.some((r) => r.rolled !== 0))
  return (
    <section className="acc-card" aria-label={SIDE[side].label}>
      <div className="acc-card-top" style={{ background: SIDE[side].color }} />
      <h2 className="acc-card-head">{SIDE[side].label}<span>{signed(total)}</span></h2>
      {[...busy, ...quiet].map((g) => <Group key={g.title} title={g.title} rows={g.rows} onOpen={onOpen} side={side} />)}
      {children}
    </section>
  )
}

function Group({ title, rows, onOpen, side }: { title: string; rows: Row[]; onOpen: (id: number) => void; side: ChartSide }) {
  const [open, setOpen] = useState(false)
  const shown = rows.filter((r) => r.rolled !== 0 || !r.active)
  const empty = rows.filter((r) => r.rolled === 0 && r.active)
  const total = rows.filter((r) => r.depth === 0).reduce((s, r) => s + r.rolled, 0)
  const quietWord = side === 'income' || side === 'expense' ? 'with nothing this year' : 'empty'
  const preview = empty.length <= 3 ? ` (${empty.map((r) => r.label).join(', ')})` : ''
  return (
    <div className="acc-group">
      <div className="acc-group-head"><span>{title}</span>{side !== 'yours' && <span>{signed(total)}</span>}</div>
      {(open ? rows : shown).map((r) => (
        <button key={r.id} className={`acc-row${r.depth === 0 && rows.some((x) => x.parent === r.name) ? ' is-parent' : ''}${r.active ? '' : ' is-hidden'}`}
          style={{ paddingLeft: 12 + r.depth * 20 }} onClick={() => onOpen(r.id)}>
          <span className="acc-name">{r.label}</span>
          {r.linked && <span className="acc-pill" title={r.linked}><Link2 size={12} aria-hidden="true" /> {r.linked_short}</span>}
          {r.protected && <Lock size={14} className="muted" aria-label="Used by Savannah" />}
          {!r.active && <span className="acc-pill acc-pill-quiet">Hidden</span>}
          <span className="acc-amt">{signed(r.rolled)}</span>
        </button>
      ))}
      {empty.length > 0 && (
        <button className="acc-more" onClick={() => setOpen((v) => !v)} aria-expanded={open}>
          {open ? `Tuck away the ${empty.length} ${quietWord}` : `+ ${empty.length} ${quietWord}${preview}`}
        </button>
      )}
    </div>
  )
}

// ---------- side panel shell ----------

function Panel({ title, label, onClose, children }: { title: ReactNode; label: string; onClose: () => void; children: ReactNode }) {
  const ref = useRef<HTMLElement>(null)
  const close = useRef(onClose)
  close.current = onClose
  useEffect(() => {
    if (!ref.current?.contains(document.activeElement)) ref.current?.focus()
    const esc = (e: KeyboardEvent) => { if (e.key === 'Escape') close.current() }
    window.addEventListener('keydown', esc)
    return () => window.removeEventListener('keydown', esc)
  }, [])
  return (
    <div className="drill-backdrop" onClick={onClose}>
      <aside ref={ref} tabIndex={-1} className="acc-panel" role="dialog" aria-modal="true" aria-label={label} onClick={(e) => e.stopPropagation()}>
        <header className="acc-panel-head">
          <div>{title}</div>
          <button className="acc-close" onClick={onClose} aria-label="Close"><X size={18} aria-hidden="true" /></button>
        </header>
        {children}
      </aside>
    </div>
  )
}

function KindLine({ side, label }: { side: ChartSide; label: string }) {
  return <span className="acc-kind"><i className="acc-dot" style={{ background: SIDE[side].color }} />{SIDE[side].label} · {label}</span>
}

// Accounts a given one may sit inside: same family, not itself or anything inside it.
function parentChoices(info: ChartInfo, family: Tab, self?: ChartAccount) {
  return info.accounts
    .filter((a) => familyOf(a.side) === family && a.active)
    .filter((a) => !self || (a.id !== self.id && !a.name.startsWith(self.name + ':')))
    .sort((a, b) => a.name.localeCompare(b.name, undefined, { numeric: true }))
}

// ---------- new account ----------

function NewPanel({ info, tab, onClose, onDone }: { info: ChartInfo; tab: Tab; onClose: () => void; onDone: (name: string) => void }) {
  const sides: ChartSide[] = tab === 'balance' ? ['own', 'owe', 'yours'] : ['income', 'expense']
  const types = info.types.filter((t) => sides.includes(t.side))
  const [name, setName] = useState('')
  const [typeKey, setTypeKey] = useState(types[0].key)
  const [parent, setParent] = useState<number | null>(null)
  const [note, setNote] = useState('')
  const [amount, setAmount] = useState('')
  const [when, setWhen] = useState(today())
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  async function save() {
    setError('')
    const cents = amount.trim() ? parseMoney(amount) : null
    if (amount.trim() && cents === null) { setError('That starting balance isn’t a number.'); return }
    setBusy(true)
    try {
      const r = await api.addChartAccount({ name, type_key: typeKey, parent_id: parent, description: note, opening_cents: cents, opening_date: when })
      onDone(r.name)
    } catch (e) {
      setError((e as ApiError).message)
      setBusy(false)
    }
  }

  return (
    <Panel label={tab === 'balance' ? 'New account' : 'New category'} onClose={onClose}
      title={<h2 className="acc-panel-title">{tab === 'balance' ? 'New account' : 'New category'}</h2>}>
      <form className="acc-form" onSubmit={(e) => { e.preventDefault(); save() }}>
        <label className="field"><span>Name</span>
          <input value={name} onChange={(e) => setName(e.target.value)} placeholder={tab === 'balance' ? 'e.g. Chase Savings' : 'e.g. Pool service'} autoFocus />
        </label>

        <fieldset className="acc-kinds">
          <legend>What is it?</legend>
          {sides.map((s) => (
            <div key={s} className="acc-kind-group">
              <span className="acc-kind-cap"><i className="acc-dot" style={{ background: SIDE[s].color }} />{SIDE[s].label}</span>
              <div className="acc-chips">
                {types.filter((t) => t.side === s).map((t) => (
                  <button type="button" key={t.key} className={`acc-chip${typeKey === t.key ? ' is-on' : ''}`} aria-pressed={typeKey === t.key} onClick={() => setTypeKey(t.key)}>
                    {typeKey === t.key && '✓ '}{t.label}
                  </button>
                ))}
              </div>
            </div>
          ))}
        </fieldset>

        <label className="field"><span>Inside another account? <small>(optional)</small></span>
          <select className="cat-select" value={parent ?? ''} onChange={(e) => setParent(e.target.value ? Number(e.target.value) : null)}>
            <option value="">No — on its own</option>
            {parentChoices(info, tab).map((a) => <option key={a.id} value={a.id}>{a.name}</option>)}
          </select>
        </label>

        {tab === 'balance' && (
          <div className="acc-soft">
            <span className="acc-soft-title">Starting balance <small>(optional)</small></span>
            <div className="acc-two">
              <label className="field"><small>Amount{typeKey && info.types.find((t) => t.key === typeKey)?.side === 'owe' ? ' owed' : ''}</small>
                <input inputMode="decimal" value={amount} onChange={(e) => setAmount(e.target.value)} placeholder="$0.00" />
              </label>
              <label className="field"><small>On</small><input type="date" value={when} onChange={(e) => setWhen(e.target.value)} /></label>
            </div>
            <p className="small muted">Savannah balances it against <b>Opening balance equity</b>, like QuickBooks does.</p>
          </div>
        )}

        <label className="field"><span>Note <small>(optional)</small></span>
          <input value={note} onChange={(e) => setNote(e.target.value)} />
        </label>

        {error && <p className="error" role="alert">{error}</p>}
        <div className="acc-actions">
          <button type="button" className="btn" onClick={onClose}>Cancel</button>
          <button type="submit" className="btn btn-money acc-grow" disabled={busy || !name.trim()}>{busy ? 'Adding…' : tab === 'balance' ? 'Create account' : 'Create category'}</button>
        </div>
      </form>
    </Panel>
  )
}

// ---------- one account ----------

function AccountPanel({ id, info, onClose, onChanged }: {
  id: number; info: ChartInfo; onClose: () => void; onChanged: (msg: string, close: boolean) => void
}) {
  const acct = info.accounts.find((a) => a.id === id)
  const [d, setD] = useState<ChartDetail | null>(null)
  const [more, setMore] = useState<ChartDetail['entries']>([])
  const [error, setError] = useState('')
  const [dialog, setDialog] = useState<'' | 'balance' | 'remove-merge' | 'remove'>('')
  const entriesRef = useRef<HTMLElement>(null)

  const reload = useCallback(() => {
    api.chartAccount(id).then((x) => { setD(x); setMore([]) }).catch((e: ApiError) => setError(e.message))
  }, [id])
  useEffect(reload, [reload])

  const family = acct ? familyOf(acct.side) : 'balance'
  const parentAcct = acct?.parent ? info.accounts.find((a) => a.name === acct.parent) : undefined
  const [name, setName] = useState(acct?.short ?? '')
  const [typeKey, setTypeKey] = useState(acct?.type_key ?? '')
  const [parent, setParent] = useState<number | null>(parentAcct?.id ?? null)
  const [note, setNote] = useState(acct?.description ?? '')
  const [saving, setSaving] = useState(false)

  if (!acct) return null
  const isBalance = family === 'balance'
  const locked = !!acct.linked || !!acct.protected
  const dirty = name.trim() !== acct.short || typeKey !== acct.type_key || parent !== (parentAcct?.id ?? null) || note !== acct.description

  async function save() {
    if (!acct) return
    setSaving(true); setError('')
    const body: Parameters<typeof api.changeChartAccount>[1] = {}
    if (name.trim() !== acct.short) body.name = name
    if (parent !== (parentAcct?.id ?? null)) { body.move = true; body.parent_id = parent }
    if (typeKey !== acct.type_key) body.type_key = typeKey
    if (note !== acct.description) body.description = note
    try {
      const r = await api.changeChartAccount(acct.id, body)
      onChanged(`Saved “${r.name}”.`, true)
    } catch (e) {
      setError((e as ApiError).message); setSaving(false)
    }
  }

  async function toggleHidden() {
    if (!acct) return
    try {
      await api.changeChartAccount(acct.id, { active: !acct.active })
      onChanged(acct.active ? `“${acct.name}” is hidden.` : `“${acct.name}” is back.`, true)
    } catch (e) { setError((e as ApiError).message) }
  }

  async function undo(txnId: number) {
    try { await api.undoChartEntry(txnId); reload(); onChanged('Undone.', false) } catch (e) { setError((e as ApiError).message) }
  }

  async function showMore() {
    if (!d) return
    const x = await api.chartAccount(id, d.entries.length + more.length)
    setMore((m) => [...m, ...x.entries])
  }

  const entries = d ? [...d.entries, ...more] : []
  const typeLabel = info.types.find((t) => t.key === acct.type_key)?.label ?? acct.type_label

  return (
    <Panel label={acct.name} onClose={onClose}
      title={<><KindLine side={acct.side} label={typeLabel} />{acct.parent && <span className="small muted">Inside {acct.parent.replaceAll(':', ' › ')}</span>}<h2 className="acc-panel-title">{acct.parent ? acct.short : acct.name}</h2></>}>
      {d ? <Trend d={d} side={acct.side} year={info.year} /> : <div className="acc-trend acc-trend-wait" aria-busy="true" />}

      <div className="acc-quick">
        {isBalance && (
          <button className="acc-act" onClick={() => setDialog('balance')} disabled={!!acct.linked}
            title={acct.linked ? 'The bank keeps this balance up to date' : undefined}>
            <PencilLine size={20} aria-hidden="true" /> Set balance
          </button>
        )}
        <button className="acc-act" onClick={() => entriesRef.current?.scrollIntoView({ behavior: 'smooth' })}>
          <List size={20} aria-hidden="true" /> See entries
        </button>
        <button className="acc-act" onClick={() => setDialog('remove-merge')} disabled={locked || (d?.children ?? 0) > 0}>
          <GitMerge size={20} aria-hidden="true" /> Merge into…
        </button>
        <button className="acc-act" onClick={toggleHidden} disabled={locked}>
          {acct.active ? <EyeOff size={20} aria-hidden="true" /> : <Eye size={20} aria-hidden="true" />} {acct.active ? 'Hide' : 'Show again'}
        </button>
      </div>
      {acct.linked && <p className="small muted"><Link2 size={13} aria-hidden="true" /> Linked to {acct.linked}: you can rename it; the bank keeps its balance.</p>}
      {acct.protected && <p className="small muted"><Lock size={13} aria-hidden="true" /> {acct.protected}</p>}

      <form className="acc-form" onSubmit={(e) => { e.preventDefault(); save() }}>
        <label className="field"><span>Name</span>
          <input value={name} onChange={(e) => setName(e.target.value)} disabled={!!acct.protected} />
        </label>
        <div className="acc-two">
          <label className="field"><span>What is it?</span>
            <select className="cat-select" value={typeKey} onChange={(e) => setTypeKey(e.target.value)} disabled={locked}>
              {(Object.keys(SIDE) as ChartSide[]).filter((s) => familyOf(s) === family).map((s) => (
                <optgroup key={s} label={SIDE[s].label}>
                  {info.types.filter((t) => t.side === s).map((t) => <option key={t.key} value={t.key}>{t.label}</option>)}
                </optgroup>
              ))}
              {!info.types.some((t) => t.key === acct.type_key) && <option value={acct.type_key}>{acct.type_label}</option>}
            </select>
          </label>
          <label className="field"><span>Inside</span>
            <select className="cat-select" value={parent ?? ''} onChange={(e) => setParent(e.target.value ? Number(e.target.value) : null)} disabled={!!acct.protected}>
              <option value="">On its own</option>
              {parentChoices(info, family, acct).map((a) => <option key={a.id} value={a.id}>{a.name}</option>)}
            </select>
          </label>
        </div>
        <label className="field"><span>Note</span><input value={note} onChange={(e) => setNote(e.target.value)} /></label>
        {(d?.children ?? 0) > 0 && name.trim() !== acct.short && (
          <p className="small muted">The {d!.children} account{d!.children === 1 ? '' : 's'} inside it get the new name too.</p>
        )}
        {error && <p className="error" role="alert">{error}</p>}
        {dirty && (
          <div className="acc-actions">
            <button type="submit" className="btn btn-money acc-grow" disabled={saving || !name.trim()}>{saving ? 'Saving…' : 'Save changes'}</button>
          </div>
        )}
      </form>

      <section ref={entriesRef} className="acc-entries" aria-label="Entries">
        <h3>{d ? `${d.total_entries} ${d.total_entries === 1 ? 'entry' : 'entries'}` : 'Entries'}</h3>
        {d && d.total_entries === 0 && <p className="small muted">Nothing here yet.</p>}
        <ul>
          {entries.map((e, i) => (
            <li key={`${e.txn_id}-${i}`}>
              <span className="acc-e-date">{shortDate(e.date)}<small>{e.date.slice(0, 4)}</small></span>
              <span className="acc-e-desc"><strong>{e.description || '—'}</strong>{e.other && <small>{e.other}</small>}</span>
              <span className="acc-e-amt">
                {money(e.cents, true)}
                {e.can_undo && <button className="acc-undo" onClick={() => undo(e.txn_id)}><Undo2 size={13} aria-hidden="true" /> Undo</button>}
              </span>
            </li>
          ))}
        </ul>
        {d && entries.length < d.total_entries && <button className="btn btn-small" onClick={showMore}>Show more</button>}
      </section>

      <footer className="acc-panel-foot">
        <button className="acc-remove" onClick={() => setDialog('remove')} disabled={locked}>Remove…</button>
        <span className="small muted">
          {acct.linked ? 'Linked to the bank, so it stays.' : acct.protected ? 'Savannah needs this one.' : d && !d.can_delete ? 'Has entries — merge or hide instead of delete.' : ''}
        </span>
      </footer>

      {dialog === 'balance' && d && (
        <SetBalanceDialog acct={acct} info={info} onClose={() => setDialog('')}
          onDone={(msg) => { setDialog(''); reload(); onChanged(msg, false) }} />
      )}
      {(dialog === 'remove' || dialog === 'remove-merge') && d && (
        <RemoveDialog acct={acct} detail={d} info={info} start={dialog === 'remove-merge' ? 'merge' : d.can_delete ? 'delete' : 'merge'}
          onClose={() => setDialog('')} onDone={(msg) => { setDialog(''); onChanged(msg, true) }} />
      )}
    </Panel>
  )
}

function Trend({ d, side, year }: { d: ChartDetail; side: ChartSide; year: number }) {
  const isBalance = BALANCE_SIDES.includes(side)
  const vals = d.months.map((m) => m.cents)
  const hi = Math.max(...vals), lo = Math.min(...vals)
  // Balances: zoom in on the change so a slow trend shows. Monthly totals: from zero.
  const h = (v: number) => {
    if (isBalance) return hi === lo ? (hi === 0 ? 3 : 60) : 12 + ((v - lo) / (hi - lo)) * 88
    const top = Math.max(...vals.map(Math.abs), 1)
    return Math.max(2, (Math.abs(v) / top) * 100)
  }
  const change = vals[vals.length - 1] - vals[0]
  return (
    <section className="acc-trend">
      <div className="acc-trend-top">
        <span className="acc-big">{signed(d.cents)}</span>
        <span className="muted">{isBalance ? (side === 'owe' ? 'owed' : 'balance') : `in ${year} so far`}</span>
      </div>
      <div className="acc-spark" role="img"
        aria-label={isBalance ? `Balance from ${d.months[0].label} to ${d.months[d.months.length - 1].label}` : `Each month from ${d.months[0].label} to ${d.months[d.months.length - 1].label}`}>
        {d.months.map((m, i) => (
          <span key={i} title={`${m.label}: ${signed(m.cents)}`} style={{ height: `${h(m.cents)}%`, background: i === vals.length - 1 ? 'var(--bark)' : SIDE[side].color }} />
        ))}
      </div>
      <div className="acc-spark-labels small muted"><span>{d.months[0].label}</span><span>{d.months[d.months.length - 1].label}</span></div>
      {isBalance && (
        <p className="small muted">
          {change === 0 ? `No change since ${d.months[0].label}` : (
            <><b>{change < 0 ? <ArrowDown size={13} aria-hidden="true" /> : <ArrowUp size={13} aria-hidden="true" />} {change < 0 ? 'Down' : 'Up'} {money(change)}</b> since {d.months[0].label}</>
          )}
        </p>
      )}
      {!isBalance && <p className="small muted">Each bar is one month.</p>}
    </section>
  )
}

// ---------- dialogs ----------

function Dialog({ label, onClose, children }: { label: string; onClose: () => void; children: ReactNode }) {
  return (
    <div className="acc-dialog-back" onClick={(e) => { e.stopPropagation(); onClose() }}>
      <div className="acc-dialog" role="dialog" aria-modal="true" aria-label={label} onClick={(e) => e.stopPropagation()}>
        {children}
      </div>
    </div>
  )
}

function SetBalanceDialog({ acct, info, onClose, onDone }: {
  acct: ChartAccount; info: ChartInfo; onClose: () => void; onDone: (msg: string) => void
}) {
  const [amount, setAmount] = useState('')
  const [when, setWhen] = useState(today())
  const [now, setNow] = useState<number | null>(null)
  const obe = info.accounts.find((a) => a.name.toLowerCase() === 'opening balance equity')
  const [other, setOther] = useState<number | null>(obe?.id ?? null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  useEffect(() => {
    if (!when) return
    api.balanceOn(acct.id, when).then((x) => setNow(x.cents)).catch(() => setNow(null))
  }, [acct.id, when])

  const target = parseMoney(amount)
  const diff = target !== null && now !== null ? target - now : null
  const top = Math.max(Math.abs(now ?? 0), Math.abs(target ?? 0), 1)
  const what = acct.side === 'owe' ? 'Owed' : 'Balance'

  async function save() {
    if (target === null) { setError('Type the balance from your statement.'); return }
    setBusy(true); setError('')
    try {
      const r = await api.setBalance(acct.id, target, when, other)
      onDone(r.difference_cents === 0 ? 'Already matched — nothing to change.' : `Balance set. Added one entry of ${money(r.difference_cents, true)}.`)
    } catch (e) { setError((e as ApiError).message); setBusy(false) }
  }

  const choices = info.accounts.filter((a) => a.active && a.id !== acct.id).sort((a, b) => a.name.localeCompare(b.name))
  return (
    <Dialog label="Set balance" onClose={onClose}>
      <h2 className="acc-panel-title">Set balance</h2>
      <p className="muted">{acct.name} · copy the number from your statement</p>
      <div className="acc-two">
        <label className="field"><span>Statement says</span><input inputMode="decimal" value={amount} onChange={(e) => setAmount(e.target.value)} placeholder="$0.00" autoFocus /></label>
        <label className="field"><span>On</span><input type="date" value={when} onChange={(e) => setWhen(e.target.value)} /></label>
      </div>
      <section className="acc-soft" aria-label="Before and after">
        <div className="acc-cmp"><span>Savannah shows</span><b>{now === null ? '…' : signed(now)}</b></div>
        <div className="acc-cmp-bar" style={{ width: `${(Math.abs(now ?? 0) / top) * 100}%`, background: SIDE[acct.side].color }} />
        <div className="acc-cmp"><span>Your statement</span><b>{target === null ? '—' : signed(target)}</b></div>
        <div className="acc-cmp-bar" style={{ width: `${(Math.abs(target ?? 0) / top) * 100}%`, background: SIDE[acct.side].color }} />
        {diff !== null && (
          <div className="acc-diff">
            {diff === 0 ? 'Already matches.' : <>{diff < 0 ? <ArrowDown size={20} aria-hidden="true" /> : <ArrowUp size={20} aria-hidden="true" />} {what} goes {diff < 0 ? 'down' : 'up'} by <b>{money(diff)}</b></>}
          </div>
        )}
      </section>
      <label className="field"><span>Put the difference in</span>
        <select className="cat-select" value={other ?? ''} onChange={(e) => setOther(e.target.value ? Number(e.target.value) : null)}>
          {!obe && <option value="">Opening balance equity</option>}
          {choices.map((a) => <option key={a.id} value={a.id}>{a.name}</option>)}
        </select>
        <small>Savannah adds one entry on that date. You can undo it from this account.</small>
      </label>
      {error && <p className="error" role="alert">{error}</p>}
      <div className="acc-actions">
        <button className="btn" onClick={onClose}>Cancel</button>
        <button className="btn btn-money acc-grow" onClick={save} disabled={busy || target === null || diff === 0}>{busy ? 'Saving…' : 'Set balance'}</button>
      </div>
    </Dialog>
  )
}

function RemoveDialog({ acct, detail, info, start, onClose, onDone }: {
  acct: ChartAccount; detail: ChartDetail; info: ChartInfo; start: 'merge' | 'hide' | 'delete'; onClose: () => void; onDone: (msg: string) => void
}) {
  const targets = useMemo(() => info.accounts
    .filter((a) => a.side === acct.side && a.active && a.id !== acct.id && !a.name.startsWith(acct.name + ':'))
    .sort((a, b) => a.name.localeCompare(b.name, undefined, { numeric: true })), [info, acct])
  const [how, setHow] = useState<'merge' | 'hide' | 'delete'>(start)
  const best = [...targets].sort((a, b) =>
    Number(b.type_key === acct.type_key) - Number(a.type_key === acct.type_key) ||
    Number(!!b.linked) - Number(!!a.linked) || Math.abs(b.cents) - Math.abs(a.cents))[0]
  const [into, setInto] = useState<number>(best?.id ?? 0)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const target = targets.find((a) => a.id === into)
  const hasKids = detail.children > 0

  async function go() {
    setBusy(true); setError('')
    try {
      if (how === 'merge') {
        const r = await api.mergeChartAccount(acct.id, into)
        onDone(`Merged into “${r.into}” (${r.moved} ${r.moved === 1 ? 'entry' : 'entries'} moved).`)
      } else if (how === 'hide') {
        await api.changeChartAccount(acct.id, { active: false })
        onDone(`“${acct.name}” is hidden.`)
      } else {
        await api.deleteChartAccount(acct.id)
        onDone(`“${acct.name}” is deleted.`)
      }
    } catch (e) { setError((e as ApiError).message); setBusy(false) }
  }

  const label = how === 'merge' ? 'Merge and remove' : how === 'hide' ? 'Hide it' : 'Delete it'
  return (
    <Dialog label={`Remove ${acct.name}`} onClose={onClose}>
      <h2 className="acc-panel-title">Remove “{acct.short}”?</h2>
      <p className="muted">Pick what happens to it.</p>
      <label className={`acc-opt${how === 'merge' ? ' is-on' : ''}${hasKids ? ' is-off' : ''}`}>
        <input type="radio" name="how" checked={how === 'merge'} onChange={() => setHow('merge')} disabled={hasKids} />
        <span className="acc-opt-body">
          <b>Merge into another account</b>
          <small>{hasKids ? 'It has accounts inside it — move or merge those first.' : 'Its entries and rules move over. Then it’s gone.'}</small>
          {how === 'merge' && (
            <select className="cat-select" value={into} onChange={(e) => setInto(Number(e.target.value))} aria-label="Merge into">
              {targets.map((a) => <option key={a.id} value={a.id}>{a.name}</option>)}
            </select>
          )}
          {how === 'merge' && target?.linked && <small>{target.name} is linked to {target.linked}: these entries will count in its Chase balance check.</small>}
        </span>
      </label>
      <label className={`acc-opt${how === 'hide' ? ' is-on' : ''}`}>
        <input type="radio" name="how" checked={how === 'hide'} onChange={() => setHow('hide')} />
        <span className="acc-opt-body"><b>Hide it</b><small>History stays in your reports. It stops showing in lists and category pickers. You can show it again any time.</small></span>
      </label>
      <label className={`acc-opt${how === 'delete' ? ' is-on' : ''}${detail.can_delete ? '' : ' is-off'}`}>
        <input type="radio" name="how" checked={how === 'delete'} onChange={() => setHow('delete')} disabled={!detail.can_delete} />
        <span className="acc-opt-body"><b>Delete it</b><small>{detail.can_delete ? 'Nothing uses it, so this is allowed.' : 'Only for accounts nothing uses. This one is used, so merge or hide it.'}</small></span>
      </label>
      {error && <p className="error" role="alert">{error}</p>}
      <div className="acc-actions">
        <button className="btn" onClick={onClose}>Cancel</button>
        <button className="btn acc-grow acc-danger" onClick={go} disabled={busy || (how === 'merge' && !into)}>{busy ? 'Working…' : label}</button>
      </div>
    </Dialog>
  )
}
