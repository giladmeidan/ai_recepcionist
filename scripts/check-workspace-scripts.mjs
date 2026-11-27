// Fails if a pnpm workspace package lacks a `typecheck` or `test` script. `pnpm -r run <script>`
// silently skips packages without it, so a new package could dodge tsc or vitest and stay green.
import { execFileSync } from "node:child_process";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import process from "node:process";

const REQUIRED = ["typecheck", "test"];

const listing = JSON.parse(
  execFileSync("pnpm", ["-r", "list", "--depth", "-1", "--json"], { encoding: "utf8" }),
);

const problems = [];
for (const pkg of listing) {
  // `pnpm -r run` does not run the workspace root, so the root is not required to have them.
  if (pkg.path === process.cwd()) continue;
  const manifest = JSON.parse(readFileSync(join(pkg.path, "package.json"), "utf8"));
  const scripts = manifest.scripts ?? {};
  for (const name of REQUIRED) {
    if (!(name in scripts)) {
      problems.push(`${pkg.name ?? pkg.path}: missing "${name}" script (${pkg.path})`);
    }
  }
}

if (problems.length > 0) {
  process.stderr.write(
    "workspace check failed: every pnpm workspace package must define typecheck and test\n",
  );
  for (const line of problems) process.stderr.write(`  ${line}\n`);
  process.exit(1);
}
