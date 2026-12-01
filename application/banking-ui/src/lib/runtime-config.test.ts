import { describe, expect, it, vi, afterEach } from "vitest";
import {
  validateRuntimeConfig,
  loadRuntimeConfig,
} from "./runtime-config";

function config(environment = "test") {
  return {
    environment,
    apiUrl: "/api/v1",
    authMode: "keycloak",
    useMocks: false,
    keycloak: {
      url: "http://auth.eftbank.internal:8180",
      realm: `bank-${environment}`,
      clientId: "banking-web",
    },
  };
}

describe("Runtime configuration validation", () => {
  it.each(["test", "uat"])(
    "accepts valid %s configuration",
    (environment) => {
      expect(
        validateRuntimeConfig(config(environment)),
      ).toEqual(config(environment));
    },
  );

  it("rejects missing configuration", () => {
    expect(() => validateRuntimeConfig(null)).toThrow();
  });

  it("rejects incomplete configuration", () => {
    expect(() => validateRuntimeConfig({})).toThrow();
  });

  it("rejects unknown environments", () => {
    expect(() =>
      validateRuntimeConfig(config("unknown")),
    ).toThrow();
  });

  it("rejects development authentication", () => {
    expect(() =>
      validateRuntimeConfig({
        ...config(),
        authMode: "dev",
      }),
    ).toThrow();
  });

  it("rejects mock services", () => {
    expect(() =>
      validateRuntimeConfig({
        ...config(),
        useMocks: true,
      }),
    ).toThrow();
  });

  it("rejects external API endpoints", () => {
    expect(() =>
      validateRuntimeConfig({
        ...config(),
        apiUrl: "https://external.example/api/v1",
      }),
    ).toThrow();
  });

  it("rejects mismatched Keycloak realms", () => {
    const value = config("uat");
    value.keycloak.realm = "bank-test";

    expect(() => validateRuntimeConfig(value)).toThrow();
  });

  it("rejects incorrect Keycloak clients", () => {
    const value = config();
    value.keycloak.clientId = "unknown-client";

    expect(() => validateRuntimeConfig(value)).toThrow();
  });

  it.each([
    "ftp://auth.example",
    "http://user:password@auth.example",
    "http://auth.example/path",
    "http://auth.example?token=value",
    "http://auth.example#fragment",
    "not-a-url",
  ])("rejects invalid Keycloak URL: %s", (url) => {
    const value = config();
    value.keycloak.url = url;

    expect(() => validateRuntimeConfig(value)).toThrow();
  });

  it("rejects HTTP in production", () => {
    expect(() =>
      validateRuntimeConfig(config("prod")),
    ).toThrow();
  });

  it("accepts HTTPS in production", () => {
    const value = config("prod");
    value.keycloak.url = "https://auth.example";

    expect(validateRuntimeConfig(value)).toEqual(value);
  });
});

describe("Runtime configuration loading", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("loads valid runtime configuration", async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(JSON.stringify(config()), {
        status: 200,
        headers: {
          "content-type": "application/json",
        },
      }),
    );

    vi.stubGlobal("fetch", fetchMock);

    await expect(loadRuntimeConfig()).resolves.toEqual(
      config(),
    );

    expect(fetchMock).toHaveBeenCalledWith(
      "/runtime-config.json",
      expect.objectContaining({
        cache: "no-store",
        credentials: "same-origin",
        redirect: "error",
      }),
    );
  });

  it.each([404, 403, 500, 503])(
    "rejects HTTP %s",
    async (status) => {
      vi.stubGlobal(
        "fetch",
        vi.fn().mockResolvedValue(
          new Response("", { status }),
        ),
      );

      await expect(loadRuntimeConfig()).rejects.toThrow();
    },
  );

  it("rejects HTML instead of JSON", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(
        new Response("<html></html>", {
          headers: {
            "content-type": "text/html",
          },
        }),
      ),
    );

    await expect(loadRuntimeConfig()).rejects.toThrow();
  });

  it("rejects malformed JSON", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(
        new Response("{invalid", {
          headers: {
            "content-type": "application/json",
          },
        }),
      ),
    );

    await expect(loadRuntimeConfig()).rejects.toThrow();
  });

  it("rejects network failures", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockRejectedValue(
        new Error("Network unavailable"),
      ),
    );

    await expect(loadRuntimeConfig()).rejects.toThrow();
  });
});

describe("Runtime configuration timeout", () => {
  it("aborts an unresponsive configuration request", async () => {
    vi.useFakeTimers();

    try {
      vi.stubGlobal(
        "fetch",
        vi.fn(
          (_url: string, options: RequestInit) =>
            new Promise<Response>((_resolve, reject) => {
              options.signal?.addEventListener(
                "abort",
                () => reject(new Error("Request aborted")),
                { once: true },
              );
            }),
        ),
      );

      const assertion = expect(loadRuntimeConfig())
        .rejects.toThrow("Request aborted");

      await vi.advanceTimersByTimeAsync(10000);
      await assertion;
    } finally {
      vi.useRealTimers();
      vi.unstubAllGlobals();
    }
  });
});
