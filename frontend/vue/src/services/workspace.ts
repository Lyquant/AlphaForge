import api from './client'

/** The project's open sessions, shared by the web app and a desktop shell. */
export const workspaceApi = {
  get: () => api.get('/system/workspace'),
  put: (state: Record<string, unknown>, rev: number) =>
    api.put('/system/workspace', { state, rev }),
}
