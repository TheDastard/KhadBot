// apps/web/e2e/support/sessions.ts
//
// A test user's session, without a Warcraft Logs login: `main.py test-session --storage-state` (through
// scripts/dev/dev.py, for the dev loop's environment) writes a Playwright storage-state file holding a new session
// cookie for `e2e-<user>`, with read access to `reports`. Each call starts another session for that user, as signing
// in on another device would. Global setup makes the shared users' sessions; a test that ends every session of a user
// makes its own user.

import { execFileSync } from "node:child_process";

import { REPO_ROOT } from "./env";

export function startSession(user: string, file: string, reports: readonly string[], hours = 6): void {
  execFileSync(
    "uv",
    [
      "run",
      "python",
      "scripts/dev/dev.py",
      "session",
      "--user",
      `e2e-${user}`,
      "--reports",
      ...reports,
      "--hours",
      String(hours),
      "--storage-state",
      file,
      "--quiet",
    ],
    { cwd: REPO_ROOT, stdio: ["ignore", "ignore", "inherit"], shell: process.platform === "win32" },
  );
}
