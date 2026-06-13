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

const STATUS_LABELS: Record<string, string> = {
  completed: 'Completed', running: 'Running', failed: 'Failed',
  queued: 'Queued', assigned: 'Assigned', cancelled: 'Cancelled',
  online: 'Online', offline: 'Offline', active: 'Active', inactive: 'Inactive',
}

function useStatusColor() {
  function statusColor(status: string | undefined | null): string {
    if (!status) return 'purple'
    return STATUS_MAP[status.toLowerCase()] || 'purple'
  }

  function statusBadge(text: string, status?: string | null) {
    return { text, color: statusColor(status) }
  }

  function statusLabel(status: string): string {
    return STATUS_LABELS[status] || status.charAt(0).toUpperCase() + status.slice(1)
  }

  return { statusColor, statusBadge, statusLabel }
}

export { STATUS_MAP, STATUS_LABELS, useStatusColor }
