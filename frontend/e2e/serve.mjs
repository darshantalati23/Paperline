/**
 * Launcher for the end-to-end web server (run by Playwright's webServer).
 *
 * Playwright starts the web server before any global setup, so the database
 * reset lives here: drop and recreate `paperline_e2e` in the docker compose
 * `db` service, migrate, seed the demonstration data, then serve Django
 * (which serves the built frontend) on 127.0.0.1:8012.
 */
import { execFileSync, spawn } from 'node:child_process';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const here = path.dirname(fileURLToPath(import.meta.url));
const backendDir = path.resolve(here, '../../backend');
const repoDir = path.resolve(backendDir, '..');
const python =
  process.env.PAPERLINE_PYTHON ??
  path.join(backendDir, '.venv', process.platform === 'win32' ? 'Scripts/python.exe' : 'bin/python');
const db = 'paperline_e2e';

const psql = (sql) =>
  execFileSync('docker', ['compose', 'exec', '-T', 'db', 'psql', '-U', 'paperline', '-d', 'paperline', '-c', sql], {
    cwd: repoDir,
    stdio: 'inherit',
  });
psql(`DROP DATABASE IF EXISTS ${db} WITH (FORCE);`);
psql(`CREATE DATABASE ${db};`);

const env = { ...process.env };
execFileSync(python, ['manage.py', 'migrate', '--noinput'], { cwd: backendDir, env, stdio: 'inherit' });
execFileSync(python, ['manage.py', 'seed_demo', '--profile', 'local-demo'], { cwd: backendDir, env, stdio: 'inherit' });

const server = spawn(python, ['manage.py', 'runserver', '127.0.0.1:8012', '--noreload'], {
  cwd: backendDir,
  env,
  stdio: 'inherit',
});
const stop = () => server.kill();
process.on('SIGINT', stop);
process.on('SIGTERM', stop);
server.on('exit', (code) => process.exit(code ?? 0));
