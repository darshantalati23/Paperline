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
};

/** Demonstration accounts created by `manage.py seed_demo`. */
export const ADMIN = { username: 'setter', password: 'paperline-admin' };
export const STUDENTS = [
  { username: 'asha', password: 'paperline-student', name: 'Asha Verma (demo)' },
  { username: 'rohan', password: 'paperline-student', name: 'Rohan Iyer (demo)' },
];
