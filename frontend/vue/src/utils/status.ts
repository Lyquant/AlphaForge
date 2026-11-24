/** Shared status → badge colour tone. Keeps the same state readable across modules. */
export type StatusTone = 'green' | 'amber' | 'red' | 'blue' | 'gray'

const TONES: Record<string, Record<string, StatusTone>> = {
  order: {
    pending: 'amber',
    partial: 'blue',
    filled: 'green',
    cancelled: 'gray',
    skipped: 'red',
    rejected: 'red',
  },
  plan: {
    planned: 'amber',
    approved: 'blue',
    executing: 'blue',
    executed: 'green',
    filled: 'green',
    cancelled: 'gray',
    failed: 'red',
  },
  job: {
    queued: 'gray',
    running: 'blue',
    completed: 'green',
    failed: 'red',
    cancelled: 'gray',
  },
  data: {
    ready: 'green',
    pending: 'amber',
    blocked: 'gray',
    running: 'blue',
    completed: 'green',
    failed: 'red',
    active: 'green',
    inactive: 'gray',
  },
}

export function statusTone(status: string, domain: keyof typeof TONES = 'order'): StatusTone {
  return TONES[domain]?.[status] || 'gray'
}
