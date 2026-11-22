import { defineConfig } from 'vitest/config';
import react from '@vitejs/plugin-react';

const apiProxy = { '/api': process.env.ECON_CAP_DASHBOARD_API_URL ?? 'http://127.0.0.1:8001' };

export default defineConfig({
  plugins: [react()],
  server: { proxy: apiProxy },
  preview: { proxy: apiProxy },
  test: {
    environment: 'node',
    include: ['src/**/*.test.ts'],
  },
});
