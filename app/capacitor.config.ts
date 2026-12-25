import type { CapacitorConfig } from "@capacitor/cli";

const config: CapacitorConfig = {
  appId: "ie.cybercorvus.cryptoniansignal", // never change this, or updates stop installing
  appName: "CryptonianSignal",
  webDir: "dist",
  android: { path: "../android" },
};

export default config;
