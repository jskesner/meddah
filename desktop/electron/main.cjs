"use strict";

const fs = require("node:fs");
const path = require("node:path");
const { app, BrowserWindow, dialog, ipcMain, safeStorage, session } = require("electron");
const { SidecarManager } = require("./sidecarManager.cjs");

const repoRoot = path.resolve(__dirname, "..", "..");
const sidecar = new SidecarManager(repoRoot);

const CSP_HEADER = [
  "default-src 'self'",
  "script-src 'self'",
  "style-src 'self' 'unsafe-inline'",
  "img-src 'self' data: blob:",
  "media-src 'self' data: blob:",
  "connect-src 'self' http://127.0.0.1:* http://localhost:* ws://127.0.0.1:* ws://localhost:* https: wss:",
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
  session.defaultSession.webRequest.onHeadersReceived((details, callback) => {
    const headers = { ...(details.responseHeaders || {}) };
    headers["Content-Security-Policy"] = [CSP_HEADER];
    callback({ responseHeaders: headers });
  });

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

  ipcMain.handle("meddah:secrets:set", (_event, key, value) => {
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

  ipcMain.handle("meddah:secrets:get", (_event, key) => {
    requireSafeStorage();
    const cleanKey = String(key || "").trim();
    const mapObj = readSecretsMap();
    if (!Object.prototype.hasOwnProperty.call(mapObj, cleanKey)) {
      return null;
    }
    const buf = Buffer.from(String(mapObj[cleanKey]), "base64");
    return safeStorage.decryptString(buf);
  });

  ipcMain.handle("meddah:secrets:delete", (_event, key) => {
    const cleanKey = String(key || "").trim();
    const mapObj = readSecretsMap();
    if (!Object.prototype.hasOwnProperty.call(mapObj, cleanKey)) {
      return false;
    }
    delete mapObj[cleanKey];
    writeSecretsMap(mapObj);
    return true;
  });

  ipcMain.handle("meddah:secrets:list", () => {
    const mapObj = readSecretsMap();
    return Object.keys(mapObj).sort();
  });

  ipcMain.handle("meddah:printToPDF", async (event, options) => {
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

  ipcMain.handle("meddah:captcha:openWindow", async (_event, targetUrl) => {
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

    return new Promise((resolve) => {
      let lastHtml = "";
      let lastUrl = parsed.toString();
      const child = new BrowserWindow({
        width: 1024,
        height: 760,
        title: "Verify Page & Close Window When Ready",
        webPreferences: {
          contextIsolation: true,
          nodeIntegration: false,
          sandbox: true,
        },
      });
      child.webContents.on("did-finish-load", () => {
        lastUrl = child.webContents.getURL() || lastUrl;
        void child.webContents
          .executeJavaScript("document.documentElement.outerHTML", true)
          .then((html) => {
            if (typeof html === "string") {
              lastHtml = html;
            }
          })
          .catch(() => undefined);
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

app.on("before-quit", () => {
  void sidecar.stop();
});

app.on("window-all-closed", () => {
  if (process.platform !== "darwin") {
    app.quit();
  }
});
