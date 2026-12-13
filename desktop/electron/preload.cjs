"use strict";

const { contextBridge } = require("electron");

contextBridge.exposeInMainWorld("meddahDesktop", {
  shellKind: "electron",
  platform: process.platform,
});
