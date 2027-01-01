// Electron shell for the Windows desktop app. It loads the same bundle as the web
// build — no business logic lives here.
const { app, BrowserWindow, shell } = require("electron");
const path = require("node:path");
const fs = require("node:fs");

// Remember the window size and position between launches.
const stateFile = () => path.join(app.getPath("userData"), "window-state.json");
function readState() {
  try { return JSON.parse(fs.readFileSync(stateFile(), "utf8")); } catch { return {}; }
}
function saveState(win) {
  if (win.isMinimized() || win.isFullScreen()) return;
  const b = win.getBounds();
  try { fs.writeFileSync(stateFile(), JSON.stringify(b)); } catch {}
}

const isDev = !app.isPackaged;


// wa.me/<رقم>?text=...  →  web.whatsapp.com/send?phone=<رقم>&text=...
function toWhatsAppWeb(rawUrl) {
  try {
    const u = new URL(rawUrl);
    if (/^(web\.)?whatsapp\.com$/i.test(u.hostname)) return u.toString();
    if (/^(www\.)?wa\.me$/i.test(u.hostname)) {
      const num = u.pathname.replace(/[^0-9]/g, "");
      if (!num) return "https://web.whatsapp.com/";
      const text = u.searchParams.get("text") || "";
      return "https://web.whatsapp.com/send?phone=" + num +
        (text ? "&text=" + encodeURIComponent(text) : "");
    }
    return "";
  } catch (e) {
    return "";
  }
}

function createWindow() {
  const saved = readState();
  const win = new BrowserWindow({
    width: saved.width ?? 1440,
    height: saved.height ?? 900,
    x: saved.x,
    y: saved.y,
    minWidth: 1024,
    minHeight: 700,
    backgroundColor: "#FAF7F2",
    title: "Candles Appointment",
    icon: path.join(__dirname, "..", "assets", "icon.png"),
    show: false,
    autoHideMenuBar: true,
    webPreferences: {
      preload: path.join(__dirname, "preload.cjs"),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
    },
  });

  win.once("ready-to-show", () => win.show());
  win.on("close", () => saveState(win));
  win.loadFile(path.join(__dirname, "..", "dist", "index.html"));

  // روابط واتساب تفتح جوه البرنامج في نافذة داخلية (واتساب ويب) برسالة جاهزة،
  // وباقي الروابط الخارجية تفتح في المتصفح الافتراضي زي الأول.
  win.webContents.setWindowOpenHandler(({ url }) => {
    const waUrl = toWhatsAppWeb(url);
    if (waUrl) {
      const waWin = new BrowserWindow({
        width: 1100,
        height: 820,
        title: "واتساب",
        backgroundColor: "#111B21",
        autoHideMenuBar: true,
        webPreferences: {
          contextIsolation: true,
          nodeIntegration: false,
          sandbox: true,
        },
      });
      waWin.loadURL(waUrl);
      return { action: "deny" };
    }
    shell.openExternal(url);
    return { action: "deny" };
  });
}

app.whenReady().then(() => {
  createWindow();
  app.on("activate", () => {
    if (BrowserWindow.getAllWindows().length === 0) createWindow();
  });
});

app.on("window-all-closed", () => {
  if (process.platform !== "darwin") app.quit();
});

if (isDev) {
  app.setAppUserModelId("com.candlesclinic.system");
}
