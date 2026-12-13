/** Shared configuration for the end-to-end stack (see playwright.config.ts). */
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const here = path.dirname(fileURLToPath(import.meta.url));
const backendDir = path.resolve(here, '../../backend');

export const E2E_BASE_URL = 'http://127.0.0.1:8012';
export const E2E_DB = 'paperline_e2e';
export const E2E_ENV: Record<string, string> = {
  DATABASE_URL: process.env.E2E_DATABASE_URL ?? `postgres://paperline:paperline-local-only@localhost:5444/${E2E_DB}`,
  DJANGO_DEBUG: '1',
  DJANGO_ALLOWED_HOSTS: '127.0.0.1,localhost',
  DJANGO_CSRF_TRUSTED_ORIGINS: E2E_BASE_URL,
  PAPERLINE_MEDIA_ROOT: path.join(backendDir, 'media-e2e'),
  PYTHONIOENCODING: 'utf-8',
  // runserver starts a thread per request; with persistent connections each thread would keep its own
  // PostgreSQL connection open and a long run exhausts max_connections ("too many clients").
  DB_CONN_MAX_AGE: '0',
};

/** Demonstration accounts created by `manage.py seed_demo --profile local-demo` (password abc@1234). */
export const ADMIN = { email: 'admin@paperline.com', password: 'abc@1234', name: 'Demo Administrator' };
export const STUDENTS = [
  { email: 'a@paperline.com', password: 'abc@1234', name: 'Student A' },
  { email: 'b@paperline.com', password: 'abc@1234', name: 'Student B' },
  { email: 'c@paperline.com', password: 'abc@1234', name: 'Student C' },
];
