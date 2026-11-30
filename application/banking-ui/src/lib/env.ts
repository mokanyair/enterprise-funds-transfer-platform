import {
  loadRuntimeConfig,
  type RuntimeConfig,
} from "./runtime-config";

interface AppEnvironment {
  apiUrl: string;
  authMode: "keycloak" | "dev";
  useMocks: boolean;
  keycloak: {
    url: string;
    realm: string;
    clientId: string;
  };
}

let configuration: AppEnvironment | undefined;

function developmentConfig(): AppEnvironment {
  return {
    apiUrl:
      import.meta.env.VITE_API_URL ||
      "http://localhost:8080/api/v1",

    authMode:
      import.meta.env.VITE_AUTH_MODE === "keycloak"
        ? "keycloak"
        : "dev",

    useMocks:
      import.meta.env.VITE_USE_MOCKS === "true",

    keycloak: {
      url: import.meta.env.VITE_KEYCLOAK_URL || "",
      realm: import.meta.env.VITE_KEYCLOAK_REALM || "",
      clientId: import.meta.env.VITE_KEYCLOAK_CLIENT_ID || "",
    },
  };
}

if (import.meta.env.DEV || import.meta.env.MODE === "test") {
  configuration = developmentConfig();
}

export async function initializeEnvironment(): Promise<void> {
  if (configuration) {
    return;
  }

  const runtime: RuntimeConfig = await loadRuntimeConfig();

  configuration = runtime;
}

function current(): AppEnvironment {
  if (!configuration) {
    throw new Error("Application configuration not initialized");
  }

  return configuration;
}

export const env = {
  get apiUrl() {
    return current().apiUrl;
  },

  get authMode() {
    return current().authMode;
  },

  get useMocks() {
    return current().useMocks;
  },

  get keycloak() {
    return current().keycloak;
  },
} as const;
