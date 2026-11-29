/**
 * Base origin for EventSource connections.
 *
 * The Vite dev proxy buffers `text/event-stream` responses (the browser gets no
 * bytes until the connection closes), so in development the streams connect
 * straight to the API origin, which allows CORS from the dev frontend. In a
 * build the app is served by FastAPI itself, so a relative path is right.
 */
export function streamBase(): string {
  const configured = (import.meta.env.VITE_API_ORIGIN as string | undefined) || ''
  if (configured) return configured.replace(/\/$/, '')
  if (typeof window !== 'undefined' && window.location.port === '3001') {
    return `http://${window.location.hostname}:8200`
  }
  return ''
}

export function streamUrl(path: string, params: Record<string, string> = {}): string {
  const query = new URLSearchParams(params)
  const token = localStorage.getItem('alphaforge.apiToken') || ''
  if (token) query.set('token', token)
  const suffix = query.toString()
  return `${streamBase()}${path}${suffix ? `?${suffix}` : ''}`
}
