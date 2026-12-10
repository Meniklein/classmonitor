import { defineConfig, loadEnv } from 'vite';

// Все /api/*, включая расписание, обслуживает FastAPI; Vite только проксирует.
// Порт API берётся из .env (RADAR_API_HOST_PORT), чтобы dev-режим не ломался
// при смене порта в Docker.
const apiPaths = [
  '/api/audit', '/api/health', '/api/invites', '/api/ready', '/api/attendance',
  '/api/analytics', '/api/auth', '/api/cards', '/api/departments', '/api/grades',
  '/api/groups', '/api/schedule', '/api/students', '/api/users',
];

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), 'RADAR_');
  const target = 'http://127.0.0.1:' + (env.RADAR_API_HOST_PORT || '8001');
  const proxy = Object.fromEntries(apiPaths.map(path => [path, target]));
  return { server: { proxy }, preview: { proxy } };
});
