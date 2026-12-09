import { useEffect, useState, useSyncExternalStore, type ReactNode } from 'react'
import { Link } from 'react-router-dom'
import { DollarSign, Percent, Plus } from 'lucide-react'
import { ApiError } from '../api'
import { loadPlaid } from '../components/ConnectBank'
import { cv, pct, usd } from './cvApi'
import { useCv } from './ConvictionApp'

/** Load once per screen with the four states: loading, error, empty (the caller decides), full. */
export function useLoad<T>(fn: () => Promise<T>, deps: unknown[] = []) {
  const [data, setData] = useState<T | null>(null)
  const [error, setError] = useState('')
  const [n, setN] = useState(0)
  useEffect(() => {
    let live = true
    setError('')
    fn().then((d) => live && setData(d)).catch((e: ApiError) => live && setError(e.message))
    return () => { live = false }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [...deps, n])
  return { data, error, reload: () => setN((x) => x + 1) }
}

export function Loading({ rows = 3 }: { rows?: number }) {
  return <div className="cv-skeleton" aria-busy="true" aria-label="Loading">{Array.from({ length: rows }, (_, i) => <span key={i} />)}</div>
}

export function Failed({ error, retry }: { error: string; retry: () => void }) {
  return (
    <div className="cv-panel cv-state" role="alert">
      <b>This didn’t load.</b>
      <p className="muted">{error}</p>
      <button className="btn btn-small" onClick={retry}>Try again</button>
    </div>
  )
}

export function Head({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <header className="cv-head">
      <h1 className="display">{title}</h1>
      {children && <div className="cv-head-tools">{children}</div>}
    </header>
  )
}

export function Panel({ title, action, children, className = '' }: { title?: string; action?: ReactNode; children: ReactNode; className?: string }) {
  return (
    <section className={`cv-panel ${className}`}>
      {(title || action) && <div className="cv-panel-head">{title && <h2>{title}</h2>}{action}</div>}
      {children}
    </section>
  )
}

/** Plaid's own sign-in window for Schwab, Coinbase or any brokerage. Conviction never sees the password. */
export function ConnectButton({ itemId = '', label, primary }: { itemId?: string; label: string; primary?: boolean }) {
  const { refresh } = useCv()
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  async function start() {
    setBusy(true)
    setError('')
    try {
      const [{ link_token }, Plaid] = await Promise.all([cv.linkToken(itemId), loadPlaid()])
      Plaid.create({
        token: link_token,
        onSuccess: async (publicToken, meta) => {
          try {
            await cv.exchange(publicToken, meta.institution?.name || 'Brokerage', itemId)
            refresh()
          } catch (e) { setError((e as ApiError).message) }
          setBusy(false)
        },
        onExit: (err) => {
          if (err) setError(err.display_message || err.error_message || 'The window closed before finishing.')
          setBusy(false)
        },
      }).open()
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Couldn't open Plaid's window. Check this computer's internet connection.")
      setBusy(false)
    }
  }
  return (
    <span className="cv-connect">
      <button className={primary ? 'btn cv-btn-primary' : 'btn btn-small'} onClick={start} disabled={busy}>
        <Plus size={16} aria-hidden="true" /> {busy ? 'Opening…' : label}
      </button>
      {error && <span className="error small" role="alert">{error}</span>}
    </span>
  )
}

/** First visit: nothing connected yet. */
export function Welcome() {
  const { status } = useCv()
  return (
    <section className="cv-welcome">
      <h1 className="display">Bring your accounts in</h1>
      <p className="muted">Connect Schwab and Coinbase through Plaid. Holdings, buys, sells and dividends come in and refresh every six hours.</p>
      {status.plaid_keys ? (
        <div className="cv-welcome-actions">
          <ConnectButton label="Connect Schwab" primary />
          <ConnectButton label="Connect Coinbase" />
        </div>
      ) : (
        <p className="cv-note">Conviction uses the same Plaid keys as Savannah’s Books. Add them in <Link to="/settings">Savannah Settings</Link> first.</p>
      )}
      <p className="muted small">Both buttons open the same Plaid window: search for the institution there. Something Plaid can’t see, like a rental or a CD, goes in <Link to="/conviction/settings">Settings</Link>.</p>
    </section>
  )
}

export function Stat({ label, value, sub, subTone = '' }: { label: string; value: ReactNode; sub?: ReactNode; subTone?: string }) {
  return (
    <div className="cv-stat">
      <span className="cv-stat-label">{label}</span>
      <b className="cv-stat-value">{value}</b>
      {sub && <span className={`cv-stat-sub ${subTone}`}>{sub}</span>}
    </div>
  )
}

export function Tabs<T extends string>({ value, options, onChange, label }: { value: T; options: { id: T; label: string }[]; onChange: (v: T) => void; label: string }) {
  return (
    <div className="cv-tabs" role="tablist" aria-label={label}>
      {options.map((o) => (
        <button key={o.id} role="tab" aria-selected={value === o.id} className={value === o.id ? 'is-on' : ''} onClick={() => onChange(o.id)}>{o.label}</button>
      ))}
    </div>
  )
}

/** Gains as percentages instead of dollars, everywhere in Conviction. Remembered on this device, like the eye. */
const pctWatchers = new Set<() => void>()
let pctOn = localStorage.getItem('cv-pct') === '1'
export function usePctGains(): [boolean, () => void] {
  const on = useSyncExternalStore((f) => { pctWatchers.add(f); return () => { pctWatchers.delete(f) } }, () => pctOn)
  return [on, () => { pctOn = !pctOn; localStorage.setItem('cv-pct', pctOn ? '1' : '0'); pctWatchers.forEach((f) => f()) }]
}

/** A gain's headline and its second line: dollars over percent, or percent over dollars when gains show as percentages.
 *  With no percentage to show (no cost basis), dollars stay the headline. */
export function gainPair(cents: number, pctValue: number | null | undefined, on: boolean, opts: { whole?: boolean } = {}): [string, string] {
  const dollars = usd(cents, { sign: true, ...opts })
  if (pctValue === null || pctValue === undefined) return [dollars, '']
  return on ? [pct(pctValue, true), dollars] : [dollars, pct(pctValue, true)]
}

/** A gain in a table cell: the headline, and the other unit underneath. */
export function GainCell({ cents, pct: p, whole }: { cents: number; pct: number | null | undefined; whole?: boolean }) {
  const [on] = usePctGains()
  const [main, second] = gainPair(cents, p, on, { whole })
  return <>{main}{second && <small>{second}</small>}</>
}

/** The % / $ switch that sits beside the eye. */
export function PctButton() {
  const [on, toggle] = usePctGains()
  const say = on ? 'Show gains in dollars' : 'Show gains as percentages'
  return (
    <button className="cv-icon-btn cv-eye cv-pct-btn" onClick={toggle} aria-pressed={on} aria-label={say} title={say}>
      {on ? <Percent size={15} /> : <DollarSign size={15} />}
    </button>
  )
}
