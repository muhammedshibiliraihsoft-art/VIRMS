import { createHash } from 'node:crypto';
import { existsSync, readdirSync, readFileSync, statSync } from 'node:fs';
import { join, relative } from 'node:path';
import { defineConfig } from 'vitest/config';
import react from '@vitejs/plugin-react';
import tailwindcss from '@tailwindcss/vite';
import { VitePWA } from 'vite-plugin-pwa';

function collectDistPrecacheEntries(distDir: string, existingUrls: Set<string>) {
  const allowedExt = /\.(js|css|html|ico|png|svg|webp|woff2)$/i;
  const results: Array<{ url: string; revision: string | null; size: number }> = [];
  const walk = (dir: string) => {
    if (!existsSync(dir)) return;
    for (const name of readdirSync(dir)) {
      const fullPath = join(dir, name);
      const stat = statSync(fullPath);
      if (stat.isDirectory()) {
        walk(fullPath);
        continue;
      }
      const relUrl = relative(distDir, fullPath).replace(/\\/g, '/');
      if (
        !allowedExt.test(name) ||
        relUrl === 'sw.js' ||
        /^workbox-.*\.js$/i.test(relUrl) ||
        ['favicon.svg', 'favicon.png', 'logo.png', 'logo-glass.png', 'sw-push.js', 'icons/apple-touch-icon.png', 'icons/icon-192x192.png', 'icons/icon-512x512.png'].includes(relUrl) ||
        existingUrls.has(relUrl)
      ) {
        continue;
      }
      const hash = createHash('md5').update(readFileSync(fullPath)).digest('hex');
      results.push({ url: relUrl, revision: hash, size: stat.size });
    }
  };
  walk(distDir);
  return results;
}

const pkg = JSON.parse(readFileSync(new URL('./package.json', import.meta.url), 'utf8')) as { version?: string };
const baseVersion = pkg.version || '1.0.0';

function resolveAppVersion(mode: string): string {
  if (mode === 'test') return baseVersion;
  if (process.env.VITE_APP_VERSION) return process.env.VITE_APP_VERSION;
  if (process.env.CF_PAGES_COMMIT_SHA) return `${baseVersion}+${process.env.CF_PAGES_COMMIT_SHA.slice(0, 7)}`;
  const buildId = new Date().toISOString().replace(/[-:T.]/g, '').slice(0, 12);
  return `${baseVersion}+${buildId}`;
}

function localApiTarget(): string {
  const configuredTarget = process.env.VIRMS_API_TARGET || 'http://127.0.0.1:8001';
  const target = new URL(configuredTarget);
  const loopbackHosts = new Set(['127.0.0.1', 'localhost', '[::1]', '::1']);
  if (
    target.protocol !== 'http:' ||
    !loopbackHosts.has(target.hostname) ||
    target.pathname !== '/' ||
    target.search ||
    target.hash ||
    target.username ||
    target.password
  ) {
    throw new Error('VIRMS_API_TARGET must be an http loopback origin without credentials or a path.');
  }
  return target.origin;
}

const apiProxy = {
  '/api/v1': {
    target: localApiTarget(),
    changeOrigin: false,
  },
  '/admin': {
    target: localApiTarget(),
    changeOrigin: false,
  },
  '/static': {
    target: localApiTarget(),
    changeOrigin: false,
  },
  '/media': {
    target: localApiTarget(),
    changeOrigin: false,
  },
};

export default defineConfig(({ mode }) => ({
  define: {
    __APP_VERSION__: JSON.stringify(resolveAppVersion(mode)),
  },
  plugins: [
    react(),
    tailwindcss(),
    VitePWA({
      registerType: 'autoUpdate',
      injectRegister: false,
      includeAssets: [
        'favicon.png',
        'favicon.svg',
        'logo.png',
        'logo-glass.png',
        'icons/icon-192x192.png',
        'icons/icon-512x512.png',
        'icons/apple-touch-icon.png',
        'sw-push.js',
      ],
      manifest: {
        name: 'Mullas Garage — Operations & Finance',
        short_name: 'Mullas Garage',
        description: 'Mullas Garage Vehicle, Inventory, Garage & Investor Management',
        start_url: '/',
        scope: '/',
        display: 'standalone',
        display_override: ['standalone'],
        theme_color: '#0f97d0',
        background_color: '#f4f9fd',
        icons: [
          { src: '/icons/icon-192x192.png', sizes: '192x192', type: 'image/png', purpose: 'any' },
          { src: '/icons/icon-512x512.png', sizes: '512x512', type: 'image/png', purpose: 'any' },
          { src: '/icons/icon-512x512.png', sizes: '512x512', type: 'image/png', purpose: 'maskable' },
        ],
      },
      workbox: {
        cleanupOutdatedCaches: true,
        clientsClaim: true,
        skipWaiting: true,
        importScripts: ['/sw-push.js'],
        globPatterns: ['index.html'],
        manifestTransforms: [
          async (entries) => {
            const distDir = new URL('./dist', import.meta.url);
            const distPath = decodeURIComponent(distDir.pathname.replace(/^\/([A-Za-z]:)/, '$1'));
            const seen = new Set(entries.map((entry) => entry.url));
            const extra = collectDistPrecacheEntries(distPath, seen);
            return {
              manifest: [...entries, ...extra.map(({ url, revision }) => ({ url, revision }))],
              warnings: [],
            };
          },
        ],
        navigateFallback: '/index.html',
        navigateFallbackDenylist: [/^\/api/, /^\/health/, /^\/admin/],
        maximumFileSizeToCacheInBytes: 3 * 1024 * 1024,
        runtimeCaching: [
          {
            urlPattern: ({ request, url }) =>
              request.destination === 'image' && !url.pathname.startsWith('/api/'),
            handler: 'CacheFirst',
            options: {
              cacheName: 'virms-images-cache',
              expiration: {
                maxEntries: 120,
                maxAgeSeconds: 60 * 60 * 24,
              },
              cacheableResponse: {
                statuses: [0, 200],
              },
            },
          },
        ],
      },
      devOptions: {
        enabled: false,
      },
    }),
  ],
  build: {
    rollupOptions: {
      output: {
        manualChunks: {
          'react-vendor': ['react', 'react-dom', 'react-router-dom'],
          'query-vendor': ['@tanstack/react-query'],
          'icons-vendor': ['lucide-react'],
        },
      },
    },
  },
  server: {
    host: '0.0.0.0',
    port: 5173,
    proxy: apiProxy,
  },
  preview: {
    host: '0.0.0.0',
    port: 5173,
    proxy: apiProxy,
  },
  test: {
    environment: 'jsdom',
    setupFiles: ['./src/test/setup.ts'],
    clearMocks: true,
    restoreMocks: true,
  },
}));
