// The only thing the shell tells the page: that it is running inside a
// frameless window and how much top inset the traffic lights need.
const { contextBridge } = require('electron')

contextBridge.exposeInMainWorld('__AF_SHELL__', {
  platform: process.platform,
  titleBarInset: process.platform === 'darwin' ? 28 : 0,
})
