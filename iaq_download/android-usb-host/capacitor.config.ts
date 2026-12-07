import type { CapacitorConfig } from "@capacitor/cli";

const config: CapacitorConfig = {
  appId: "work.ckck.iaq.usbhost",
  appName: "IAQ USB Host",
  webDir: "dist",
  android: {
    allowMixedContent: false,
  },
  server: {
    androidScheme: "https",
  },
};

export default config;
