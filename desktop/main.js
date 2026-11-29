// AlphaForge macOS shell.
//
// This is a thin client: it owns the window, the menu and (later) the native
// bridges, while the UI is the same web app the browser serves. Nothing in
// here reads the database, runs a backtest or talks to the market data.
const path = require('node:path')
const { app, BrowserWindow, Menu, shell } = require('electron')

const APP_ORIGIN = (process.env.AF_URL || 'http://localhost:3001').replace(/\/$/, '')
const PROTOCOL = 'alphaforge'

// Unpackaged Electron reports itself as "Electron" in the menu bar.
app.setName('AlphaForge')

/** @type {Map<string, BrowserWindow>} */
const windows = new Map()

function routeForDeepLink(raw) {
  try {
    const url = new URL(raw)
    if (url.protocol !== `${PROTOCOL}:`) return ''
    const parts = [url.hostname, ...url.pathname.split('/').filter(Boolean)]
    // alphaforge://session/strategy/<id>
    if (parts[0] === 'session' && parts[1] === 'strategy' && parts[2]) {
      return `${APP_ORIGIN}/strategies?id=${encodeURIComponent(parts[2])}`
    }
    // alphaforge://session/chart/<market>/<symbol>
    if (parts[0] === 'session' && parts[1] === 'chart' && parts[2] && parts[3]) {
      return `${APP_ORIGIN}/markets?market=${encodeURIComponent(parts[2])}&symbol=${encodeURIComponent(parts[3])}`
    }
    return APP_ORIGIN
  } catch {
    return APP_ORIGIN
  }
}

function openWindow(target = APP_ORIGIN) {
  const existing = windows.get(target)
  if (existing && !existing.isDestroyed()) {
    if (existing.isMinimized()) existing.restore()
    existing.focus()
    return existing
  }

  const win = new BrowserWindow({
    width: 1440,
    height: 900,
    minWidth: 1100,
    minHeight: 700,
    title: 'AlphaForge',
    backgroundColor: '#f7f7f8',
    titleBarStyle: 'hiddenInset',
    webPreferences: {
      preload: path.join(__dirname, 'preload.js'),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
    },
  })

  windows.set(target, win)
  win.on('closed', () => windows.delete(target))

  // A link that wants a new window belongs in the user's browser, not in a
  // second app window with no menu.
  win.webContents.setWindowOpenHandler(({ url }) => {
    shell.openExternal(url)
    return { action: 'deny' }
  })
  win.webContents.on('did-finish-load', () => {
    console.log(`[alphaforge-shell] loaded ${win.webContents.getURL()}`)
  })
  win.webContents.on('did-fail-load', (_event, code, description, url) => {
    console.error(`[alphaforge-shell] failed ${code} ${description} ${url}`)
  })

  win.loadURL(target)
  return win
}

function buildMenu() {
  const isDev = !app.isPackaged
  const template = [
    {
      label: app.name,
      submenu: [
        { role: 'about' },
        { type: 'separator' },
        { role: 'hide' },
        { role: 'hideOthers' },
        { role: 'unhide' },
        { type: 'separator' },
        { role: 'quit' },
      ],
    },
    {
      label: 'File',
      submenu: [
        { label: 'New Window', accelerator: 'CmdOrCtrl+N', click: () => openWindow() },
        { type: 'separator' },
        { role: 'close' },
      ],
    },
    { label: 'Edit', submenu: [{ role: 'undo' }, { role: 'redo' }, { type: 'separator' }, { role: 'cut' }, { role: 'copy' }, { role: 'paste' }, { role: 'selectAll' }] },
    {
      label: 'View',
      submenu: [
        { role: 'reload' },
        { role: 'forceReload' },
        ...(isDev ? [{ role: 'toggleDevTools' }] : []),
        { type: 'separator' },
        { role: 'resetZoom' },
        { role: 'zoomIn' },
        { role: 'zoomOut' },
        { type: 'separator' },
        { role: 'togglefullscreen' },
      ],
    },
    { label: 'Window', submenu: [{ role: 'minimize' }, { role: 'zoom' }, { type: 'separator' }, { role: 'front' }] },
  ]
  return Menu.buildFromTemplate(template)
}

const gotLock = app.requestSingleInstanceLock()
if (!gotLock) {
  app.quit()
} else {
  app.on('second-instance', (_event, argv) => {
    const link = argv.find(arg => arg.startsWith(`${PROTOCOL}://`))
    openWindow(link ? routeForDeepLink(link) : APP_ORIGIN)
  })

  // macOS delivers deep links through open-url, not argv.
  app.on('open-url', (event, url) => {
    event.preventDefault()
    app.whenReady().then(() => openWindow(routeForDeepLink(url)))
  })

  app.whenReady().then(() => {
    app.setAsDefaultProtocolClient(PROTOCOL)
    Menu.setApplicationMenu(buildMenu())
    openWindow()
    app.on('activate', () => {
      if (BrowserWindow.getAllWindows().length === 0) openWindow()
    })
  })

  app.on('window-all-closed', () => {
    if (process.platform !== 'darwin') app.quit()
  })
}
