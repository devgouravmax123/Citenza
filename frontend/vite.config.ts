import { defineConfig, loadEnv } from 'vite'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'
import { sourceOffer } from './build/sourceOffer.js'

function hostedApiOrigin(value: string | undefined): string | null {
  const url = URL.parse(value?.trim() ?? '');
  if (!url || url.protocol !== 'https:' || url.username || url.password ||
      url.search || url.hash || url.pathname !== '/' || !url.hostname.includes('.') ||
      url.hostname.endsWith('.') || url.hostname.endsWith('.localhost') ||
      /^\d+\.\d+\.\d+\.\d+$/.test(url.hostname)) return null;
  return url.origin;
}

// https://vite.dev/config/
export default defineConfig(({ command, mode, isSsrBuild }) => {
  const appBuild = command === 'build' && !isSsrBuild;
  const hostedBuild = appBuild && (process.env.VERCEL === '1' || process.env.CI_HOSTED_BUILD === '1');
  if (hostedBuild) {
    const origin = hostedApiOrigin(loadEnv(mode, process.cwd()).VITE_API_BASE_URL);
    const expected = hostedApiOrigin(process.env.EXPECTED_API_ORIGIN);
    if (!origin || !expected || origin !== expected) {
      throw new Error('Hosted build requires VITE_API_BASE_URL to match the explicitly approved HTTPS EXPECTED_API_ORIGIN.');
    }
  }
  return {
    plugins: [react(), tailwindcss(), appBuild && sourceOffer(hostedBuild)],
    build: appBuild ? { license: { fileName: 'frontend-dependency-licenses.md' } } : undefined,
    server: {
      port: 5173,
      host: '127.0.0.1',
    },
  };
})
