import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { House, RefreshCw } from 'lucide-react'
import { api, ApiError, type Property } from '../api'

/** Settings → Properties: one card per home, from Hospitable. */
export default function Properties() {
  const [homes, setHomes] = useState<Property[] | null>(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  const load = (refresh = false) => {
    setBusy(true)
    api.properties(refresh)
      .then((x) => { setHomes(x.properties); setError(x.error) })
      .catch((e: ApiError) => setError(e.message))
      .finally(() => setBusy(false))
  }
  useEffect(() => { load() }, [])

  if (!homes) return <p className={error ? 'error' : 'muted'}>{error || 'Loading your homes…'}</p>

  return (
    <div className="set-props">
      <div className="btn-row">
        <p className="muted small">Your homes from Hospitable. Open one to set up its automatic messages.</p>
        <button className="btn btn-small set-refresh" onClick={() => load(true)} disabled={busy}>
          <RefreshCw size={16} aria-hidden="true" /> {busy ? 'Checking…' : 'Check Hospitable'}
        </button>
      </div>
      {error && <p className="error" role="alert">{error}</p>}
      {homes.length === 0 && <p className="muted">No homes yet. Check that Hospitable is connected.</p>}
      <div className="set-homes">
        {homes.map((h) => (
          <Link key={h.id} className="set-home" to={`/settings/properties/${encodeURIComponent(h.id)}`}>
            {h.picture
              ? <img className="set-photo" src={h.picture} alt="" loading="lazy" />
              : <div className="set-photo set-photo-empty"><House size={28} aria-hidden="true" /></div>}
            <div className="set-home-body">
              <h2>{h.short_name}</h2>
              <p className="muted small">
                {[h.bedrooms ? `${h.bedrooms} ${h.bedrooms === 1 ? 'bedroom' : 'bedrooms'}` : '', [h.city, h.state].filter(Boolean).join(', ')].filter(Boolean).join(', ')}
              </p>
              <div className="msg-pills">
                <span className="msg-pill msg-auto">{h.messages_on} on</span>
                <span className="msg-pill msg-kind">{h.messages_off} off</span>
                {h.to_switch > 0 && <span className="msg-pill msg-warn">{h.to_switch} to switch from Hospitable</span>}
              </div>
            </div>
          </Link>
        ))}
      </div>
    </div>
  )
}
