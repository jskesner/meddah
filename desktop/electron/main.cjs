"use strict";

const fs = require("node:fs");
const path = require("node:path");
const { app, BrowserWindow, dialog, ipcMain, safeStorage, session } = require("electron");
const { SidecarManager } = require("./sidecarManager.cjs");

const runtimeRoot = app.isPackaged ? process.resourcesPath : path.resolve(__dirname, "..", "..");
const defaultDataDir = app.isPackaged
  ? path.join(app.getPath("userData"), "data")
  : path.join(runtimeRoot, "data");
const webClientDir = path.join(__dirname, "..", "dist");
const sidecar = new SidecarManager(runtimeRoot, {
  defaultDataDir,
  webClientDir,
  isPackaged: app.isPackaged,
});
let mainWindow = null;
let isQuitting = false;

const CSP_HEADER = [
  "default-src 'self'",
  "script-src 'self'",
  "style-src 'self' 'unsafe-inline'",
  "img-src 'self' data: blob:",
  "media-src 'self' data: blob:",
  "connect-src 'self' http: https: ws: wss:",
].join("; ");

function secretsFilePath() {
  return path.join(app.getPath("userData"), "meddah-secrets.json");
}

function readSecretsMap() {
  const filePath = secretsFilePath();
  if (!fs.existsSync(filePath)) {
    return {};
  }
  const raw = fs.readFileSync(filePath, "utf-8");
  const parsed = JSON.parse(raw);
  return parsed && typeof parsed === "object" ? parsed : {};
}

function writeSecretsMap(mapObj) {
  const filePath = secretsFilePath();
  fs.mkdirSync(path.dirname(filePath), { recursive: true });
  fs.writeFileSync(filePath, JSON.stringify(mapObj, null, 2), { encoding: "utf-8", mode: 0o600 });
  try {
    fs.chmodSync(filePath, 0o600);
  } catch {
    // Non-POSIX filesystems ignore chmod.
  }
}

function requireSafeStorage() {
  if (!safeStorage || !safeStorage.isEncryptionAvailable()) {
    throw new Error("OS keychain encryption (Electron safeStorage) is unavailable on this host.");
  }
}

function isBlockedSsrfHost(rawHostname) {
  const host = String(rawHostname || "")
    .trim()
    .toLowerCase()
    .replace(/^\[|\]$/g, "");
  if (!host) return true;
  if (
    host === "localhost" ||
    host.endsWith(".localhost") ||
    host.endsWith(".local") ||
    host === "0.0.0.0" ||
    host === "::" ||
    host === "::1" ||
    host.startsWith("fe80:") ||
    host.startsWith("fc") ||
    host.startsWith("fd") ||
    /^0x[0-9a-f]+$/i.test(host) ||
    /^\d+$/.test(host)
  ) {
    return true;
  }
  const v4 = /^(\d{1,3})\.(\d{1,3})\.(\d{1,3})\.(\d{1,3})$/.exec(host);
  if (v4) {
    const [a, b] = [Number(v4[1]), Number(v4[2])];
    if (
      a === 0 ||
      a === 10 ||
      a === 127 ||
      (a === 169 && b === 254) ||
      (a === 172 && b >= 16 && b <= 31) ||
      (a === 192 && b === 168)
    ) {
      return true;
    }
  }
  return false;
}

function assertMainWindowSender(event) {
  if (
    !mainWindow ||
    mainWindow.isDestroyed() ||
    !event ||
    event.sender !== mainWindow.webContents
  ) {
    throw new Error("Unauthorized IPC sender frame.");
  }
}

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
  win.webContents.setWindowOpenHandler(() => ({ action: "deny" }));
  win.webContents.on("will-navigate", (event, targetUrl) => {
    const devUrl = process.env.MEDDAH_DESKTOP_DEV_URL;
    let allowed = false;
    try {
      const parsed = new URL(targetUrl);
      if (parsed.protocol === "file:") {
        allowed = true;
      } else if (devUrl && parsed.origin === new URL(devUrl).origin) {
        allowed = true;
      }
    } catch {
      allowed = false;
    }
    if (!allowed) {
      event.preventDefault();
    }
  });
  mainWindow = win;
  win.on("closed", () => {
    if (mainWindow === win) {
      mainWindow = null;
    }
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
  session.defaultSession.webRequest.onHeadersReceived((details, callback) => {
    const isMainWin =
      mainWindow && !mainWindow.isDestroyed() && details.webContentsId === mainWindow.webContents.id;
    if (!isMainWin || process.env.MEDDAH_DESKTOP_DEV_URL) {
      callback({ responseHeaders: details.responseHeaders });
      return;
    }
    const headers = { ...(details.responseHeaders || {}) };
    headers["Content-Security-Policy"] = [CSP_HEADER];
    callback({ responseHeaders: headers });
  });

  ipcMain.handle("meddah:sidecar:start", (event, options) => {
    assertMainWindowSender(event);
    return sidecar.start(options);
  });
  ipcMain.handle("meddah:sidecar:stop", (event) => {
    assertMainWindowSender(event);
    return sidecar.stop();
  });
  ipcMain.handle("meddah:sidecar:status", (event) => {
    assertMainWindowSender(event);
    return sidecar.status();
  });

  ipcMain.handle("meddah:dialog:pickDir", async (event) => {
    assertMainWindowSender(event);
    const owner = BrowserWindow.fromWebContents(event.sender) || undefined;
    const res = await dialog.showOpenDialog(owner, {
      properties: ["openDirectory", "createDirectory"],
    });
    return res.canceled || res.filePaths.length === 0 ? null : res.filePaths[0];
  });

  ipcMain.handle("meddah:dialog:pickFile", async (event, filters) => {
    assertMainWindowSender(event);
    const owner = BrowserWindow.fromWebContents(event.sender) || undefined;
    const res = await dialog.showOpenDialog(owner, {
      properties: ["openFile"],
      filters: Array.isArray(filters) ? filters : undefined,
    });
    return res.canceled || res.filePaths.length === 0 ? null : res.filePaths[0];
  });

  ipcMain.handle("meddah:secrets:set", (event, key, value) => {
    assertMainWindowSender(event);
    requireSafeStorage();
    const cleanKey = String(key || "").trim();
    if (!cleanKey) {
      throw new Error("Secret key must not be empty.");
    }
    const encrypted = safeStorage.encryptString(String(value ?? "")).toString("base64");
    const mapObj = readSecretsMap();
    mapObj[cleanKey] = encrypted;
    writeSecretsMap(mapObj);
    return { key: cleanKey, stored: true };
  });

  ipcMain.handle("meddah:secrets:get", (event, key) => {
    assertMainWindowSender(event);
    requireSafeStorage();
    const cleanKey = String(key || "").trim();
    const mapObj = readSecretsMap();
    if (!Object.prototype.hasOwnProperty.call(mapObj, cleanKey)) {
      return null;
    }
    const buf = Buffer.from(String(mapObj[cleanKey]), "base64");
    return safeStorage.decryptString(buf);
  });

  ipcMain.handle("meddah:secrets:delete", (event, key) => {
    assertMainWindowSender(event);
    const cleanKey = String(key || "").trim();
    const mapObj = readSecretsMap();
    if (!Object.prototype.hasOwnProperty.call(mapObj, cleanKey)) {
      return false;
    }
    delete mapObj[cleanKey];
    writeSecretsMap(mapObj);
    return true;
  });

  ipcMain.handle("meddah:secrets:list", (event) => {
    assertMainWindowSender(event);
    const mapObj = readSecretsMap();
    return Object.keys(mapObj).sort();
  });

  ipcMain.handle("meddah:printToPDF", async (event, options) => {
    assertMainWindowSender(event);
    const owner = BrowserWindow.fromWebContents(event.sender);
    if (!owner) {
      throw new Error("No active BrowserWindow available for PDF export.");
    }
    const pdfBuf = await owner.webContents.printToPDF({ printBackground: true });
    if (options && options.returnBase64) {
      return { saved: false, base64: pdfBuf.toString("base64") };
    }
    const defaultName =
      options && typeof options.defaultFilename === "string"
        ? options.defaultFilename
        : "meddah-export.pdf";
    const res = await dialog.showSaveDialog(owner, {
      defaultPath: defaultName,
      filters: [{ name: "PDF Documents", extensions: ["pdf"] }],
    });
    if (res.canceled || !res.filePath) {
      return { saved: false, path: null };
    }
    fs.writeFileSync(res.filePath, pdfBuf);
    return { saved: true, path: res.filePath };
  });

  ipcMain.handle("meddah:captcha:openWindow", async (event, targetUrl) => {
    assertMainWindowSender(event);
    const rawUrl = String(targetUrl || "").trim();
    let parsed;
    try {
      parsed = new URL(rawUrl);
    } catch {
      throw new Error("Invalid verification URL.");
    }
    if (parsed.protocol !== "https:") {
      throw new Error("Verification window only permits https:// URLs.");
    }
    if (isBlockedSsrfHost(parsed.hostname)) {
      throw new Error("Verification window blocks loopback, private, and link-local hosts.");
    }

    return new Promise((resolve) => {
      let lastHtml = "";
      let lastUrl = parsed.toString();
      let closingCaptured = false;
      const child = new BrowserWindow({
        width: 1024,
        height: 760,
        title: "Verify Page & Close Window When Ready",
        webPreferences: {
          partition: "temp:meddah-captcha",
          contextIsolation: true,
          nodeIntegration: false,
          sandbox: true,
        },
      });
      const capturePage = async () => {
        if (child.isDestroyed()) return;
        lastUrl = child.webContents.getURL() || lastUrl;
        try {
          const html = await Promise.race([
            child.webContents.executeJavaScript("document.documentElement.outerHTML", true),
            new Promise((r) => setTimeout(() => r(null), 1500)),
          ]);
          if (typeof html === "string") {
            lastHtml = html;
          }
        } catch {
          // Ignore transient script capture failures during navigation or close.
        }
      };
      child.webContents.on("did-finish-load", () => {
        void capturePage();
      });
      child.on("close", (event) => {
        if (closingCaptured) return;
        closingCaptured = true;
        event.preventDefault();
        void capturePage().finally(() => {
          if (!child.isDestroyed()) {
            child.destroy();
          }
        });
      });
      child.on("closed", () => {
        resolve({ html: lastHtml, url: lastUrl });
      });
      void child.loadURL(parsed.toString());
    });
  });

  createMainWindow();
  app.on("activate", () => {
    if (BrowserWindow.getAllWindows().length === 0) {
      createMainWindow();
    }
  });
});

app.on("before-quit", (event) => {
  if (isQuitting) return;
  event.preventDefault();
  isQuitting = true;
  void sidecar
    .stop()
    .catch(() => undefined)
    .finally(() => {
      app.quit();
    });
});

app.on("window-all-closed", () => {
  if (process.platform !== "darwin") {
    app.quit();
  }
});
