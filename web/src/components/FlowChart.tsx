import { useEffect, useMemo, useRef, useState } from 'react'
import { ExternalLink } from 'lucide-react'
import { api, ApiError, money } from '../api'
import { sankeyArtDiagram, type FlowModel, type FlowNode } from '../flows'

const TONE: Record<FlowNode['tone'], string> = {
  in: 'var(--chart-in)', out: 'var(--chart-out)', eq: 'var(--chart-eq)', bad: 'var(--danger)', hub: 'var(--stone)', good: 'var(--acacia)',
}

type LNode = FlowNode & { col: number; value: number; x: number; y: number; h: number; ins: LLink[]; outs: LLink[]; ly: number; two: boolean }
type LLink = { s: LNode; t: LNode; cents: number; w: number; sy: number; ty: number }

const CHAR = 6.9 // average px per character at 12px Geist

function layout(model: FlowModel, width: number) {
  const nodes = new Map<string, LNode>()
  const get = (id: string) => {
    if (!nodes.has(id)) nodes.set(id, { ...(model.nodes.get(id) ?? { id, tone: 'hub' as const }), col: 0, value: 0, x: 0, y: 0, h: 0, ins: [], outs: [], ly: 0, two: false })
    return nodes.get(id)!
  }
  const links: LLink[] = model.flows.map((f) => {
    const l = { s: get(f.source), t: get(f.target), cents: f.cents, w: 0, sy: 0, ty: 0 }
    l.s.outs.push(l); l.t.ins.push(l)
    return l
  })
  const all = [...nodes.values()]
  // Columns: longest path from the left, then pull starting boxes next to what they feed.
  for (let changed = true, guard = 0; changed && guard < 50; guard++) {
    changed = false
    for (const l of links) if (l.t.col < l.s.col + 1) { l.t.col = l.s.col + 1; changed = true }
  }
  for (const n of all) if (!n.ins.length && n.outs.length) n.col = Math.min(...n.outs.map((l) => l.t.col)) - 1
  for (const n of all) n.value = Math.max(n.ins.reduce((a, l) => a + l.cents, 0), n.outs.reduce((a, l) => a + l.cents, 0))
  const ncol = Math.max(...all.map((n) => n.col)) + 1
  const cols = Array.from({ length: ncol }, (_, i) => all.filter((n) => n.col === i))

  const narrow = width < 560
  const labelOf = (n: LNode) => (n.id.length + money(n.value).length - 2) * CHAR + 16
  const left = Math.min(narrow ? 110 : 190, Math.max(...cols[0].map(labelOf)))
  const right = Math.min(narrow ? 120 : 280, Math.max(...cols[ncol - 1].map(labelOf)))
  const nodeW = 10, gap = 12
  const height = Math.max(280, Math.max(...cols.map((c) => c.length)) * 26)
  const k = Math.min(...cols.map((c) => (height - gap * (c.length - 1)) / Math.max(c.reduce((a, n) => a + n.value, 0), 1)))
  const step = ncol > 1 ? (width - left - right - nodeW) / (ncol - 1) : 0
  cols.forEach((c, i) => {
    const total = c.reduce((a, n) => a + Math.max(n.value * k, 2), 0) + gap * (c.length - 1)
    let y = (height - total) / 2
    for (const n of c) { n.x = left + i * step; n.y = y; n.h = Math.max(n.value * k, 2); y += n.h + gap }
  })
  // Stack bands at each box in the order of the box at their other end, so they don't cross needlessly.
  for (const n of all) {
    let o = 0
    for (const l of [...n.outs].sort((a, b) => a.t.y - b.t.y)) { l.w = l.cents * k; l.sy = n.y + o + l.w / 2; o += l.w }
    let i = 0
    for (const l of [...n.ins].sort((a, b) => a.s.y - b.s.y)) { l.ty = n.y + i + l.cents * k / 2; i += l.cents * k }
  }
  // Labels: two lines (name, amount) for tall boxes, one line for small ones, then nudged apart so none overlap.
  let bottom = height
  for (const c of cols) {
    const LINE = 15
    for (const n of c) n.two = n.h >= 30
    const size = (n: LNode) => (n.two ? 2 * LINE : LINE)
    let prev = -2 // never above the top edge
    for (const n of c) { // c is already top to bottom
      const want = n.y + n.h / 2 - size(n) / 2
      n.ly = Math.max(want, prev + 2)
      prev = n.ly + size(n)
    }
    bottom = Math.max(bottom, prev)
  }
  return { nodes: all, links, height: bottom, ncol, nodeW, narrow }
}

export function FlowChart({ model, onPick, label }: { model: FlowModel; onPick?: (n: FlowNode) => void; label: string }) {
  const box = useRef<HTMLDivElement>(null)
  const [width, setWidth] = useState(900)
  const [tip, setTip] = useState<{ x: number; y: number; text: string[] } | null>(null)
  const [focus, setFocus] = useState<string | null>(null)
  useEffect(() => {
    if (!box.current) return
    const ro = new ResizeObserver(([e]) => setWidth(Math.max(320, Math.round(e.contentRect.width))))
    ro.observe(box.current)
    return () => ro.disconnect()
  }, [])
  const drawW = Math.max(width, 680) // narrower than this, the chart scrolls sideways
  const L = useMemo(() => layout(model, drawW), [model, drawW])
  const show = (e: React.MouseEvent, text: string[]) => {
    const r = box.current!.getBoundingClientRect()
    setTip({ x: e.clientX - r.left + box.current!.scrollLeft, y: e.clientY - r.top, text })
  }
  const before = (n: LNode) => (n.prev !== undefined ? [`Before: ${money(n.prev)}`] : [])

  return (
    <div className="flow" ref={box} onMouseLeave={() => setTip(null)}>
      <svg width={drawW} height={L.height + 8} viewBox={`0 -4 ${drawW} ${L.height + 8}`} role="img" aria-label={label}>
        <g className="flow-links">
          {L.links.map((l, i) => {
            const x0 = l.s.x + L.nodeW, x1 = l.t.x, m = (x0 + x1) / 2
            const colorFrom = l.s.tone === 'hub' ? l.t : l.s
            const lit = focus && (l.s.id === focus || l.t.id === focus)
            return (
              <path key={i} d={`M${x0},${l.sy}C${m},${l.sy} ${m},${l.ty} ${x1},${l.ty}`} stroke={TONE[colorFrom.tone]}
                strokeWidth={Math.max(l.w, 1)} className={lit ? 'is-lit' : focus ? 'is-dim' : ''}
                onMouseMove={(e) => show(e, [`${l.s.id} → ${l.t.id}`, money(l.cents)])} />
            )
          })}
        </g>
        {L.nodes.map((n) => {
          const first = n.col === 0, last = n.col === L.ncol - 1
          const tx = first ? n.x - 6 : n.x + L.nodeW + 6
          const anchor = first ? 'end' : 'start'
          const ly = n.ly + 11 // first baseline
          const cy = n.y + n.h / 2
          const moved = Math.abs(n.ly + (n.two ? 15 : 7.5) - cy) > 3
          const amount = money(Math.round(n.value / 100) * 100).replace(/\.00$/, '')
          const can = !!onPick && !!n.path
          return (
            <g key={n.id} className={`flow-node ${can ? 'can-pick' : ''} ${!first && !last ? 'is-mid' : ''}`}
              tabIndex={can ? 0 : undefined} role={can ? 'button' : undefined}
              aria-label={`${n.id}: ${money(n.value)}${can ? '. Show the transactions' : ''}`}
              onClick={() => can && onPick!(n)}
              onKeyDown={(e) => { if (can && (e.key === 'Enter' || e.key === ' ')) { e.preventDefault(); onPick!(n) } }}
              onMouseEnter={() => setFocus(n.id)} onMouseLeave={() => setFocus(null)} onFocus={() => setFocus(n.id)} onBlur={() => setFocus(null)}
              onMouseMove={(e) => show(e, [n.id, money(n.value), ...before(n), ...(can ? ['Click to see the transactions'] : [])])}>
              <rect x={n.x} y={n.y} width={L.nodeW} height={n.h} rx={2} fill={TONE[n.tone]} />
              {moved && <line className="fl-lead" x1={first ? n.x - 1 : n.x + L.nodeW + 1} y1={cy} x2={first ? tx + 2 : tx - 2} y2={n.ly + 7.5} />}
              {n.two ? (
                <>
                  <text x={tx} y={ly} textAnchor={anchor} className="fl-name">{n.id}</text>
                  <text x={tx} y={ly + 15} textAnchor={anchor} className="fl-val">{amount}</text>
                </>
              ) : (
                <text x={tx} y={ly} textAnchor={anchor}><tspan className="fl-name">{n.id}</tspan><tspan className="fl-val" dx={6}>{amount}</tspan></text>
              )}
            </g>
          )
        })}
      </svg>
      {tip && (
        <div className="flow-tip" style={{ left: Math.min(tip.x + 14, drawW - 200), top: tip.y + 14 }} role="status">
          {tip.text.map((t, i) => <span key={i} className={i === 0 ? 'ft-head' : ''}>{t}</span>)}
        </div>
      )}
    </div>
  )
}

/** The Flow view: the chart, a detail switch, and Open in SankeyArt. */
export function FlowPanel({ model, title, kind, detail, setDetail, onPick, note }: {
  model: FlowModel; title: string; kind: 'income' | 'cashflow' | 'balance'
  detail: boolean; setDetail: (v: boolean) => void; onPick?: (n: FlowNode) => void; note?: string
}) {
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')

  async function openSankeyArt() {
    setErr('')
    setBusy(true)
    const win = window.open('', '_blank') // open now so the browser doesn't block it
    try {
      const r = await api.sankeyArt(sankeyArtDiagram(model, kind, title))
      if (win) win.location.href = r.editor_url
      else window.location.href = r.editor_url
    } catch (e) {
      win?.close()
      setErr((e as ApiError).message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <figure className="chart flow-panel">
      <figcaption className="chart-head">
        <span className="chart-title">{title}</span>
        <label className="flow-detail">
          <input type="checkbox" checked={detail} onChange={(e) => setDetail(e.target.checked)} /> Show sub-categories
        </label>
      </figcaption>
      {model.flows.length ? (
        <FlowChart model={model} onPick={onPick} label={`${title}, as a flow diagram`} />
      ) : (
        <p className="muted">Nothing moved in this period.</p>
      )}
      <div className="flow-foot">
        <span className="muted small">{note ?? 'Click a box to see its transactions. Tiny items are grouped into "Other".'}</span>
        {model.flows.length > 0 && (
          <span className="flow-sa">
            <button className="btn btn-small" onClick={openSankeyArt} disabled={busy}>
              <ExternalLink size={15} aria-hidden="true" /> {busy ? 'Opening…' : 'Open in SankeyArt'}
            </button>
            <span className="muted small">Sends these totals (not your transactions) to sankeyart.com</span>
          </span>
        )}
        {err && <span className="error small" role="alert">{err}</span>}
      </div>
    </figure>
  )
}
