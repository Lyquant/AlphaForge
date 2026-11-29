import { readonly, ref } from 'vue'
import { streamUrl } from '../services/stream'

/**
 * One Server-Sent Events connection per tab, shared by every page.
 *
 * The backend pushes when state actually changes (job progress, a finished
 * run, a new notification), so pages no longer poll: they load once over HTTP
 * and then refresh only when the matching event arrives.
 */
export type RealtimeEvent = {
  topic: string
  [key: string]: any
}

type Handler = (event: RealtimeEvent) => void

const TOPICS = ['job', 'run', 'notification', 'event', 'assistant'] as const
const RETRY_MIN = 1_000
const RETRY_MAX = 30_000

const handlers = new Map<string, Set<Handler>>()
const connected = ref(false)
const ready = ref(false)

let source: EventSource | null = null
let retryDelay = RETRY_MIN
let retryTimer: number | null = null
let started = false

function eventStreamUrl(): string {
  // streamUrl also adds ?token= when the deployment requires one.
  return streamUrl('/api/events/stream', { topics: TOPICS.join(',') })
}

function emit(topic: string, event: RealtimeEvent) {
  const set = handlers.get(topic)
  if (!set) return
  for (const handler of set) {
    try {
      handler(event)
    } catch (error) {
      console.error('[realtime] handler failed', topic, error)
    }
  }
}

function scheduleReconnect() {
  if (retryTimer !== null) return
  retryTimer = window.setTimeout(() => {
    retryTimer = null
    connect()
  }, retryDelay)
  retryDelay = Math.min(retryDelay * 2, RETRY_MAX)
}

function connect() {
  if (typeof window === 'undefined' || typeof EventSource === 'undefined') return
  if (source) source.close()
  source = new EventSource(eventStreamUrl())

  source.addEventListener('ready', () => {
    connected.value = true
    ready.value = true
    retryDelay = RETRY_MIN
  })
  for (const topic of TOPICS) {
    source.addEventListener(topic, (event: MessageEvent) => {
      let payload: any = {}
      try {
        payload = JSON.parse(event.data)
      } catch {
        return
      }
      emit(topic, { ...payload, topic })
    })
  }
  source.onopen = () => {
    connected.value = true
  }
  source.onerror = () => {
    connected.value = false
    // EventSource retries on its own, but a 401 or a stopped backend leaves it
    // CLOSED for good — recreate with backoff in that case.
    if (source?.readyState === EventSource.CLOSED) {
      source = null
      scheduleReconnect()
    }
  }
}

function onVisible() {
  if (document.visibilityState !== 'visible' || !started) return
  if (!source || source.readyState === EventSource.CLOSED) {
    retryDelay = RETRY_MIN
    connect()
  }
}

export function startRealtime() {
  if (started) return
  started = true
  connect()
  document.addEventListener('visibilitychange', onVisible)
}

export function stopRealtime() {
  started = false
  document.removeEventListener('visibilitychange', onVisible)
  if (retryTimer !== null) window.clearTimeout(retryTimer)
  retryTimer = null
  source?.close()
  source = null
  connected.value = false
  ready.value = false
}

/** Register a handler for one topic; returns the unsubscribe function. */
export function onRealtime(topic: string, handler: Handler): () => void {
  let set = handlers.get(topic)
  if (!set) {
    set = new Set()
    handlers.set(topic, set)
  }
  set.add(handler)
  return () => {
    set?.delete(handler)
    if (set && set.size === 0) handlers.delete(topic)
  }
}

/**
 * Coalesce a burst of events into one call. A backtest emits a progress event
 * per checkpoint, so handlers that hit the API must not fire per event.
 */
export function debounce<A extends any[]>(fn: (...args: A) => void, ms = 400) {
  let timer: number | null = null
  let lastArgs: A | null = null
  return (...args: A) => {
    lastArgs = args
    if (timer !== null) return
    timer = window.setTimeout(() => {
      timer = null
      const pending = lastArgs
      lastArgs = null
      if (pending) fn(...pending)
    }, ms)
  }
}

export const realtimeConnected = readonly(connected)
export const realtimeReady = readonly(ready)
