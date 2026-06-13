/**
 * Shared formatting utilities — extracted from 8+ views that each
 * reimplemented fmtDate, statusColor, statusBadge, etc.
 *
 * Usage:
 *   const { fmtDate, fmtCurrency, fmtPercent, fmtDuration } = useFormatting()
 */

/** Short date: "06-01 14:30" */
function fmtShort(d: string | null | undefined): string {
  if (!d) return '—'
  return d.slice(5, 16).replace('T', ' ')
}

/** Full date: "2026-06-01 14:30:00" */
function fmtFull(d: string | null | undefined): string {
  if (!d) return '—'
  return d.replace('T', ' ').slice(0, 19)
}

/** Date only: "2026-06-01" */
function fmtDate(d: string | null | undefined): string {
  if (!d || d === '-') return '-'
  return d.slice(0, 10)
}

/** Localized currency: "1,000,000.00" */
function fmtCurrency(n: number | undefined | null): string {
  if (n == null || isNaN(n)) return '0.00'
  return n.toLocaleString('zh-CN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
}

/** Fixed-decimal number */
function fmtNumber(n: number | undefined | null, decimals = 2): string {
  if (n == null || isNaN(n)) return '—'
  return Number(n).toFixed(decimals)
}

/** Duration from seconds: "15.3m" */
function fmtDuration(s: number | undefined | null): string {
  if (!s) return '—'
  if (s < 60) return `${s.toFixed(0)}s`
  return `${(s / 60).toFixed(1)}m`
}

/** Uptime from seconds: "3d 5h" */
function fmtUptime(seconds: number): string {
  if (seconds < 60) return `${Math.round(seconds)}s`
  if (seconds < 3600) return `${Math.round(seconds / 60)}m`
  if (seconds < 86400) return `${Math.round(seconds / 3600)}h`
  return `${Math.round(seconds / 86400)}d ${Math.round((seconds % 86400) / 3600)}h`
}

/** Time since timestamp: "5m ago" */
function timeSince(ts: string | null | undefined): string {
  if (!ts) return 'never'
  const diff = Date.now() - new Date(ts).getTime()
  if (diff < 0) return 'just now'
  if (diff < 60000) return `${Math.round(diff / 1000)}s ago`
  if (diff < 3600000) return `${Math.round(diff / 60000)}m ago`
  return `${Math.round(diff / 3600000)}h ago`
}

/** Status label for display */
function statusLabel(status: string): string {
  const map: Record<string, string> = {
    completed: 'Completed', running: 'Running', failed: 'Failed',
    queued: 'Queued', assigned: 'Assigned', cancelled: 'Cancelled',
    online: 'Online', offline: 'Offline', active: 'Active', inactive: 'Inactive',
    degraded: 'Degraded', error: 'Error', stale: 'Stale', busy: 'Busy', idle: 'Idle',
  }
  return map[status] || status.charAt(0).toUpperCase() + status.slice(1)
}

function useFormatting() {
  return { fmtShort, fmtFull, fmtDate, fmtCurrency, fmtNumber, fmtDuration, fmtUptime, timeSince, statusLabel }
}

export { fmtShort, fmtFull, fmtDate, fmtCurrency, fmtNumber, fmtDuration, fmtUptime, timeSince, statusLabel, useFormatting }
