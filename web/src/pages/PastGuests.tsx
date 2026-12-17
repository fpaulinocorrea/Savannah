import { useEffect, useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import { Search } from 'lucide-react'
import { api, ApiError, channelOf, platformName, timeAgo, type PastGuestList } from '../api'
import { fullName } from './GuestBook'

// Past guests: everyone who has stayed, when, and how many times. Its own item in the left menu.

type Sort = 'recent' | 'times' | 'name'
const SORTS: [Sort, string][] = [['recent', 'Most recent'], ['times', 'Most stays'], ['name', 'Name']]

function range(a: string, d: string) {
  const A = new Date(a + 'T12:00:00'), D = new Date(d + 'T12:00:00')
  const md = (x: Date) => x.toLocaleDateString(undefined, { month: 'short', day: 'numeric' })
  if (!d) return `${md(A)}, ${A.getFullYear()}`
  if (A.getFullYear() !== D.getFullYear()) return `${md(A)}, ${A.getFullYear()} – ${md(D)}, ${D.getFullYear()}`
  return `${md(A)} – ${md(D)}, ${A.getFullYear()}`
}

function shortHome(name: string) {
  const n = name.toLowerCase()
  if (n.includes('cottage')) return 'Cottage'
  if (n.includes('craftsman')) return 'Craftsman'
  return name || 'A home'
}

export default function PastGuests() {
  const [data, setData] = useState<PastGuestList | null>(null)
  const [error, setError] = useState('')
  const [q, setQ] = useState('')
  const [sort, setSort] = useState<Sort>('recent')

  useEffect(() => {
    api.pastGuests().then(setData).catch((e: ApiError) => setError(e.message))
  }, [])

  const shown = useMemo(() => {
    const words = q.trim().toLowerCase().split(/\s+/).filter(Boolean)
    const rows = (data?.guests ?? []).filter((g) => {
      const hay = `${fullName(g)} ${g.location} ${g.visits.map((v) => v.property_name).join(' ')}`.toLowerCase()
      return words.every((w) => hay.includes(w))
    })
    if (sort === 'times') return [...rows].sort((a, b) => b.times - a.times || b.visits[0].arrival.localeCompare(a.visits[0].arrival))
    if (sort === 'name') return [...rows].sort((a, b) => fullName(a).localeCompare(fullName(b)))
    return rows
  }, [data, q, sort])

  const all = data?.guests ?? []
  const repeat = all.filter((g) => g.times > 1).length
  const stays = all.reduce((n, g) => n + g.times, 0)

  return (
    <section className="pg" aria-labelledby="pg-title">
      <h1 id="pg-title" className="display">Past guests</h1>
      <div className="ibx-row pg-tools">
        <label className="search">
          <Search size={16} aria-hidden="true" />
          <input type="search" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Name, city or home" aria-label="Search past guests" />
        </label>
        <div className="ibx-seg" role="group" aria-label="Sort by">
          {SORTS.map(([k, label]) => (
            <button key={k} type="button" aria-pressed={sort === k} onClick={() => setSort(k)}>{label}</button>
          ))}
        </div>
      </div>
      {data && (
        <p className="gb-sum">
          <strong>{all.length}</strong> guests have stayed · {stays} stays · {repeat} came back · updated {timeAgo(data.last_at)}
        </p>
      )}
      {(error || data?.error) && <p className="error" role="alert">{error || data?.error}</p>}
      {!data && !error && (
        <div className="ibx-items ibx-skeleton" aria-busy="true" aria-label="Loading past guests">
          {[0, 1, 2, 3].map((i) => <span key={i} className="ibx-skel-row" />)}
        </div>
      )}
      {data && shown.length === 0 && (
        <p className="muted ibx-empty">{all.length ? 'No guests match.' : data.running ? 'Bringing in your past guests from Hospitable…' : 'No past guests yet.'}</p>
      )}
      {shown.length > 0 && (
        <table className="pg-table">
          <thead>
            <tr>
              <th scope="col">Guest</th>
              <th scope="col" className="pg-num">Times stayed</th>
              <th scope="col">When they stayed</th>
            </tr>
          </thead>
          <tbody>
            {shown.map((g) => (
              <tr key={g.id}>
                <th scope="row">
                  <Link to={`/guests?view=list&g=${g.id}`}>{fullName(g)}</Link>
                  {g.location && <span className="ibx-sub">{g.location}</span>}
                </th>
                <td className="pg-num">
                  <span className={`pg-times ${g.times > 1 ? 'is-repeat' : ''}`}>{g.times}</span>
                  <span className="pg-times-label">{g.times === 1 ? 'stay' : 'stays'}, {g.past_nights} nights</span>
                  {g.upcoming > 0 && <span className="gb-ok pg-next">+{g.upcoming} upcoming</span>}
                </td>
                <td>
                  <ul className="pg-visits">
                    {g.visits.map((v) => (
                      <li key={v.reservation_id}>
                        <span className="pg-dates">{range(v.arrival, v.departure)}</span>
                        <span className="pg-where">{shortHome(v.property_name)}</span>
                        <span className={`ch-tag ch-${channelOf(v.platform)}`}>{platformName(v.platform)}</span>
                      </li>
                    ))}
                  </ul>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </section>
  )
}
