/**
 * Centralized status-to-color mapping used across all views.
 * Replaces duplicated statusColor()/statusBadge() functions.
 */

const STATUS_MAP: Record<string, string> = {
  // Green — success / active
  ok: 'green', online: 'green', completed: 'green', running: 'green',
  active: 'green', started: 'green', success: 'green', deployed: 'green',

  // Red — failure / stopped
  error: 'red', failed: 'red', stopped: 'red', rejected: 'red',
  offline: 'red', 'false': 'red', dead: 'red',

  // Amber — pending / warning
  warning: 'amber', degraded: 'amber', queued: 'amber',
  pending: 'amber', assigned: 'amber', idle: 'amber',

  // Blue — neutral / info
  draft: 'blue', registered: 'blue', paused: 'blue',

  // Purple — special states
  cancelled: 'purple',
}

export function useStatusColor() {
  function statusColor(status: string | undefined | null): string {
    if (!status) return 'purple'
    return STATUS_MAP[status.toLowerCase()] || 'purple'
  }

  function statusBadge(text: string, status?: string | null) {
    return { text, color: statusColor(status) }
  }

  return { statusColor, statusBadge }
}
