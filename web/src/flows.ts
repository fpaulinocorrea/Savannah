/** Turn the report data into flows for the Flow view (and for SankeyArt).
 *  Every flow is positive and every middle box takes in what it sends out. */
import type { BalanceSheet, CashFlow, PL, ReportRow, ReportSection } from './api'

export type Tone = 'in' | 'out' | 'eq' | 'bad' | 'hub' | 'good'
export type FlowNode = { id: string; tone: Tone; path?: string; prev?: number }
export type Flow = { source: string; target: string; cents: number }
export type FlowModel = { flows: Flow[]; nodes: Map<string, FlowNode>; check: number }

class Builder {
  flows: Flow[] = []
  nodes = new Map<string, FlowNode>()
  /** A unique, SankeyArt-safe name (no colons or brackets). */
  name(want: string, path?: string) {
    const base = want.replace(/[[\]]/g, '').replace(/:/g, ' – ').trim() || 'Other'
    let n = base
    for (let i = 2; this.nodes.has(n) && this.nodes.get(n)!.path !== path; i++) n = `${base} (${i})`
    return n
  }
  node(id: string, tone: Tone, path?: string, prev?: number) {
    if (!this.nodes.has(id)) this.nodes.set(id, { id, tone, path, prev })
    return id
  }
  flow(source: string, target: string, cents: number) {
    if (cents > 0) this.flows.push({ source, target, cents })
  }
}

type Item = { name: string; cents: number; path?: string; prev?: number; kids?: Item[] }

/** Top-level rows of a section (one more level for big parents when `detail` is on), small ones folded into "Other". */
function items(sections: ReportSection[], idx: number, detail: boolean, prevIdx?: number): Item[] {
  const out: Item[] = []
  for (const s of sections) {
    const rows = s.rows
    rows.forEach((r, i) => {
      if (r.depth !== 0) return
      const it: Item = { name: r.name, cents: r.values[idx], path: r.path, prev: prevIdx !== undefined ? r.values[prevIdx] : undefined }
      if (detail && r.parent) {
        const kids: ReportRow[] = []
        for (let j = i + 1; j < rows.length && rows[j].depth > 0; j++) if (rows[j].depth === 1) kids.push(rows[j])
        const sameSign = kids.every((k) => Math.sign(k.values[idx]) === Math.sign(r.values[idx]) || k.values[idx] === 0)
        const live = kids.filter((k) => k.values[idx] !== 0)
        if (sameSign && live.length > 1) {
          it.kids = live.map((k) => ({ name: k.name, cents: k.values[idx], path: k.path, prev: prevIdx !== undefined ? k.values[prevIdx] : undefined }))
        }
      }
      if (it.cents !== 0) out.push(it)
    })
  }
  return out
}

/** Keep the order, but fold items under 1% of the side's total into one "Other …" item. */
function fold(list: Item[], label: string): Item[] {
  const total = list.reduce((a, i) => a + Math.abs(i.cents), 0)
  const small = list.filter((i) => Math.abs(i.cents) < total * 0.01)
  if (small.length < 2) return [...list].sort((a, b) => Math.abs(b.cents) - Math.abs(a.cents))
  const keep = list.filter((i) => !small.includes(i)).sort((a, b) => Math.abs(b.cents) - Math.abs(a.cents))
  const sign = Math.sign(small[0].cents) || 1
  return [...keep, { name: label, cents: small.reduce((a, i) => a + Math.abs(i.cents), 0) * sign }]
}

/** One item into or out of a hub, splitting into its sub-categories when it has them. */
function spend(b: Builder, hub: string, it: Item, tone: Tone) {
  const id = b.node(b.name(it.name, it.path), tone, it.path, it.prev === undefined ? undefined : Math.abs(it.prev))
  b.flow(hub, id, Math.abs(it.cents))
  for (const k of it.kids ?? []) b.flow(id, b.node(b.name(k.name, k.path), tone, k.path, k.prev === undefined ? undefined : Math.abs(k.prev)), Math.abs(k.cents))
}
function earn(b: Builder, hub: string, it: Item, tone: Tone) {
  const id = b.node(b.name(it.name, it.path), tone, it.path, it.prev === undefined ? undefined : Math.abs(it.prev))
  for (const k of it.kids ?? []) b.flow(b.node(b.name(k.name, k.path), tone, k.path, k.prev === undefined ? undefined : Math.abs(k.prev)), id, Math.abs(k.cents))
  b.flow(id, hub, Math.abs(it.cents))
}

export function plFlows(data: PL, detail: boolean): FlowModel {
  const n = data.columns.length
  const prevIdx = data.has_prev ? n + 1 : undefined
  const pick = (keys: string[]) => data.sections.filter((s) => keys.includes(s.key))
  const inc = items(pick(['income', 'other_income']), n, detail, prevIdx)
  const exp = items(pick(['cogs', 'expense', 'other_expense']), n, detail, prevIdx)
  // Negative income (refunds, discounts) is money out; negative expenses (rebates) are money in.
  const sources = fold([...inc.filter((i) => i.cents > 0), ...exp.filter((i) => i.cents < 0)], 'Other income')
  const contra = inc.filter((i) => i.cents < 0)
  const costs = fold(exp.filter((i) => i.cents > 0), 'Other expenses')
  const I = sources.reduce((a, i) => a + Math.abs(i.cents), 0)
  const C = contra.reduce((a, i) => a - i.cents, 0)
  const E = costs.reduce((a, i) => a + i.cents, 0)
  const net = I - C - E

  const b = new Builder()
  const hub = b.node('Money in', 'hub')
  for (const s of sources) earn(b, hub, s, 'in')
  if (net > 0) b.flow(hub, b.node('Profit', 'good'), net)
  const exHub = b.node('Expenses', 'hub')
  if (net < 0) {
    b.flow(hub, exHub, Math.max(I - C, 0))
    b.flow(b.node('Net loss', 'bad'), exHub, -net)
  } else {
    b.flow(hub, exHub, E)
  }
  for (const c of contra) spend(b, hub, c, 'out')
  for (const c of costs) spend(b, exHub, c, 'out')
  return { flows: b.flows, nodes: b.nodes, check: net - data.lines.net_income[n] }
}

export function cashFlows(data: CashFlow, detail: boolean): FlowModel {
  const n = data.columns.length
  const all = items(data.sections, n, detail)
  const ins = fold(all.filter((i) => i.cents > 0), 'Other money in')
  const outs = fold(all.filter((i) => i.cents < 0), 'Other money out')
  const net = all.reduce((a, i) => a + i.cents, 0)
  const b = new Builder()
  const hub = b.node('Cash in', 'hub')
  for (const s of ins) earn(b, hub, s, 'in')
  if (net < 0) b.flow(b.node('From bank balance', 'bad'), hub, -net)
  if (net > 0) b.flow(hub, b.node('Added to bank balance', 'good'), net)
  for (const o of outs) spend(b, hub, o, 'out')
  return { flows: b.flows, nodes: b.nodes, check: net - data.net_change[n] }
}

export function bsFlows(data: BalanceSheet, detail: boolean): FlowModel {
  const side = (s: string) => data.sections.filter((x) => x.side === s)
  const assets = items(side('assets'), 0, detail)
  const owed = items(side('liabilities'), 0, detail)
  const equity = data.totals.equity[0]
  const b = new Builder()
  const hub = b.node('Total assets', 'hub')
  for (const a of fold(assets.filter((i) => i.cents > 0), 'Other assets')) earn(b, hub, a, 'in')
  for (const l of owed.filter((i) => i.cents < 0)) earn(b, hub, l, 'in') // an overpaid card is something you own
  if (equity < 0) b.flow(b.node('Negative equity', 'bad'), hub, -equity)
  if (equity > 0) b.flow(hub, b.node("Owner's equity", 'eq'), equity)
  for (const l of fold(owed.filter((i) => i.cents > 0), 'Other debts')) spend(b, hub, l, 'out')
  for (const a of assets.filter((i) => i.cents < 0)) spend(b, hub, a, 'out') // e.g. depreciation taken off
  const ins = b.flows.filter((f) => f.target === hub).reduce((a, f) => a + f.cents, 0)
  const outs = b.flows.filter((f) => f.source === hub).reduce((a, f) => a + f.cents, 0)
  // When the books don't balance yet, show the gap as its own band instead of hiding it.
  const gap = b.node("Doesn't balance yet", 'bad')
  if (ins > outs) b.flow(hub, gap, ins - outs)
  if (outs > ins) b.flow(gap, hub, outs - ins)
  if (ins === outs) b.nodes.delete(gap)
  return { flows: b.flows, nodes: b.nodes, check: data.balanced ? ins - outs : 0 }
}

/** The same flows in SankeyArt's format (dollars). */
export function sankeyArtDiagram(m: FlowModel, kind: 'income' | 'cashflow' | 'balance', title: string) {
  const colors: Record<Tone, string> = { in: '#18875A', out: '#D08E0E', eq: '#4A6FA5', bad: '#B42318', hub: '#4A524E', good: '#17694A' }
  return {
    version: 1,
    statement_type: kind,
    title,
    settings: { unit_prefix: '$', nr_of_decimals: '0' },
    flows: m.flows.map((f) => ({ source: f.source, target: f.target, amount: f.cents / 100 })),
    nodes: [...m.nodes.values()].map((n) => ({ name: n.id, color: colors[n.tone] })),
  }
}
