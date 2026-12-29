import { tmpdir } from "node:os";
import { join } from "node:path";
import { defineConfig } from "@playwright/test";

const port = 8765;
export const folder = join(tmpdir(), "clipper-teste-da-tela");
export default defineConfig({
  testDir: "tests",
  timeout: process.env.CI ? 300_000 : 90_000, // A máquina do GitHub é mais lenta.
  expect: { timeout: 40_000 },
  workers: 1,
  // O Edge já vem no Windows: nada de navegador para baixar.
  use: { actionTimeout: 15_000, channel: "msedge", baseURL: `http://127.0.0.1:${port}`, screenshot: "only-on-failure" },
  webServer: {
    command: `..\\backend\\.venv\\Scripts\\python.exe -X utf8 ..\\backend\\tests\\fake_server.py ${port} "${folder}"`,
    env: { PYTHONPATH: "..\\backend" },
    url: `http://127.0.0.1:${port}/api/health`,
    reuseExistingServer: false,
  },
});
