/// <reference types="vite/client" />

import type { HealthDesktopApi } from "../../shared/contracts";

declare global {
  interface Window {
    healthDesktop: HealthDesktopApi;
  }
}

export {};
