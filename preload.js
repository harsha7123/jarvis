// Secure bridge between renderer and main process.
const { contextBridge, ipcRenderer } = require("electron");

contextBridge.exposeInMainWorld("copilot", {
  captureScreen: () => ipcRenderer.invoke("capture-screen"),
});