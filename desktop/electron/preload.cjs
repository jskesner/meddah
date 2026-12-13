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
  pickDirectory: () => ipcRenderer.invoke("meddah:dialog:pickDir"),
  pickFile: (filters) => ipcRenderer.invoke("meddah:dialog:pickFile", filters),
});
