import {
  afterEach,
  beforeEach,
  describe,
  expect,
  it,
  vi,
} from "vitest";

const mocks = vi.hoisted(() => ({
  initializeEnvironment: vi.fn(),
  createRoot: vi.fn(),
  render: vi.fn(),
  workerStart: vi.fn(),
  env: { useMocks: false },
}));

vi.mock("./lib/env", () => ({
  env: mocks.env,
  initializeEnvironment: mocks.initializeEnvironment,
}));

vi.mock("react-dom/client", () => ({
  createRoot: mocks.createRoot,
}));

vi.mock("./mocks/browser", () => ({
  worker: { start: mocks.workerStart },
}));

vi.mock("./App", () => ({
  App: () => null,
}));

beforeEach(() => {
  vi.resetModules();
  vi.resetAllMocks();

  mocks.env.useMocks = false;
  mocks.initializeEnvironment.mockResolvedValue(undefined);
  mocks.workerStart.mockResolvedValue(undefined);
  mocks.createRoot.mockReturnValue({
    render: mocks.render,
  });

  document.body.innerHTML = '<div id="root"></div>';

  vi.stubEnv("DEV", false);
});

afterEach(() => {
  vi.unstubAllEnvs();
  vi.restoreAllMocks();
  document.body.innerHTML = "";
});

describe("Application bootstrap", () => {
  it("initializes configuration and renders the app", async () => {
    await import("./main");

    await vi.waitFor(() => {
      expect(mocks.render).toHaveBeenCalledTimes(1);
    });

    expect(mocks.initializeEnvironment)
      .toHaveBeenCalledTimes(1);

    expect(mocks.createRoot).toHaveBeenCalledWith(
      document.getElementById("root"),
    );

    expect(mocks.workerStart).not.toHaveBeenCalled();
  });

  it("starts mock services in development", async () => {
    vi.stubEnv("DEV", true);
    mocks.env.useMocks = true;

    await import("./main");

    await vi.waitFor(() => {
      expect(mocks.render).toHaveBeenCalledTimes(1);
    });

    expect(mocks.workerStart).toHaveBeenCalledWith({
      onUnhandledRequest: "bypass",
    });
  });

  it("does not start mocks outside development", async () => {
    mocks.env.useMocks = true;

    await import("./main");

    await vi.waitFor(() => {
      expect(mocks.render).toHaveBeenCalledTimes(1);
    });

    expect(mocks.workerStart).not.toHaveBeenCalled();
  });

  it("does not start disabled development mocks", async () => {
    vi.stubEnv("DEV", true);

    await import("./main");

    await vi.waitFor(() => {
      expect(mocks.render).toHaveBeenCalledTimes(1);
    });

    expect(mocks.workerStart).not.toHaveBeenCalled();
  });

  it("displays a safe initialization failure", async () => {
    const logger = vi.spyOn(console, "error")
      .mockImplementation(() => {});

    mocks.initializeEnvironment.mockRejectedValue(
      new Error("Sensitive internal configuration error"),
    );

    await import("./main");

    const root = document.getElementById("root");

    await vi.waitFor(() => {
      expect(root?.getAttribute("role")).toBe("alert");
    });

    expect(root?.textContent).toContain(
      "NovaBank is temporarily unavailable",
    );

    expect(root?.textContent).not.toContain(
      "Sensitive internal configuration error",
    );

    expect(mocks.render).not.toHaveBeenCalled();

    expect(logger).toHaveBeenCalledWith(
      "Application initialization failed",
    );
  });

  it("fails safely when mock initialization fails", async () => {
    vi.stubEnv("DEV", true);
    mocks.env.useMocks = true;

    vi.spyOn(console, "error")
      .mockImplementation(() => {});

    mocks.workerStart.mockRejectedValue(
      new Error("Mock initialization failed"),
    );

    await import("./main");

    await vi.waitFor(() => {
      expect(
        document.getElementById("root")
          ?.getAttribute("role"),
      ).toBe("alert");
    });

    expect(mocks.render).not.toHaveBeenCalled();
  });
});
