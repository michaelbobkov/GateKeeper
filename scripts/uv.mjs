#!/usr/bin/env node
// Runs uv with the given arguments, even when uv is installed but not on PATH (e.g. `pip install --user uv`
// on Windows puts it in %APPDATA%\Python\Python3xx\Scripts). Same behaviour in PowerShell, cmd and bash.
// Usage: node scripts/uv.mjs <uv args...>   (or: pnpm uv <uv args...>)
import { spawn, spawnSync } from 'node:child_process';
import { existsSync, readdirSync } from 'node:fs';
import { homedir } from 'node:os';
import { join } from 'node:path';
import { pathToFileURL } from 'node:url';

const isWindows = process.platform === 'win32';
const exe = isWindows ? 'uv.exe' : 'uv';

function pythonUserScriptDirs(base) {
  if (!base || !existsSync(base)) return [];
  return readdirSync(base)
    .filter((name) => /^Python3\d+$/.test(name))
    .sort()
    .reverse()
    .map((name) => join(base, name, 'Scripts'));
}

/** Absolute path of uv, or 'uv' when it is on PATH. Throws with install instructions if missing. */
export function findUv() {
  if (process.env.UV_BIN) return process.env.UV_BIN;
  if (spawnSync('uv', ['--version'], { stdio: 'ignore' }).status === 0) return 'uv';
  const home = homedir();
  const candidates = [
    ...(isWindows
      ? [
          ...pythonUserScriptDirs(process.env.APPDATA && join(process.env.APPDATA, 'Python')),
          ...pythonUserScriptDirs(
            process.env.LOCALAPPDATA && join(process.env.LOCALAPPDATA, 'Programs', 'Python'),
          ),
        ]
      : []),
    join(home, '.local', 'bin'),
    join(home, '.cargo', 'bin'),
  ].map((dir) => join(dir, exe));
  const found = candidates.find((path) => existsSync(path));
  if (found) return found;
  throw new Error(
    'uv not found. Install it (https://docs.astral.sh/uv/getting-started/installation/) ' +
      'or set UV_BIN to the full path of the uv executable.',
  );
}

/** Spawns uv and resolves with its exit code. */
export function runUv(args, options = {}) {
  return new Promise((resolve, reject) => {
    const child = spawn(findUv(), args, { stdio: 'inherit', ...options });
    child.on('error', reject);
    child.on('exit', (code, signal) => resolve(code ?? (signal ? 1 : 0)));
  });
}

if (import.meta.url === pathToFileURL(process.argv[1] ?? '').href) {
  try {
    process.exitCode = await runUv(process.argv.slice(2));
  } catch (error) {
    console.error(error instanceof Error ? error.message : error);
    process.exitCode = 1;
  }
}
