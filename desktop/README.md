# AlphaForge desktop shell

A thin macOS shell around the existing web app. Electron owns the window, the
menu and (later) the native bridges; the UI, data, compute and the agent all
stay in the web app and the backend.

```
Electron window (BrowserWindow)
  └─ the same Vue app the browser serves
       └─ REST /api/*  +  SSE /api/events/stream  →  FastAPI + PostgreSQL
```

Nothing here reads the database, runs a backtest or calls a market data
provider: the server stays the single writer.

## Run it (dev)

The backend and the Vite dev server are the same as for the browser:

```bash
make dev-backend                 # :8200
cd frontend/vue && npm run dev   # :3001
cd desktop && npm install && npm start
```

`AF_URL` points the shell at another origin (default `http://localhost:3001`):

```bash
AF_URL=https://alphaforge.example.com npm start
```

## What this first cut does

- One window (1440×900, min 1100×700), hidden-inset title bar.
- Menu: New Window (⌘N), Edit/View/Window roles, DevTools in dev only.
- Single instance; a second launch focuses the existing window.
- Deep links: `alphaforge://session/strategy/<id>` and
  `alphaforge://session/chart/<market>/<symbol>` open the matching route.
- External links open in the default browser; the renderer has
  `nodeIntegration: false`, `sandbox: true`, no preload yet.

## What is deliberately not here yet

- **Keychain + device pairing.** The app still reads `alphaforge.apiToken`
  from the web app's storage. The next step is a Keychain-backed token and a
  browser pairing page (`api_tokens` per device).
- **Server-side workspace state.** Sessions and layouts live in `localStorage`,
  so this shell and the browser do not share a workspace yet; a
  `workspace_state` API is the fix.
- **Session windows / notifications / tray.** One window for now.
- **Packaging.** `electron-builder` + Developer ID signing/notarization, and a
  `VITE_API_ORIGIN` build of the frontend for a shell that does not load the
  remote dev server.
