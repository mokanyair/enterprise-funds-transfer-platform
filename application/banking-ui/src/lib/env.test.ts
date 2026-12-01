import {
  afterEach,
  beforeEach,
  describe,
  expect,
  it,
  vi,
} from "vitest";

const runtime = {
  environment: "test",
  apiUrl: "/api/v1",
  authMode: "keycloak",
  useMocks: false,
  keycloak: {
    url: "http://auth.eftbank.internal:8180",
    realm: "bank-test",
    clientId: "banking-web",
  },
};

const loadRuntimeConfig = vi.hoisted(() => vi.fn());

vi.mock("./runtime-config", () => ({
  loadRuntimeConfig,
}));

beforeEach(() => {
  vi.resetModules();
});

afterEach(() => {
  vi.unstubAllEnvs();
  vi.resetModules();
  vi.resetAllMocks();
});

function developmentMode() {
  vi.stubEnv("DEV", true);
  vi.stubEnv("MODE", "development");
}

function productionMode() {
  vi.stubEnv("DEV", false);
  vi.stubEnv("MODE", "production");
}

describe("Application environment", () => {
  it("uses development defaults", async () => {
    developmentMode();

    vi.stubEnv("VITE_API_URL", undefined);
    vi.stubEnv("VITE_AUTH_MODE", "dev");
    vi.stubEnv("VITE_USE_MOCKS", "false");
    vi.stubEnv("VITE_KEYCLOAK_URL", "");
    vi.stubEnv("VITE_KEYCLOAK_REALM", "");
    vi.stubEnv("VITE_KEYCLOAK_CLIENT_ID", "");

    const { env, initializeEnvironment } =
      await import("./env");

    expect(env.apiUrl).toBe(
      "http://localhost:8080/api/v1",
    );

    expect(env.authMode).toBe("dev");
    expect(env.useMocks).toBe(false);

    expect(env.keycloak).toEqual({
      url: "",
      realm: "",
      clientId: "",
    });

    await initializeEnvironment();

    expect(loadRuntimeConfig).not.toHaveBeenCalled();
  });

  it("uses explicit development settings", async () => {
    developmentMode();

    vi.stubEnv("VITE_API_URL", "/api/v1");
    vi.stubEnv("VITE_AUTH_MODE", "keycloak");
    vi.stubEnv("VITE_USE_MOCKS", "true");
    vi.stubEnv("VITE_KEYCLOAK_URL", "http://auth.example");
    vi.stubEnv("VITE_KEYCLOAK_REALM", "bank-dev");
    vi.stubEnv("VITE_KEYCLOAK_CLIENT_ID", "banking-web");

    const { env } = await import("./env");

    expect(env.apiUrl).toBe("/api/v1");
    expect(env.authMode).toBe("keycloak");
    expect(env.useMocks).toBe(true);

    expect(env.keycloak).toEqual({
      url: "http://auth.example",
      realm: "bank-dev",
      clientId: "banking-web",
    });
  });

  it("supports the test environment", async () => {
    vi.stubEnv("DEV", false);
    vi.stubEnv("MODE", "test");

    const { initializeEnvironment } =
      await import("./env");

    await initializeEnvironment();

    expect(loadRuntimeConfig).not.toHaveBeenCalled();
  });

  it("rejects access before initialization", async () => {
    productionMode();

    const { env } = await import("./env");

    expect(() => env.apiUrl).toThrow(
      "Application configuration not initialized",
    );

    expect(() => env.authMode).toThrow();
    expect(() => env.useMocks).toThrow();
    expect(() => env.keycloak).toThrow();
  });

  it("loads runtime configuration only once", async () => {
    productionMode();

    loadRuntimeConfig.mockResolvedValue(runtime);

    const { env, initializeEnvironment } =
      await import("./env");

    await initializeEnvironment();
    await initializeEnvironment();

    expect(loadRuntimeConfig).toHaveBeenCalledTimes(1);
    expect(env.apiUrl).toBe(runtime.apiUrl);
    expect(env.authMode).toBe(runtime.authMode);
    expect(env.useMocks).toBe(false);
    expect(env.keycloak).toEqual(runtime.keycloak);
  });

  it("fails closed and permits initialization retry", async () => {
    productionMode();

    loadRuntimeConfig
      .mockRejectedValueOnce(new Error("Unavailable"))
      .mockResolvedValueOnce(runtime);

    const { env, initializeEnvironment } =
      await import("./env");

    await expect(initializeEnvironment())
      .rejects.toThrow("Unavailable");

    expect(() => env.apiUrl).toThrow();

    await initializeEnvironment();

    expect(env.apiUrl).toBe("/api/v1");
    expect(loadRuntimeConfig).toHaveBeenCalledTimes(2);
  });
});
