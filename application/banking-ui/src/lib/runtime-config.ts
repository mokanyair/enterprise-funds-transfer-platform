export interface RuntimeConfig {
  environment: "test" | "uat" | "prod";
  apiUrl: string;
  authMode: "keycloak";
  useMocks: false;
  keycloak: {
    url: string;
    realm: string;
    clientId: string;
  };
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" &&
    value !== null &&
    !Array.isArray(value);
}

export function validateRuntimeConfig(
  value: unknown,
): RuntimeConfig {
  if (!isRecord(value)) {
    throw new Error("Invalid runtime configuration");
  }

  const environment = value.environment;

  if (
    environment !== "test" &&
    environment !== "uat" &&
    environment !== "prod"
  ) {
    throw new Error("Invalid deployment environment");
  }

  if (value.apiUrl !== "/api/v1") {
    throw new Error("Invalid API configuration");
  }

  if (value.authMode !== "keycloak") {
    throw new Error("Keycloak authentication is required");
  }

  if (value.useMocks !== false) {
    throw new Error("Mock services are prohibited");
  }

  const keycloak = value.keycloak;

  if (
    !isRecord(keycloak) ||
    typeof keycloak.url !== "string" ||
    keycloak.realm !== `bank-${environment}` ||
    keycloak.clientId !== "banking-web"
  ) {
    throw new Error("Invalid Keycloak configuration");
  }

  const url = new URL(keycloak.url);

  if (
    !["http:", "https:"].includes(url.protocol) ||
    url.username ||
    url.password ||
    url.search ||
    url.hash ||
    url.pathname !== "/"
  ) {
    throw new Error("Invalid Keycloak URL");
  }

  if (environment === "prod" && url.protocol !== "https:") {
    throw new Error("Production requires HTTPS");
  }

  return {
    environment,
    apiUrl: "/api/v1",
    authMode: "keycloak",
    useMocks: false,
    keycloak: {
      url: keycloak.url,
      realm: keycloak.realm,
      clientId: keycloak.clientId,
    },
  };
}

export async function loadRuntimeConfig(): Promise<RuntimeConfig> {
  const controller = new AbortController();

  const timeout = setTimeout(
    () => controller.abort(),
    10000,
  );

  try {
    const response = await fetch("/runtime-config.json", {
      cache: "no-store",
      credentials: "same-origin",
      redirect: "error",
      signal: controller.signal,
    });

    if (!response.ok) {
      throw new Error("Runtime configuration unavailable");
    }

    const contentType = response.headers.get("content-type");

    if (!contentType?.toLowerCase().includes("application/json")) {
      throw new Error("Invalid configuration content type");
    }

    return validateRuntimeConfig(await response.json());
  } finally {
    clearTimeout(timeout);
  }
}
