import { useState, type FormEvent } from 'react'
import { Link } from 'react-router-dom'
import { ApiError } from '../api'
import { cv, usd, type Asset, type AssetInput } from './cvApi'
import { useCv } from './ConvictionApp'
import { ConnectButton, Failed, Head, Loading, Panel, useLoad } from './Parts'

const toCents = (s: string) => Math.round((parseFloat(s.replace(/[^0-9.-]/g, '')) || 0) * 100)
const dollars = (c: number) => (c ? String(c / 100) : '')

function AssetForm({ start, onDone, onCancel }: { start?: Asset; onDone: () => void; onCancel?: () => void }) {
  const [f, setF] = useState({
    name: start?.name ?? '', kind: start?.kind ?? 'Real estate', value: dollars(start?.value_cents ?? 0),
    invested: dollars(start?.invested_cents ?? 0), income: dollars(start?.annual_income_cents ?? 0),
  })
  const [err, setErr] = useState('')
  async function save(e: FormEvent) {
    e.preventDefault()
    const body: AssetInput = { name: f.name, kind: f.kind, value_cents: toCents(f.value), invested_cents: toCents(f.invested), annual_income_cents: toCents(f.income) }
    try {
      if (start) await cv.changeAsset(start.id, body); else await cv.addAsset(body)
      onDone()
      if (!start) setF({ ...f, name: '', value: '', invested: '', income: '' })
    } catch (x) { setErr((x as ApiError).message) }
  }
  const inp = (k: keyof typeof f, label: string, money = true) => (
    <label className="field cv-field">
      <span>{label}</span>
      <span className="cv-input">{money && <i>$</i>}<input inputMode={money ? 'decimal' : undefined} value={f[k]} onChange={(e) => setF({ ...f, [k]: e.target.value })} /></span>
    </label>
  )
  return (
    <form className="cv-asset-form" onSubmit={save}>
      {inp('name', 'Name', false)}
      <label className="field cv-field">
        <span>Kind</span>
        <select className="cv-select" value={f.kind} onChange={(e) => setF({ ...f, kind: e.target.value })}>
          {['Real estate', 'Deposit', 'Bond', 'Private stake', 'Retirement', 'Other'].map((k) => <option key={k}>{k}</option>)}
        </select>
      </label>
      {inp('value', 'Worth now')}
      {inp('invested', 'Put in')}
      {inp('income', 'Income a year')}
      <div className="cv-form-actions">
        <button className="btn btn-small" disabled={!f.name.trim()}>{start ? 'Save' : 'Add asset'}</button>
        {onCancel && <button type="button" className="btn btn-small" onClick={onCancel}>Cancel</button>}
        {err && <span className="error small" role="alert">{err}</span>}
      </div>
    </form>
  )
}

/** The free keys for news: Finnhub (last year and daily) and Massive (older history). */
function NewsKeys() {
  const { data, error, reload } = useLoad(() => cv.newsSettings(), [])
  const [f, setF] = useState<{ finnhub_key?: string; massive_key?: string; cap_usd?: number }>({})
  const [msg, setMsg] = useState('')
  if (error) return <Failed error={error} retry={reload} />
  if (!data) return <Loading rows={2} />
  const field = (k: 'finnhub_key' | 'massive_key', label: string, where: string) => (
    <label className="field cv-field">
      <span>{label}</span>
      <input className="cv-select" value={f[k] ?? data[k]} onFocus={() => f[k] === undefined && setF({ ...f, [k]: '' })}
        onChange={(e) => setF({ ...f, [k]: e.target.value })} placeholder="Paste the key" autoComplete="off" spellCheck={false} />
      <small>{where}</small>
    </label>
  )
  return (
    <Panel title="News sources">
      <form className="cv-form" onSubmit={async (e) => {
        e.preventDefault()
        try { await cv.saveNewsSettings(f); setF({}); reload(); setMsg('Saved. News collection starts in the background.') } catch (x) { setMsg((x as ApiError).message) }
      }}>
        <div className="cv-form-row">
          {field('finnhub_key', 'Finnhub key', 'Free at finnhub.io. Daily news and the last year.')}
          {field('massive_key', 'Massive key', 'Free at massive.com. Older news, back about 3 years.')}
        </div>
        <label className="field cv-field">
          <span>Spending limit for labeling</span>
          <span className="cv-input"><i>$</i><input inputMode="decimal" value={f.cap_usd ?? data.cap_usd} onChange={(e) => setF({ ...f, cap_usd: parseFloat(e.target.value) || 0 })} /></span>
          <small>Labeling pauses when the total reaches this. ${data.spent_usd.toFixed(2)} spent so far.</small>
        </label>
        <div className="cv-form-actions">
          <button className="btn btn-small" disabled={!Object.values(f).some((v) => v !== undefined && v !== '')}>Save</button>
          {msg && <span className="small" role="status">{msg}</span>}
        </div>
      </form>
      <p className="muted small">SEC filings need no key. Labeling uses Claude: Haiku first, then Buffet’s Sonnet for anything important. <Link to="/conviction/news">Open News</Link></p>
    </Panel>
  )
}

export default function CvSettingsPage() {
  const { status, refresh } = useCv()
  const assets = useLoad(() => cv.assets(), [])
  const [tax, setTax] = useState(String(status.settings.tax_pct))
  const [taxMsg, setTaxMsg] = useState('')
  const [removing, setRemoving] = useState('')
  const [editing, setEditing] = useState<number | null>(null)
  const [deleting, setDeleting] = useState<number | null>(null)
  const afterAssets = () => { assets.reload(); refresh(); setEditing(null) }

  return (
    <div className="cv-page">
      <Head title="Settings" />

      <Panel title="Connected accounts" action={status.plaid_keys ? <ConnectButton label="Connect an account" /> : undefined}>
        {!status.plaid_keys && (
          <p className="cv-note">Conviction uses the Plaid keys from Savannah’s Books. Add them in <Link to="/settings">Savannah Settings</Link>, then come back.</p>
        )}
        {status.links.length === 0 ? (status.plaid_keys && (
          <p className="cv-state muted">Nothing connected yet. Use the button for Schwab, then again for Coinbase.</p>
        )) : (
          <ul className="cv-links">
            {status.links.map((l) => (
              <li key={l.item_id}>
                <div className="cv-link-head">
                  <b>{l.institution}</b>
                  <span className="muted small">{l.last_sync_at ? `Last synced ${new Date(l.last_sync_at).toLocaleString(undefined, { month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' })}` : 'Waiting for the first sync'}</span>
                  <span className="cv-row-actions">
                    {l.error && <ConnectButton itemId={l.item_id} label="Reconnect" />}
                    {removing === l.item_id ? (
                      <>
                        <span className="small">Remove {l.institution} and its history from Conviction?</span>
                        <button className="btn btn-small cv-btn-danger" onClick={() => cv.removeLink(l.item_id).then(() => { setRemoving(''); refresh() })}>Remove</button>
                        <button className="btn btn-small" onClick={() => setRemoving('')}>Keep</button>
                      </>
                    ) : <button className="btn btn-small" onClick={() => setRemoving(l.item_id)}>Remove</button>}
                  </span>
                </div>
                {l.error && <p className="error small" role="alert">{l.error}</p>}
                <ul className="cv-accts">
                  {status.accounts.filter((a) => a.item_id === l.item_id).map((a) => (
                    <li key={a.id}>
                      <label className="cv-check">
                        <input type="checkbox" checked={!a.hidden} onChange={(e) => cv.hideAccount(a.id, !e.target.checked).then(refresh)} />
                        {a.name}{a.mask ? ` (${a.mask})` : ''} <span className="muted small">{a.subtype}</span>
                      </label>
                      <span className="cv-num">{a.balance_cents !== null ? usd(a.balance_cents) : ''}</span>
                    </li>
                  ))}
                </ul>
              </li>
            ))}
          </ul>
        )}
        {status.plaid_keys && <p className="muted small">Plaid connections used: {status.plaid_item_limit ? `${status.plaid_items_used} of ${status.plaid_item_limit}` : status.plaid_items_used}, shared with Savannah’s Books. Unticked accounts stay out of every number.</p>}
      </Panel>

      {status.accounts.some((a) => a.item_id === 'snowball') && (
        <Panel title="History from Snowball Analytics">
          <ul className="cv-accts">
            {status.accounts.filter((a) => a.item_id === 'snowball').map((a) => (
              <li key={a.id}>
                <label className="cv-check">
                  <input type="checkbox" checked={!a.hidden} onChange={(e) => cv.hideAccount(a.id, !e.target.checked).then(refresh)} />
                  {a.name} <span className="muted small">{a.subtype}</span>
                </label>
                <span className="cv-num">{a.balance_cents ? usd(a.balance_cents) : ''}</span>
              </li>
            ))}
          </ul>
          <p className="muted small">Imported once from Snowball’s exports, with nothing Plaid already has counted twice. The Merrill Edge → Schwab move is a transfer, not a sale: cost basis and holding periods carry over. Coin prices come from Coinbase’s public price feed at each sync; once Coinbase is connected through Plaid, the imported Coinbase account steps aside.</p>
        </Panel>
      )}

      <NewsKeys />

      <Panel title="Dividend tax">
        <form className="cv-inline-add" onSubmit={async (e) => {
          e.preventDefault()
          try { await cv.saveSettings({ tax_pct: parseFloat(tax) || 0 }); refresh(); setTaxMsg('Saved.') } catch (x) { setTaxMsg((x as ApiError).message) }
        }}>
          <span className="cv-input cv-input-pct"><input inputMode="decimal" value={tax} onChange={(e) => setTax(e.target.value)} aria-label="Dividend tax percent" /><i>%</i></span>
          <button className="btn btn-small">Save</button>
          {taxMsg && <span className="small" role="status">{taxMsg}</span>}
        </form>
        <p className="muted small">Income figures and the calendar show what’s left after this tax. Use 0 for accounts like an IRA.</p>
      </Panel>

      <Panel title="Your own assets">
        <p className="muted small">Things Plaid can’t see: a rental, a CD, a private stake. Update the value when it changes.</p>
        {assets.error ? <Failed error={assets.error} retry={assets.reload} /> : !assets.data ? <Loading rows={1} /> : (
          <>
            {assets.data.assets.length > 0 && (
              <ul className="cv-assets">
                {assets.data.assets.map((a) => (
                  <li key={a.id}>
                    {editing === a.id ? <AssetForm start={a} onDone={afterAssets} onCancel={() => setEditing(null)} /> : (
                      <div className="cv-asset-row">
                        <span><b>{a.name}</b> <span className="muted small">{a.kind}</span></span>
                        <span className="cv-num">{usd(a.value_cents)}<small className="muted">{a.annual_income_cents ? `${usd(a.annual_income_cents)} a year` : ''}</small></span>
                        <span className="cv-row-actions">
                          {deleting === a.id ? (
                            <>
                              <button className="btn btn-small cv-btn-danger" onClick={() => cv.deleteAsset(a.id).then(() => { setDeleting(null); afterAssets() })}>Delete</button>
                              <button className="btn btn-small" onClick={() => setDeleting(null)}>Keep</button>
                            </>
                          ) : (
                            <>
                              <button className="btn btn-small" onClick={() => setEditing(a.id)}>Edit</button>
                              <button className="btn btn-small" onClick={() => setDeleting(a.id)}>Delete</button>
                            </>
                          )}
                        </span>
                      </div>
                    )}
                  </li>
                ))}
              </ul>
            )}
            <AssetForm onDone={afterAssets} />
          </>
        )}
      </Panel>
    </div>
  )
}
