import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { env, initializeEnvironment } from "./lib/env";
import "./styles/global.css";

async function bootstrap() {
  const root = document.getElementById("root");

  if (!root) {
    throw new Error("Application root unavailable");
  }

  try {
    await initializeEnvironment();

    if (import.meta.env.DEV && env.useMocks) {
      const { worker } = await import("./mocks/browser");

      await worker.start({
        onUnhandledRequest: "bypass",
      });
    }

    const { App } = await import("./App");

    createRoot(root).render(
      <StrictMode>
        <App />
      </StrictMode>,
    );
  } catch {
    console.error("Application initialization failed");

    root.setAttribute("role", "alert");

    root.textContent =
      "NovaBank is temporarily unavailable. " +
      "Please contact support or try again later.";
  }
}

void bootstrap();
