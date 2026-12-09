import { useEffect, useState, type FormEvent } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { ExternalLink, Plus, X } from 'lucide-react'
import { ApiError } from '../api'
import { cv, type Importance, type NewsItem, type NewsList, type NewsStatus, type Sentiment } from './cvApi'
import { Failed, Head, Loading, Panel, Tabs } from './Parts'

export const IMPORTANCE_LABEL: Record<Importance, string> = {
  not_important: 'Not important', normal: 'Normal', important: 'Important', imminent_threat: 'Imminent threat',
}
const SENTIMENT_LABEL: Record<Sentiment, string> = { positive: 'Positive', neutral: 'Neutral', negative: 'Negative' }
const BY: Record<string, string> = { ai: 'Haiku', buffet: 'Buffet', you: 'You' }

function when(iso: string) {
  const d = new Date(iso)
  const days = (Date.now() - d.getTime()) / 864e5
  return d.toLocaleDateString(undefined, days < 300 ? { month: 'short', day: 'numeric' } : { month: 'short', day: 'numeric', year: 'numeric' })
}

/** One news item with its two labels, which you can change. */
export function NewsRow({ item, showTicker = true, onChange }: { item: NewsItem; showTicker?: boolean; onChange: (n: NewsItem) => void }) {
  const [err, setErr] = useState('')
  async function set(body: { sentiment?: Sentiment; importance?: Importance }) {
    setErr('')
    try { onChange(await cv.relabel(item.id, body)) } catch (e) { setErr((e as ApiError).message) }
  }
  const imp = item.importance || 'pending'
  return (
    <li className={`cv-news-item imp-${imp}`}>
      <div className="cv-news-meta">
        <span className="cv-dec-date">{when(item.published_at)}</span>
        {showTicker && <b>{item.ticker}</b>}
        <span className="muted small">{item.source}</span>
      </div>
      <a className="cv-news-head" href={item.url} target="_blank" rel="noreferrer noopener">{item.headline}<ExternalLink size={13} aria-hidden="true" /></a>
      {item.summary && <p className="cv-news-sum muted">{item.summary}</p>}
      <div className="cv-news-labels">
        {item.importance ? (
          <>
            <label className={`cv-label-pick imp-${item.importance}`}>
              <span className="sr-only">Importance</span>
              <select value={item.importance} onChange={(e) => set({ importance: e.target.value as Importance })}>
                {(Object.keys(IMPORTANCE_LABEL) as Importance[]).map((k) => <option key={k} value={k}>{IMPORTANCE_LABEL[k]}</option>)}
              </select>
            </label>
            <label className={`cv-label-pick sent-${item.sentiment}`}>
              <span className="sr-only">Sentiment</span>
              <select value={item.sentiment} onChange={(e) => set({ sentiment: e.target.value as Sentiment })}>
                {(Object.keys(SENTIMENT_LABEL) as Sentiment[]).map((k) => <option key={k} value={k}>{SENTIMENT_LABEL[k]}</option>)}
              </select>
            </label>
            <span className="cv-news-why muted small">
              {item.importance_by === 'you' && item.sentiment_by === 'you' ? 'Set by you' : <><b>{BY[item.importance_by] ?? 'AI'}:</b> {item.reason}</>}
            </span>
          </>
        ) : <span className="muted small">{item.labeling ? 'Being labeled…' : 'Waiting to be labeled'}</span>}
        {err && <span className="error small" role="alert">{err}</span>}
      </div>
    </li>
  )
}

function Watchlist({ status, onStatus }: { status: NewsStatus; onStatus: (s: NewsStatus) => void }) {
  const [t, setT] = useState('')
  const [err, setErr] = useState('')
  async function add(e: FormEvent) {
    e.preventDefault()
    setErr('')
    try { onStatus(await cv.watch(t)); setT('') } catch (x) { setErr((x as ApiError).message) }
  }
  const watchOnly = status.tickers.filter((x) => !x.held)
  return (
    <div className="cv-watch">
      <p className="muted small">
        News is collected for everything you hold ({status.tickers.filter((x) => x.held).length} tickers) and for the watchlist.
        Adding a ticker starts its history.
      </p>
      <ul className="cv-watch-list">
        {watchOnly.map((x) => (
          <li key={x.ticker}>
            <b>{x.ticker}</b>{x.watch_source === 'buffet' && <span className="muted small"> via Buffet</span>}
            <button className="cv-icon-btn" aria-label={`Stop watching ${x.ticker}`} onClick={() => cv.unwatch(x.ticker).then(onStatus).catch(() => {})}><X size={14} aria-hidden="true" /></button>
          </li>
        ))}
      </ul>
      <form className="cv-inline-add" onSubmit={add}>
        <input value={t} onChange={(e) => setT(e.target.value.toUpperCase())} placeholder="Ticker, like KO" aria-label="Ticker to watch" />
        <button className="btn btn-small" disabled={!t.trim()}><Plus size={16} aria-hidden="true" /> Watch</button>
        {err && <span className="error small" role="alert">{err}</span>}
      </form>
      {status.sold.length > 0 && (
        <p className="muted small">
          Sold, no longer followed: {status.sold.map((s, i) => (
            <span key={s}>{i > 0 && ', '}<button className="cv-row-btn" onClick={() => cv.watch(s).then(onStatus).catch(() => {})}>{s}</button></span>
          ))}. Click one to keep watching it.
        </p>
      )}
    </div>
  )
}

function StatusLine({ s }: { s: NewsStatus }) {
  if (!s.finnhub && !s.massive) return <p className="cv-note">Add your free Finnhub and Massive keys in <Link to="/conviction/settings">Settings</Link> to start collecting news.</p>
  if (!s.claude) return <p className="cv-banner">News is being collected, but labeling needs Claude. Connect it in <Link to="/settings">Savannah Settings</Link>.</p>
  return (
    <p className="muted small cv-news-status" role="status">
      {s.running ? (s.step || 'Working…') : s.backfilling ? 'Filling in older news a few minutes at a time.' : 'History complete.'}
      {s.unlabeled > 0 && ` ${s.unlabeled.toLocaleString()} items waiting to be labeled.`}
      {` Labeling has cost $${s.spent_usd.toFixed(2)} of your $${s.cap_usd.toFixed(0)} limit.`}
      {s.last_error && <span className="error"> {s.last_error}</span>}
    </p>
  )
}

type Imp = 'important_up' | 'normal' | 'not_important' | ''

export default function News() {
  const [params, setParams] = useSearchParams()
  const ticker = params.get('ticker') || ''
  const [imp, setImp] = useState<Imp>('important_up')
  const [sent, setSent] = useState('')
  const [q, setQ] = useState('')
  const [data, setData] = useState<NewsList | null>(null)
  const [error, setError] = useState('')
  const [more, setMore] = useState(false)
  const [n, setN] = useState(0)

  useEffect(() => {
    let live = true
    setError('')
    const t = setTimeout(() => cv.news({ ticker, importance: imp, sentiment: sent, q }).then((d) => live && setData(d)).catch((e: ApiError) => live && setError(e.message)), q ? 250 : 0)
    return () => { live = false; clearTimeout(t) }
  }, [ticker, imp, sent, q, n])

  // While the news run works, look again every 20 seconds.
  useEffect(() => {
    if (!data?.status.running) return
    const t = setTimeout(() => setN((x) => x + 1), 20000)
    return () => clearTimeout(t)
  }, [data])

  if (error) return <Failed error={error} retry={() => setN((x) => x + 1)} />
  if (!data) return <Loading rows={6} />
  const s = data.status
  const loadMore = async () => {
    setMore(true)
    const last = data.items[data.items.length - 1]
    try {
      const d = await cv.news({ ticker, importance: imp, sentiment: sent, q, before: last.published_at })
      setData({ ...d, items: [...data.items, ...d.items] })
    } catch (e) { setError((e as ApiError).message) }
    setMore(false)
  }
  const update = (item: NewsItem) => setData({ ...data, items: data.items.map((i) => (i.id === item.id ? item : i)) })
  const c = data.counts

  return (
    <div className="cv-page">
      <Head title="News">
        <button className="btn btn-small" disabled={s.running} onClick={() => cv.runNews().then(() => setN((x) => x + 1)).catch(() => {})}>{s.running ? 'Working…' : 'Check now'}</button>
      </Head>
      <StatusLine s={s} />
      <div className="cv-news-layout">
        <Panel>
          <div className="cv-news-filters">
            <select className="cv-select" aria-label="Ticker" value={ticker} onChange={(e) => { const p = new URLSearchParams(params); if (e.target.value) p.set('ticker', e.target.value); else p.delete('ticker'); setParams(p) }}>
              <option value="">All tickers</option>
              {s.tickers.map((t) => <option key={t.ticker} value={t.ticker}>{t.ticker}{t.held ? '' : ' (watching)'}</option>)}
            </select>
            <Tabs label="Importance" value={imp} onChange={setImp} options={[
              { id: 'important_up', label: `Important (${((c.important ?? 0) + (c.imminent_threat ?? 0)).toLocaleString()})` },
              { id: 'normal', label: 'Normal' }, { id: 'not_important', label: 'Not important' }, { id: '', label: 'All' },
            ]} />
            <select className="cv-select" aria-label="Sentiment" value={sent} onChange={(e) => setSent(e.target.value)}>
              <option value="">Any sentiment</option>
              {(Object.keys(SENTIMENT_LABEL) as Sentiment[]).map((k) => <option key={k} value={k}>{SENTIMENT_LABEL[k]}</option>)}
            </select>
            <input className="cv-search" type="search" placeholder="Search headlines" aria-label="Search headlines" value={q} onChange={(e) => setQ(e.target.value)} />
          </div>
          {data.items.length === 0 ? (
            <p className="muted">{s.unlabeled > 0 && imp ? 'Nothing labeled like this yet. Labeling is still running.' : 'No news matches.'}</p>
          ) : (
            <ul className="cv-news">{data.items.map((i) => <NewsRow key={i.id} item={i} showTicker={!ticker} onChange={update} />)}</ul>
          )}
          {data.more && <button className="btn btn-small" disabled={more} onClick={loadMore}>{more ? 'Loading…' : 'Show older'}</button>}
        </Panel>
        <Panel title="Watchlist">
          <Watchlist status={s} onStatus={(st) => setData({ ...data, status: st })} />
        </Panel>
      </div>
    </div>
  )
}

/** Important news for one holding, on its page. */
export function HoldingNews({ ticker }: { ticker: string }) {
  const [data, setData] = useState<NewsList | null>(null)
  const [error, setError] = useState('')
  useEffect(() => { cv.news({ ticker, importance: 'important_up', limit: 6 }).then(setData).catch((e: ApiError) => setError(e.message)) }, [ticker])
  if (!ticker) return null
  return (
    <Panel title="Important news" action={<Link className="btn btn-small" to={`/conviction/news?ticker=${encodeURIComponent(ticker)}`}>All {ticker} news</Link>}>
      {error ? <p className="error small">{error}</p> : !data ? <Loading rows={2} /> : data.items.length === 0
        ? <p className="muted">Nothing important about {ticker} so far.</p>
        : <ul className="cv-news">{data.items.map((i) => <NewsRow key={i.id} item={i} showTicker={false} onChange={(n) => setData({ ...data, items: data.items.map((x) => (x.id === n.id ? n : x)) })} />)}</ul>}
    </Panel>
  )
}
