/** Blur dollar amounts only, so percentages stay readable: the eye's sibling. Remembered on this device.
 *
 * Dollar figures are spread through text like "$389,841 invested", so instead of wrapping each one in an element,
 * the matches are marked with the CSS Custom Highlight API (::highlight(cv-usd) in conviction.css). That never
 * touches the DOM React owns. Chart text drawn in SVG gets the same treatment through a class on <html>. */
import { useSyncExternalStore } from 'react'

const KEY = 'cv-hide-usd'
const NAME = 'cv-usd'
// "$1,234", "−$4,247.10", "+$9,247", "$423.4K", "$0.67"
const DOLLARS = /[−+-]?\$\s?\d[\d,]*(?:\.\d+)?\s?[KMBT]?/g
const watchers = new Set<() => void>()
let on = localStorage.getItem(KEY) === '1'
let observer: MutationObserver | null = null
let queued = 0

function paint() {
  queued = 0
  const reg = (CSS as unknown as { highlights?: Map<string, unknown> }).highlights
  const HL = (window as unknown as { Highlight?: new (...r: Range[]) => unknown }).Highlight
  if (!reg || !HL) return
  const ranges: Range[] = []
  const walk = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT)
  for (let n = walk.nextNode(); n; n = walk.nextNode()) {
    const text = n.nodeValue || ''
    if (!text.includes('$') || !(n.parentElement?.closest('.cv'))) continue
    if (n.parentElement.closest('input, textarea, select, option')) continue
    for (const m of text.matchAll(DOLLARS)) {
      const r = document.createRange()
      r.setStart(n, m.index)
      r.setEnd(n, m.index + m[0].length)
      ranges.push(r)
    }
  }
  reg.set(NAME, new HL(...ranges))
}

function apply() {
  const reg = (CSS as unknown as { highlights?: Map<string, unknown> }).highlights
  if (on) {
    document.documentElement.dataset.cvHideUsd = ''
    paint()
    observer ??= new MutationObserver(() => { queued ||= requestAnimationFrame(paint) })
    observer.observe(document.body, { subtree: true, childList: true, characterData: true })
  } else {
    delete document.documentElement.dataset.cvHideUsd
    observer?.disconnect()
    if (queued) cancelAnimationFrame(queued)
    queued = 0
    reg?.delete(NAME)
  }
}

if (on) requestAnimationFrame(apply)

export function useHiddenDollars(): [boolean, () => void] {
  const value = useSyncExternalStore((f) => { watchers.add(f); return () => { watchers.delete(f) } }, () => on)
  return [value, () => {
    on = !on
    localStorage.setItem(KEY, on ? '1' : '0')
    apply()
    watchers.forEach((f) => f())
  }]
}
