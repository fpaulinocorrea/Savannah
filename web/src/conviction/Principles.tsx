import { useEffect, useState } from 'react'
import { ApiError } from '../api'
import { cv, type PrinciplesVersion } from './cvApi'
import { Failed, Head, Loading, Panel, useLoad } from './Parts'

const SECTION = /^\s*#+\s*(background|goals?)\b.*$/gim

/** Same split as the server: [rules part, text under "# Goals", text under "# Background"], in any order. */
export function splitSections(text: string): [string, string, string] {
  const ms = [...text.matchAll(SECTION)]
  if (!ms.length) return [text, '', '']
  const out: Record<'goals' | 'background', string[]> = { goals: [], background: [] }
  ms.forEach((m, i) => {
    const end = i + 1 < ms.length ? ms[i + 1].index! : text.length
    const body = text.slice(m.index! + m[0].length, end).trim()
    if (body) out[m[1].toLowerCase() === 'background' ? 'background' : 'goals'].push(body)
  })
  return [text.slice(0, ms[0].index!), out.goals.join('\n\n'), out.background.join('\n\n')]
}

/** Same split as the server: each paragraph is a rule; with no blank lines, each line is one. Lines starting with # are headings. */
export function splitRules(text: string): string[] {
  const t = splitSections(text)[0].split('\n').filter((l) => !/^\s*#/.test(l)).join('\n').trim()
  if (!t) return []
  const parts = /\n\s*\n/.test(t) ? t.split(/\n\s*\n/) : t.split('\n')
  return parts.map((p) => p.replace(/^\s*(?:\d+[.)]|[-*•])\s+/, '').trim()).filter(Boolean)
}

export function savedLabel(iso: string) {
  return new Date(iso).toLocaleString(undefined, { month: 'short', day: 'numeric', year: 'numeric', hour: 'numeric', minute: '2-digit' })
}

const STARTER = `1. I only buy businesses I understand and could explain to a friend in two sentences.

2. No single stock grows above 15% of the portfolio.

3. I buy for at least five years. A falling price alone is never a reason to sell.`

export default function Principles() {
  const { data, error, reload } = useLoad(() => cv.principles(), [])
  const [text, setText] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [msg, setMsg] = useState('')
  const [old, setOld] = useState<PrinciplesVersion | null>(null)

  useEffect(() => { if (data && text === null) setText(data.current.text) }, [data, text])

  if (error) return <Failed error={error} retry={reload} />
  if (!data || text === null) return <Loading rows={4} />
  const cur = data.current
  const changed = text.trim() !== cur.text.trim()
  const rules = splitRules(text)
  const [, goals, bg] = splitSections(text)

  async function save() {
    setBusy(true)
    setMsg('')
    try {
      const r = await cv.savePrinciples(text ?? '')
      setText(r.current.text)
      reload()
      setMsg(`Saved as version ${r.current.version}.`)
    } catch (e) { setMsg((e as ApiError).message) }
    setBusy(false)
  }

  return (
    <div className="cv-page">
      <Head title="Investing principles">
        {cur.version && <span className="muted small">Version {cur.version} · saved {savedLabel(cur.saved_at!)}</span>}
      </Head>
      <p className="muted cv-lede">The rules every buy and sale is held to. Write them in plain words. Each paragraph is one rule (or each line, if you use no blank lines). Lines starting with # are headings; anything under “# Goals” is your long-term goals, which Buffet weighs every move against, and anything under “# Background” is context he reads but never checks. Every save is kept, so old decisions still show the rules they were judged against.</p>
      <div className="cv-principles">
        <Panel title="Your principles">
          <label className="sr-only" htmlFor="cv-principles-text">Your principles</label>
          <textarea id="cv-principles-text" className="cv-textarea cv-principles-text" value={text} rows={16}
            placeholder={STARTER} onChange={(e) => { setText(e.target.value); setMsg('') }} />
          <div className="cv-form-actions">
            <button className="btn cv-btn-primary" disabled={busy || !changed} onClick={save}>{busy ? 'Saving…' : 'Save a new version'}</button>
            {changed && cur.version && <button className="btn btn-small" onClick={() => setText(cur.text)}>Undo changes</button>}
            {!cur.version && !text && <button className="btn btn-small" onClick={() => setText(STARTER)}>Start from an example</button>}
            {msg && <span className="small" role="status">{msg}</span>}
          </div>
        </Panel>
        <div className="cv-page">
          <Panel title={`As rules (${rules.length})`}>
            {rules.length ? (
              <ol className="cv-rules">{rules.map((r, i) => <li key={i}><b>{i + 1}</b><span>{r}</span></li>)}</ol>
            ) : <p className="muted">Nothing yet. Buffet will judge every idea against these, rule by rule.</p>}
          </Panel>
          {goals && (
            <Panel title="Long-term goals (weighed, not checked)">
              <p className="muted small cv-background">{goals}</p>
            </Panel>
          )}
          {bg && (
            <Panel title="Background (context, not checked)">
              <p className="muted small cv-background">{bg}</p>
            </Panel>
          )}
          {data.history.length > 1 && (
            <Panel title="Earlier versions">
              <ul className="cv-versions">
                {data.history.slice(1).map((h) => (
                  <li key={h.id}>
                    <button className="cv-row-btn" onClick={() => cv.principlesVersion(h.id).then(setOld).catch(() => {})}>Version {h.version}</button>
                    <span className="muted small">{savedLabel(h.saved_at)} · {h.rules} {h.rules === 1 ? 'rule' : 'rules'}</span>
                  </li>
                ))}
              </ul>
              {old && (
                <div className="cv-old-version">
                  <div className="cv-panel-head"><b>Version {old.version}</b><button className="btn btn-small" onClick={() => setOld(null)}>Close</button></div>
                  <ol className="cv-rules">{old.rules.map((r, i) => <li key={i}><b>{i + 1}</b><span>{r}</span></li>)}</ol>
                </div>
              )}
            </Panel>
          )}
        </div>
      </div>
    </div>
  )
}
