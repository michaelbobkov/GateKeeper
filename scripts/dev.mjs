#!/usr/bin/env node
// Local developer commands that behave the same in PowerShell, cmd and bash (run them via pnpm, see README):
//   bootstrap  install dependencies and create the git-ignored config files with matching random secrets
//   dev        start Postgres (Docker), API, Worker and dashboard in one terminal; Ctrl+C stops all
//   demo       upload a sample report (tests/fixtures) through the local Worker
//   check-py   ruff, format check, mypy, pylint gate, pytest + coverage gate
//   audit-py   pip-audit of the exact locked dependency set (same as scripts/audit-python.sh in Jenkins)
import { spawn, spawnSync } from 'node:child_process';
import { randomBytes } from 'node:crypto';
import { existsSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

import { findUv, runUv } from './uv.mjs';

const ROOT = join(dirname(fileURLToPath(import.meta.url)), '..');
const isWindows = process.platform === 'win32';
const COMPOSE = ['compose', '-f', join(ROOT, 'infra', 'docker-compose.yml')];
const PLACEHOLDER = 'change-me';

// ------------------------------------------------------------------ helpers

const path = (...parts) => join(ROOT, ...parts);
const secret = () => randomBytes(36).toString('base64url'); // 48 URL-safe chars

function readEnvValue(file, key) {
  if (!existsSync(file)) return undefined;
  const line = readFileSync(file, 'utf8')
    .split(/\r?\n/)
    .find((l) => l.startsWith(`${key}=`));
  const value = line?.slice(key.length + 1).trim();
  return value && !value.includes(PLACEHOLDER) ? value : undefined;
}

function setEnvValue(text, key, value) {
  const pattern = new RegExp(`^${key}=.*$`, 'm');
  if (!pattern.test(text)) throw new Error(`${key} missing from example file`);
  return text.replace(pattern, () => `${key}=${value}`);
}

function createFromExample(target, example, transform = (text) => text) {
  const rel = target.slice(ROOT.length + 1);
  if (existsSync(target)) {
    console.log(`kept     ${rel} (already exists)`);
    return;
  }
  writeFileSync(target, transform(readFileSync(example, 'utf8')), { encoding: 'utf8', flag: 'wx' });
  console.log(`created  ${rel}`);
}

function run(command, args, options = {}) {
  const result = spawnSync(command, args, { stdio: 'inherit', cwd: ROOT, ...options });
  if (result.error) throw result.error;
  return result.status ?? 1;
}

/** pnpm is a .cmd shim on Windows, so it has to go through a shell there. */
function pnpm(args) {
  return isWindows
    ? { command: `pnpm ${args.join(' ')}`, args: [], shell: true }
    : { command: 'pnpm', args, shell: false };
}

function fail(message) {
  console.error(`\n${message}`);
  process.exit(1);
}

// ------------------------------------------------------------------ bootstrap

async function bootstrap() {
  console.log('== Python dependencies (uv sync)');
  if ((await runUv(['sync', '--frozen'], { cwd: ROOT })) !== 0) fail('uv sync failed');

  console.log('\n== JS dependencies (pnpm install)');
  const install = pnpm(['install', '--frozen-lockfile']);
  if (run(install.command, install.args, { shell: install.shell }) !== 0) fail('pnpm install failed');

  console.log('\n== Config files (git-ignored)');
  // Reuse secrets that already exist so all files keep matching each other.
  const hmac =
    readEnvValue(path('.env'), 'REPORT_HMAC_SECRET') ??
    readEnvValue(path('worker', '.dev.vars'), 'REPORT_HMAC_SECRET') ??
    secret();
  const token =
    readEnvValue(path('.env'), 'WORKER_FORWARD_TOKEN') ??
    readEnvValue(path('worker', '.dev.vars'), 'WORKER_FORWARD_TOKEN') ??
    secret();
  const appPassword = readEnvValue(path('infra', '.env'), 'GATEKEEPER_APP_PASSWORD') ?? secret();

  createFromExample(path('.env'), path('.env.example'), (text) => {
    let out = setEnvValue(text, 'REPORT_HMAC_SECRET', hmac);
    out = setEnvValue(out, 'WORKER_FORWARD_TOKEN', token);
    return out.replace(`gatekeeper_app:${PLACEHOLDER}@`, `gatekeeper_app:${appPassword}@`);
  });
  createFromExample(path('infra', '.env'), path('infra', '.env.example'), (text) => {
    let out = setEnvValue(text, 'POSTGRES_TEST_PASSWORD', secret());
    out = setEnvValue(out, 'POSTGRES_DEV_PASSWORD', secret());
    return setEnvValue(out, 'GATEKEEPER_APP_PASSWORD', appPassword);
  });
  createFromExample(path('worker', '.dev.vars'), path('worker', '.dev.vars.example'), (text) =>
    setEnvValue(setEnvValue(text, 'REPORT_HMAC_SECRET', hmac), 'WORKER_FORWARD_TOKEN', token),
  );
  createFromExample(path('dashboard', '.env.local'), path('dashboard', '.env.example'));

  console.log('\nDone. Start everything with: pnpm dev');
}

// ------------------------------------------------------------------ dev

function startDatabase() {
  console.log('== Postgres (docker compose, service postgres-dev)');
  const status = run('docker', [...COMPOSE, 'up', '-d', '--wait', 'postgres-dev']);
  if (status !== 0) fail('Could not start Postgres. Is Docker Desktop running?');
}

function prefixed(name, stream, out) {
  let buffer = '';
  stream.setEncoding('utf8');
  stream.on('data', (chunk) => {
    buffer += chunk;
    const lines = buffer.split(/\r?\n/);
    buffer = lines.pop() ?? '';
    for (const line of lines) out.write(`[${name}] ${line}\n`);
  });
  stream.on('end', () => {
    if (buffer) out.write(`[${name}] ${buffer}\n`);
  });
}

function stop(child) {
  if (child.exitCode !== null || child.pid === undefined) return;
  if (isWindows) spawnSync('taskkill', ['/pid', String(child.pid), '/T', '/F'], { stdio: 'ignore' });
  else {
    try {
      process.kill(-child.pid, 'SIGTERM'); // whole process group (detached)
    } catch {
      child.kill('SIGTERM');
    }
  }
}

function dev() {
  const missing = [
    path('.env'),
    path('infra', '.env'),
    path('worker', '.dev.vars'),
    path('dashboard', '.env.local'),
  ].filter((file) => !existsSync(file));
  if (missing.length > 0)
    fail(`Missing ${missing.map((f) => f.slice(ROOT.length + 1)).join(', ')}. Run: pnpm bootstrap`);

  startDatabase();

  const worker = pnpm(['--filter', '@gatekeeper/worker', 'dev']);
  const dashboard = pnpm(['--filter', '@gatekeeper/dashboard', 'dev']);
  const services = [
    {
      name: 'api',
      command: findUv(),
      args: ['run', 'uvicorn', 'api.main:app', '--port', '8000'],
      shell: false,
    },
    { name: 'worker', ...worker },
    { name: 'dashboard', ...dashboard },
  ];

  const children = services.map(({ name, command, args, shell }) => {
    const child = spawn(command, args, {
      cwd: ROOT,
      shell,
      detached: !isWindows,
      stdio: ['ignore', 'pipe', 'pipe'],
    });
    prefixed(name, child.stdout, process.stdout);
    prefixed(name, child.stderr, process.stderr);
    return { name, child };
  });

  console.log('\nAPI       http://localhost:8000/healthz');
  console.log('Worker    http://localhost:8787');
  console.log('Dashboard http://localhost:5173');
  console.log('Upload a sample report from another terminal: pnpm demo. Ctrl+C stops everything.\n');

  let stopping = false;
  const shutdown = (code) => {
    if (stopping) return;
    stopping = true;
    for (const { child } of children) stop(child);
    process.exitCode = code;
  };
  for (const { name, child } of children) {
    child.on('exit', (code) => {
      if (!stopping) console.error(`\n[${name}] exited with code ${String(code)}; stopping the others.`);
      shutdown(code ?? 1);
    });
  }
  process.on('SIGINT', () => shutdown(0));
  process.on('SIGTERM', () => shutdown(0));
}

// ------------------------------------------------------------------ demo

async function demo() {
  const externalId = `demo-${new Date().toISOString().replace(/[:.]/g, '-')}`;
  const code = await runUv(
    [
      'run',
      'gatekeeper',
      'upload',
      '--external-id',
      externalId,
      '--change-id',
      'I0123456789abcdef0123456789abcdef01234567',
      '--patchset',
      '1',
      '--commit-sha',
      '0123456789abcdef0123456789abcdef01234567',
      '--status',
      'passed',
      '--duration-s',
      '42',
      '--pylint',
      'tests/fixtures/pylint.json',
      '--junit',
      'tests/fixtures/pytest.xml',
      '--coverage',
      'tests/fixtures/coverage.xml',
    ],
    { cwd: ROOT },
  );
  if (code !== 0) fail('Upload failed. Is `pnpm dev` running?');
  console.log('Open http://localhost:5173 to see the change.');
}

// ------------------------------------------------------------------ check-py

async function checkPython() {
  const steps = [
    ['run', 'ruff', 'check', '.'],
    ['run', 'ruff', 'format', '--check', '.'],
    ['run', 'mypy'],
    ['run', 'pylint', 'gatekeeper', 'api'],
    ['run', 'pytest', '--cov'],
  ];
  for (const step of steps) {
    console.log(`\n== uv ${step.join(' ')}`);
    if ((await runUv(step, { cwd: ROOT })) !== 0) fail(`Failed: uv ${step.join(' ')}`);
  }
}

// ------------------------------------------------------------------ audit-py

async function auditPython() {
  const dir = mkdtempSync(join(tmpdir(), 'gk-audit-'));
  const requirements = join(dir, 'requirements.txt');
  try {
    const exported = await runUv(
      [
        'export',
        '--frozen',
        '--all-groups',
        '--no-emit-project',
        '--format',
        'requirements.txt',
        '--output-file',
        requirements,
        '--quiet',
      ],
      { cwd: ROOT },
    );
    if (exported !== 0) fail('uv export failed');
    const audited = await runUv(
      ['run', 'pip-audit', '--strict', '--disable-pip', '--require-hashes', '--requirement', requirements],
      {
        cwd: ROOT,
      },
    );
    if (audited !== 0) fail('pip-audit found problems');
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
}

// ------------------------------------------------------------------ main

const commands = { bootstrap, dev, demo, 'check-py': checkPython, 'audit-py': auditPython };
const command = commands[process.argv[2] ?? ''];
if (!command) fail(`Usage: node scripts/dev.mjs <${Object.keys(commands).join('|')}>`);
try {
  await command();
} catch (error) {
  fail(error instanceof Error ? error.message : String(error));
}
