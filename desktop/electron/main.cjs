"use strict";

const path = require("node:path");
const { app, BrowserWindow, dialog, ipcMain } = require("electron");
const { SidecarManager } = require("./sidecarManager.cjs");

const repoRoot = path.resolve(__dirname, "..", "..");
const sidecar = new SidecarManager(repoRoot);

function createMainWindow() {
  const win = new BrowserWindow({
    width: 1440,
    height: 920,
    minWidth: 960,
    minHeight: 640,
    title: "Meddah — Universal Story Engine",
    webPreferences: {
      preload: path.join(__dirname, "preload.cjs"),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
    },
  });

  const devUrl = process.env.MEDDAH_DESKTOP_DEV_URL;
  if (devUrl) {
    win.loadURL(devUrl);
  } else {
    win.loadFile(path.join(__dirname, "..", "dist", "index.html"));
  }
  return win;
}

app.whenReady().then(() => {
  ipcMain.handle("meddah:sidecar:start", (_event, options) => sidecar.start(options));
  ipcMain.handle("meddah:sidecar:stop", () => sidecar.stop());
  ipcMain.handle("meddah:sidecar:status", () => sidecar.status());
  ipcMain.handle("meddah:dialog:pickDir", async (event) => {
    const owner = BrowserWindow.fromWebContents(event.sender) || undefined;
    const res = await dialog.showOpenDialog(owner, {
      properties: ["openDirectory", "createDirectory"],
    });
    return res.canceled || res.filePaths.length === 0 ? null : res.filePaths[0];
  });
  ipcMain.handle("meddah:dialog:pickFile", async (event, filters) => {
    const owner = BrowserWindow.fromWebContents(event.sender) || undefined;
    const res = await dialog.showOpenDialog(owner, {
      properties: ["openFile"],
      filters: Array.isArray(filters) ? filters : undefined,
    });
    return res.canceled || res.filePaths.length === 0 ? null : res.filePaths[0];
  });

  createMainWindow();
  app.on("activate", () => {
    if (BrowserWindow.getAllWindows().length === 0) {
      createMainWindow();
    }
  });
});

app.on("before-quit", () => {
  void sidecar.stop();
});

app.on("window-all-closed", () => {
  if (process.platform !== "darwin") {
    app.quit();
  }
});
