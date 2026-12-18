import { useEffect, useState, type FormEvent } from 'react'
import { NavLink, Route, Routes } from 'react-router-dom'
import QRCode from 'qrcode'
import { Check, Copy, FolderOpen, Globe, KeyRound, LogOut, Smartphone, Users, Zap } from 'lucide-react'
import { api, ApiError, timeAgo, type HooksInfo, type SiteInfo, type SystemInfo } from '../api'
import Connections from '../components/Connections'
import Properties from './Properties'
import PropertyHome from './PropertyHome'
import MessageEditor from './MessageEditor'

export default function Settings({ onSignOut }: { onSignOut: () => void }) {
  const [info, setInfo] = useState<SystemInfo | null>(null)
  const [qr, setQr] = useState('')
  const [loadError, setLoadError] = useState('')

  useEffect(() => {
    api
      .system()
      .then(async (s) => {
        setInfo(s)
        if (s.phone_urls[0]) {
          // Always dark-on-white so every phone camera can read it.
          setQr(await QRCode.toDataURL(s.phone_urls[0], { margin: 2, width: 360, color: { dark: '#1F2B25', light: '#FFFFFF' } }))
        }
      })
      .catch((e: ApiError) => setLoadError(e.message))
  }, [])

  async function signOut() {
    await api.logout().catch(() => {})
    onSignOut()
  }

  const general = (
    <>
      {loadError && <p className="error" role="alert">{loadError}</p>}
      <section className="panel panel-phone">
        <h2><Smartphone size={20} aria-hidden="true" /> Open on your phone</h2>
        {info && info.phone_urls.length > 0 ? (
          <div className="phone">
            {qr && <img src={qr} alt={`QR code for ${info.phone_urls[0]}`} width={180} height={180} />}
            <div>
              <p>Point your phone’s camera at the code, or type:</p>
              <p className="url">{info.phone_urls[0]}</p>
              <p className="muted small">Your phone must be on the same Wi-Fi as this computer.</p>
            </div>
          </div>
        ) : (
          info && <p className="muted">This computer isn't on a network right now. Connect it to Wi-Fi to use Savannah on your phone.</p>
        )}
      </section>

      <section className="panel">
        <h2><FolderOpen size={20} aria-hidden="true" /> Your data</h2>
        <p>Everything Savannah knows is in one folder. Back it up and you have it all.</p>
        {info && <code className="path">{info.data_folder}</code>}
      </section>

      <ChangePassword />

      <section className="panel">
        <button className="btn" onClick={signOut}>
          <LogOut size={18} aria-hidden="true" /> Sign out of this device
        </button>
        {info && <p className="muted small">Savannah version {info.version}</p>}
      </section>
    </>
  )

  return (
    <Routes>
      <Route path="properties/:homeId" element={<PropertyHome />} />
      <Route path="properties/:homeId/messages/:ruleId" element={<MessageEditor />} />
      <Route path="*" element={
        <div className="settings">
          <div className="set-head">
            <h1 className="display">Settings</h1>
            <nav className="tabs set-tabs" aria-label="Settings sections">
              <NavLink to="/settings" end className={({ isActive }) => (isActive ? 'is-on' : '')}>General</NavLink>
              <NavLink to="/settings/connections" className={({ isActive }) => (isActive ? 'is-on' : '')}>Connections</NavLink>
              <NavLink to="/settings/properties" className={({ isActive }) => (isActive ? 'is-on' : '')}>Properties</NavLink>
            </nav>
          </div>
          <Routes>
            <Route index element={general} />
            <Route path="connections" element={<><Connections /><InstantAlerts /><WebsiteSettings /><GuestSignIn /></>} />
            <Route path="properties" element={<Properties />} />
          </Routes>
        </div>
      } />
    </Routes>
  )
}

function ChangePassword() {
  const [current, setCurrent] = useState('')
  const [next, setNext] = useState('')
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null)
  const [busy, setBusy] = useState(false)

  async function submit(e: FormEvent) {
    e.preventDefault()
    if (!current) return setMsg({ ok: false, text: 'Enter your current password.' })
    if (next.length < 8) return setMsg({ ok: false, text: 'Use at least 8 characters for your new password.' })
    setBusy(true)
    try {
      await api.changePassword(current, next)
      setMsg({ ok: true, text: 'Password changed.' })
      setCurrent('')
      setNext('')
    } catch (err) {
      setMsg({ ok: false, text: (err as ApiError).message })
    }
    setBusy(false)
  }

  return (
    <section className="panel">
      <h2><KeyRound size={20} aria-hidden="true" /> Change password</h2>
      <form className="inline-form" onSubmit={submit} noValidate>
        <label className="field">
          <span>Current password</span>
          <input type="password" value={current} onChange={(e) => { setCurrent(e.target.value); setMsg(null) }} autoComplete="current-password" />
        </label>
        <label className="field">
          <span>New password</span>
          <input type="password" value={next} onChange={(e) => { setNext(e.target.value); setMsg(null) }} autoComplete="new-password" />
        </label>
        {msg && <p className={msg.ok ? 'success' : 'error'} role="status">{msg.text}</p>}
        <button className="btn" disabled={busy}>{busy ? 'Changing…' : 'Change password'}</button>
      </form>
    </section>
  )
}

/** Hospitable pings Savannah through the Cloudflare tunnel the moment a guest writes. */
function InstantAlerts() {
  const [info, setInfo] = useState<HooksInfo | null>(null)
  const [host, setHost] = useState('')
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null)
  const [busy, setBusy] = useState(false)
  const [copied, setCopied] = useState(false)

  useEffect(() => {
    const load = () => api.hooks().then((x) => { setInfo(x); setHost((h) => h || x.host || 'hooks.sproutly-app.com') }).catch(() => {})
    load()
    const t = setInterval(load, 15000)
    return () => clearInterval(t)
  }, [])

  async function save(e: FormEvent) {
    e.preventDefault()
    setBusy(true); setMsg(null)
    try {
      const x = await api.setHookHost(host)
      setInfo(x)
      const t = await api.testHooks()
      setMsg({ ok: t.ok, text: t.message })
      setInfo(await api.hooks())
    } catch (err) {
      setMsg({ ok: false, text: (err as ApiError).message })
    }
    setBusy(false)
  }

  function copy() {
    if (!info?.link) return
    navigator.clipboard?.writeText(info.link).then(() => { setCopied(true); setTimeout(() => setCopied(false), 2000) }).catch(() => {})
  }

  const realAlert = info?.last_at && info.last_action !== 'savannah.test'
  return (
    <section className="panel">
      <h2><Zap size={20} aria-hidden="true" /> Instant alerts</h2>
      <p>Hospitable tells Savannah the moment a guest writes, instead of waiting up to 3 minutes.</p>
      <ol className="hook-steps">
        <li className={info?.host ? 'is-done' : ''}>
          <span className="hook-num">1</span>
          <form className="inline-form" onSubmit={save} noValidate>
            <label className="field">
              <span>Your tunnel address</span>
              <input value={host} onChange={(e) => { setHost(e.target.value); setMsg(null) }} placeholder="hooks.sproutly-app.com" />
            </label>
            <button className="btn" disabled={busy}>{busy ? 'Testing…' : 'Save and test'}</button>
          </form>
        </li>
        {msg && <p className={msg.ok ? 'success' : 'error'} role="status">{msg.ok ? <Check size={16} aria-hidden="true" /> : null}{msg.text}</p>}
        {info?.link && (
          <li>
            <span className="hook-num">2</span>
            <div className="hook-link">
              <span className="muted small">Paste this link in Hospitable → Apps → Webhooks. Tick message and reservation events. Keep it private.</span>
              <div className="hook-copy">
                <code className="path">{info.link}</code>
                <button className="btn btn-small" onClick={copy}>{copied ? <Check size={16} aria-hidden="true" /> : <Copy size={16} aria-hidden="true" />} {copied ? 'Copied' : 'Copy'}</button>
              </div>
            </div>
          </li>
        )}
        {info?.link && (
          <li className={realAlert ? 'is-done' : ''}>
            <span className="hook-num">3</span>
            <span className={`chip ${realAlert ? 'chip-good' : ''}`}>
              {realAlert ? <><span className="dot" /> Last alert from Hospitable {timeAgo(info.last_at!)}</> : 'Waiting for the first alert from Hospitable'}
            </span>
          </li>
        )}
      </ol>
    </section>
  )
}

const dollars = (c: number) => (c / 100).toFixed(2).replace(/\.00$/, '')

/** Guest accounts on the website: Google sign-in keys, what invoices say about you, and who has an account. */
function GuestSignIn() {
  const [info, setInfo] = useState<SiteInfo | null>(null)
  const [clientId, setClientId] = useState('')
  const [secret, setSecret] = useState('')
  const [business, setBusiness] = useState('')
  const [address, setAddress] = useState('')
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null)
  const [busy, setBusy] = useState(false)
  const fill = (x: SiteInfo) => { setInfo(x); setClientId(x.google_client_id); setBusiness(x.invoice.business); setAddress(x.invoice.address) }
  useEffect(() => { api.site().then(fill).catch(() => {}) }, [])

  async function save(e: FormEvent) {
    e.preventDefault()
    setBusy(true); setMsg(null)
    try {
      const body: Parameters<typeof api.saveSite>[0] = { google_client_id: clientId.trim(), invoice_business: business, invoice_address: address }
      if (secret.trim()) body.google_client_secret = secret.trim()
      fill(await api.saveSite(body))
      setSecret('')
      setMsg({ ok: true, text: 'Saved.' })
    } catch (err) {
      setMsg({ ok: false, text: (err as ApiError).message })
    }
    setBusy(false)
  }

  async function removeGoogle() {
    setBusy(true)
    try { fill(await api.saveSite({ google_client_id: '', google_client_secret: '' })) } catch { /* the panel shows the real state */ }
    setBusy(false)
  }

  if (!info) return null
  const redirect = `https://${info.host || 'your-site'}/auth/google/callback`
  return (
    <section className="panel">
      <h2><Users size={20} aria-hidden="true" /> Guest accounts</h2>
      <p>Guests sign in on the website to see their stays, change or cancel them, and get receipts and invoices. Email and password always work; Google shows up once its keys are saved here.</p>
      <form className="site-form" onSubmit={save} noValidate>
        <label className="field">
          <span>Google Client ID {info.google && <span className="chip chip-good">Saved</span>}</span>
          <input value={clientId} onChange={(e) => setClientId(e.target.value)} placeholder="123456789-abc.apps.googleusercontent.com" autoComplete="off" />
        </label>
        <label className="field">
          <span>Google client secret</span>
          <input type="password" autoComplete="off" value={secret} onChange={(e) => setSecret(e.target.value)} placeholder={info.google ? 'Saved. Paste a new one to replace it.' : 'GOCSPX-...'} />
          <span className="muted small">From Google Cloud, project South Pearl, Clients. The redirect address there must be {redirect}</span>
        </label>
        <label className="field">
          <span>Business name on invoices <span className="muted small">(optional)</span></span>
          <input value={business} onChange={(e) => setBusiness(e.target.value)} placeholder={info.brand} />
        </label>
        <label className="field">
          <span>Mailing address on invoices <span className="muted small">(optional)</span></span>
          <input value={address} onChange={(e) => setAddress(e.target.value)} placeholder="Englewood, Colorado" />
          <span className="muted small">Without one, invoices say Englewood, Colorado. Guests see it, so leave the street number out unless you want it there.</span>
        </label>
        {msg && <p className={msg.ok ? 'success' : 'error'} role="status">{msg.text}</p>}
        <div className="row-actions">
          <button className="btn" disabled={busy}>{busy ? 'Saving…' : 'Save'}</button>
          {info.google && <button type="button" className="btn" disabled={busy} onClick={removeGoogle}>Turn off Google sign-in</button>}
        </div>
      </form>
      <p className="small"><strong>{info.accounts.total}</strong> guest account{info.accounts.total === 1 ? '' : 's'}</p>
      {info.accounts.recent.length > 0 && (
        <ul className="site-recent">
          {info.accounts.recent.map((a) => (
            <li key={a.email}>
              <strong>{a.name || a.email}</strong>{' '}
              <span className="muted small">{a.email}{a.verified ? '' : ', email not confirmed yet'}, {a.ways.join(' and ') || 'no sign-in'}, {a.stays} stay{a.stays === 1 ? '' : 's'}</span>
            </li>
          ))}
        </ul>
      )}
    </section>
  )
}

/** The guest website: its address, Stripe, fees and tax. Questions and bookings land in Guests. */
function WebsiteSettings() {
  const [info, setInfo] = useState<SiteInfo | null>(null)
  const [host, setHost] = useState('')
  const [brand, setBrand] = useState('')
  const [tax, setTax] = useState('')
  const [fees, setFees] = useState<Record<string, string>>({})
  const [stripeKey, setStripeKey] = useState('')
  const [resendKey, setResendKey] = useState('')
  const [mailFrom, setMailFrom] = useState('')
  const [testTo, setTestTo] = useState('')
  const [vrbo, setVrbo] = useState<Record<string, { rating: string; count: string }>>({})
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null)
  const [busy, setBusy] = useState(false)

  const fill = (x: SiteInfo) => {
    setInfo(x); setHost(x.host); setBrand(x.brand); setTax(String(x.tax_percent)); setMailFrom(x.mail_from)
    setFees(Object.fromEntries(Object.entries(x.cleaning_cents).map(([k, v]) => [k, dollars(v)])))
    setVrbo(Object.fromEntries(Object.entries(x.vrbo).map(([k, v]) => [k, { rating: String(v.rating), count: String(v.count) }])))
  }
  useEffect(() => { api.site().then(fill).catch(() => {}) }, [])

  async function save(e: FormEvent) {
    e.preventDefault()
    setBusy(true); setMsg(null)
    try {
      const body: Parameters<typeof api.saveSite>[0] = {
        host, brand, tax_percent: Number(tax), mail_from: mailFrom,
        cleaning_cents: Object.fromEntries(Object.entries(fees).map(([k, v]) => [k, Math.round(Number(v) * 100)])),
        vrbo: Object.fromEntries(Object.entries(vrbo).map(([k, v]) => [k, { rating: Number(v.rating), count: Number(v.count) }])),
      }
      if (stripeKey.trim()) body.stripe_key = stripeKey.trim()
      if (resendKey.trim()) body.resend_key = resendKey.trim()
      fill(await api.saveSite(body))
      setStripeKey(''); setResendKey('')
      setMsg({ ok: true, text: 'Saved.' })
    } catch (err) {
      setMsg({ ok: false, text: (err as ApiError).message })
    }
    setBusy(false)
  }

  async function removeStripe() {
    setBusy(true)
    try { fill(await api.saveSite({ stripe_key: '' })) } catch { /* the panel shows the real state */ }
    setBusy(false)
  }

  async function testEmail() {
    setBusy(true); setMsg(null)
    try {
      await api.testSiteEmail(testTo.trim())
      setMsg({ ok: true, text: `Test sent to ${testTo.trim()}. Check that it arrived, and not in spam.` })
    } catch (err) {
      setMsg({ ok: false, text: (err as ApiError).message })
    }
    setBusy(false)
  }

  if (!info) return null
  const local = `${location.protocol}//${location.host}/site/`
  return (
    <section className="panel">
      <h2><Globe size={20} aria-hidden="true" /> Website</h2>
      <p>Your booking site. Questions and bookings from it arrive in Guests, marked Website. Your replies show on the guest's private page, and the guest gets an email with your reply and the link a minute later. Text opens a text to their phone.</p>
      <p className="small"><a href={local} target="_blank" rel="noreferrer">Open the website</a>{info.host && <>, live at <a href={`https://${info.host}/`} target="_blank" rel="noreferrer">{info.host}</a></>}</p>
      <form className="site-form" onSubmit={save} noValidate>
        <label className="field">
          <span>Public address</span>
          <input value={host} onChange={(e) => setHost(e.target.value)} placeholder="stay.yourdomain.com" />
          <span className="muted small">Add it to your Cloudflare tunnel pointing at localhost:8800, with no path. On that address only the website can be reached.</span>
        </label>
        <label className="field">
          <span>Name on the site</span>
          <input value={brand} onChange={(e) => setBrand(e.target.value)} />
        </label>
        {Object.entries(info.homes).map(([k, name]) => (
          <label className="field" key={k}>
            <span>Cleaning fee, {name} ($)</span>
            <input inputMode="decimal" value={fees[k] ?? ''} onChange={(e) => setFees({ ...fees, [k]: e.target.value })} />
          </label>
        ))}
        {Object.entries(info.homes).map(([k, name]) => (
          <div className="field" key={`vrbo-${k}`}>
            <span>Vrbo rating, {name}</span>
            <div className="site-vrbo">
              <input aria-label={`Vrbo rating out of 10, ${name}`} inputMode="decimal" value={vrbo[k]?.rating ?? ''} onChange={(e) => setVrbo({ ...vrbo, [k]: { ...vrbo[k], rating: e.target.value } })} />
              <span className="muted small">out of 10, from</span>
              <input aria-label={`Vrbo review count, ${name}`} inputMode="numeric" value={vrbo[k]?.count ?? ''} onChange={(e) => setVrbo({ ...vrbo, [k]: { ...vrbo[k], count: e.target.value } })} />
              <span className="muted small">reviews</span>
            </div>
          </div>
        ))}
        <p className="muted small">Shown at the top of the site with a link to each Vrbo listing. Vrbo doesn't share ratings, so update these when they change. Airbnb ratings update by themselves from Hospitable.</p>
        <label className="field">
          <span>Lodging and sales tax (%)</span>
          <input inputMode="decimal" value={tax} onChange={(e) => setTax(e.target.value)} />
          {!info.tax_confirmed && <span className="muted small">Starts at what Airbnb collected on your recent stays. Check it with your accountant, then save.</span>}
        </label>
        <label className="field">
          <span>Stripe secret key {info.stripe && <span className="chip chip-good">{info.stripe_test ? 'Test key saved' : 'Live key saved'}</span>}</span>
          <input type="password" autoComplete="off" value={stripeKey} onChange={(e) => setStripeKey(e.target.value)} placeholder={info.stripe ? 'Saved. Paste a new one to replace it.' : 'sk_live_...'} />
          <span className="muted small">{info.stripe ? 'Guests pay by card when they book.' : 'Without it, guests send a booking request and nothing is charged.'}</span>
        </label>
        <label className="field">
          <span>Resend API key {info.email && <span className="chip chip-good">Saved</span>}</span>
          <input type="password" autoComplete="off" value={resendKey} onChange={(e) => setResendKey(e.target.value)} placeholder={info.email ? 'Saved. Paste a new one to replace it.' : 're_...'} />
          <span className="muted small">From resend.com, after you verify your domain there. {info.email ? 'Guests get an email when you reply.' : 'Without it, guests only see replies if they open their page.'}</span>
        </label>
        <label className="field">
          <span>Emails come from</span>
          <input value={mailFrom} onChange={(e) => setMailFrom(e.target.value)} placeholder={`Felipe <felipe@${info.host || 'yourdomain.com'}>`} />
        </label>
        {info.email && info.mail_from && (
          <div className="field">
            <span>Send a test email</span>
            <div className="site-vrbo">
              <input type="email" aria-label="Send the test to" value={testTo} onChange={(e) => setTestTo(e.target.value)} placeholder="you@example.com" />
              <button type="button" className="btn" disabled={busy || !testTo.trim()} onClick={testEmail}>Send test</button>
            </div>
          </div>
        )}
        {msg && <p className={msg.ok ? 'success' : 'error'} role="status">{msg.text}</p>}
        <div className="row-actions">
          <button className="btn" disabled={busy}>{busy ? 'Saving…' : 'Save'}</button>
          {info.stripe && <button type="button" className="btn" disabled={busy} onClick={removeStripe}>Remove Stripe key</button>}
        </div>
      </form>
      {info.recent.length > 0 && (
        <ul className="site-recent">
          {info.recent.map((r) => (
            <li key={r.id}>
              <strong>{r.name}</strong>{' '}
              <span className="muted small">
                {r.kind === 'booking' ? `${r.home}, ${r.arrival} to ${r.departure}, $${dollars(r.amount_cents)}, ${r.status}` : 'question'}
                {(r.status === 'paid' || r.status === 'confirmed') && (r.blocked === 'reserved' ? `. In Hospitable as ${r.hospitable_code || 'a manual reservation'}` : r.blocked === 'ok' ? '. Nights blocked in Hospitable, but no reservation (no door code)' : `. Not in Hospitable: ${r.blocked}`)}
              </span>
            </li>
          ))}
        </ul>
      )}
    </section>
  )
}
