export const CHECKPOINT_COLORS = {
  Low: '#16a34a',
  Moderate: '#eab308',
  High: '#f97316',
  Severe: '#dc2626',
  'No Travel': '#7f1d1d',
  UNAVAILABLE: '#64748b',
}

export const ROUTE_SAFETY_BADGES = {
  SAFE: { label: 'SAFE', bg: '#dcfce7', color: '#166534', border: '#86efac' },
  CAUTION: { label: 'CAUTION', bg: '#fef9c3', color: '#854d0e', border: '#fde047' },
  NO_TRAVEL: { label: 'NO TRAVEL', bg: '#fee2e2', color: '#991b1b', border: '#fca5a5' },
}

export const ROUTE_LINE_COLORS = ['#2563eb', '#0d9488', '#7c3aed']

export function formatDuration(seconds) {
  if (seconds == null) return '—'
  const totalMinutes = Math.round(seconds / 60)
  const hours = Math.floor(totalMinutes / 60)
  const mins = totalMinutes % 60
  return hours > 0 ? `${hours}h ${mins}m` : `${mins}m`
}

export function formatUtcTimestamp(isoStr, timeZone) {
  if (!isoStr) return '—'
  const date = new Date(isoStr)
  if (Number.isNaN(date.getTime())) return isoStr
  const options = {
    month: 'short',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
    timeZone: timeZone || 'UTC',
    timeZoneName: 'short',
  }
  try {
    return date.toLocaleString(undefined, options)
  } catch {
    return date.toLocaleString(undefined, { ...options, timeZone: 'UTC' })
  }
}
