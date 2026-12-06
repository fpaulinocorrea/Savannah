import type { SchedTrigger } from './api'

export const WEEKDAYS = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday']

export function clock(hhmm: string) {
  const [h, m] = (hhmm || '12:00').split(':').map(Number)
  const ap = h < 12 ? 'AM' : 'PM'
  return `${h % 12 || 12}${m ? `:${String(m).padStart(2, '0')}` : ''} ${ap}`
}

function amount(t: SchedTrigger) {
  const one = t.amount === 1
  const unit = t.unit === 'days' ? (one ? 'day' : 'days') : t.unit === 'minutes' ? (one ? 'minute' : 'minutes') : one ? 'hour' : 'hours'
  return `${t.amount} ${unit}`
}

/** A trigger in plain words: "4 days before check-in", "Every Tuesday, 4 PM". */
export function whenText(t: SchedTrigger | undefined): string {
  if (!t) return 'Not set'
  switch (t.timing) {
    case 'weekly': return `Every ${WEEKDAYS[t.weekday ?? 0]}, ${clock(t.at)}`
    case 'hospitable_only': return 'Hospitable-only event'
    case 'inquiry': return t.amount ? `${amount(t)} after a new inquiry` : 'Right after a new inquiry'
    case 'request': return t.amount ? `${amount(t)} after a request to book` : 'Right after a request to book'
    case 'after_booking': return t.amount ? `${amount(t)} after booking` : 'Right after booking'
    case 'changed': return t.amount ? `${amount(t)} after dates or guests change` : 'When dates or guests change'
  }
  const words: Record<string, string> = {
    before_checkin: 'before check-in', after_checkin: 'after check-in', before_checkout: 'before check-out', after_checkout: 'after check-out',
  }
  const asDays = t.unit === 'hours' && t.amount >= 48 && t.amount % 24 === 0
  const base = `${asDays ? `${t.amount / 24} days` : amount(t)} ${words[t.timing] ?? t.timing}`
  return t.unit === 'days' ? `${base}, ${clock(t.at)}` : base
}

export function dayTime(iso: string | null) {
  if (!iso) return ''
  return new Date(iso).toLocaleString(undefined, { weekday: 'short', month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' })
}

export function day(iso: string) {
  if (!iso) return ''
  return new Date(iso.slice(0, 10) + 'T12:00').toLocaleDateString(undefined, { month: 'short', day: 'numeric' })
}

export const shortHome = (name: string) => (name || '').split('|')[0].trim()
