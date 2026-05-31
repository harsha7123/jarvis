// Electron main process
// Creates an always-on-top side panel, captures the screen on demand.
const { app, BrowserWindow, ipcMain, desktopCapturer, screen } = require("electron");
const path = require("path");

let win;

function createWindow() {
  const { width } = screen.getPrimaryDisplay().workAreaSize;
  win = new BrowserWindow({
    width: 380,
    height: 640,
    x: width - 400,        // dock to right edge
    y: 60,
    alwaysOnTop: true,
    frame: true,
    title: "Meeting Copilot",
    webPreferences: {
      preload: path.join(__dirname, "preload.js"),
      contextIsolation: true,
      nodeIntegration: false,
    },
  });
  win.loadFile(path.join(__dirname, "renderer", "index.html"));
}

// Capture the primary screen and return a PNG data URL.
ipcMain.handle("capture-screen", async () => {
  const sources = await desktopCapturer.getSources({
    types: ["screen"],
    thumbnailSize: { width: 1280, height: 720 },  // downscale = fewer tokens
  });
  if (!sources.length) return null;
  return sources[0].thumbnail.toDataURL();
});

app.whenReady().then(createWindow);
app.on("window-all-closed", () => app.quit());