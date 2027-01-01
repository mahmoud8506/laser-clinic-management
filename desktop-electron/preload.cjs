// The renderer gets read-only platform info and nothing else. No database token,
// no filesystem, no node APIs.
const { contextBridge } = require("electron");

contextBridge.exposeInMainWorld("candles", {
  platform: process.platform,
  versions: { electron: process.versions.electron, chrome: process.versions.chrome },
  isDesktop: true,
});
