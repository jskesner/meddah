"use strict";

const { contextBridge, ipcRenderer } = require("electron");

contextBridge.exposeInMainWorld("meddahDesktop", {
  shellKind: "electron",
  platform: process.platform,
  sidecar: {
    start: (options) => ipcRenderer.invoke("meddah:sidecar:start", options),
    stop: () => ipcRenderer.invoke("meddah:sidecar:stop"),
    status: () => ipcRenderer.invoke("meddah:sidecar:status"),
  },
  secrets: {
    set: (key, value) => ipcRenderer.invoke("meddah:secrets:set", key, value),
    get: (key) => ipcRenderer.invoke("meddah:secrets:get", key),
    delete: (key) => ipcRenderer.invoke("meddah:secrets:delete", key),
    list: () => ipcRenderer.invoke("meddah:secrets:list"),
  },
  pickDirectory: () => ipcRenderer.invoke("meddah:dialog:pickDir"),
  pickFile: (filters) => ipcRenderer.invoke("meddah:dialog:pickFile", filters),
  printToPDF: (options) => ipcRenderer.invoke("meddah:printToPDF", options),
  openCaptchaWindow: (url) => ipcRenderer.invoke("meddah:captcha:openWindow", url),
});
