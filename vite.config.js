import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';
import { fileURLToPath } from 'node:url';

const studioPort = process.env.STUDIO_PORT || '7865';
const backend = new URL('http://127.0.0.1:' + studioPort);
const devPort = 5173;

const playbackSource = fileURLToPath(new URL('./static/playback.js', import.meta.url));
const generationSource = fileURLToPath(new URL('./static/generation.js', import.meta.url));
const trainingEntry = fileURLToPath(new URL('./frontend/src/training.jsx', import.meta.url));

export default defineConfig(({ mode, command }) => {
  const training = mode === 'training';
  return {
    root: 'frontend',
    resolve: { alias: (training || command === 'serve') ? { '/playback.js': playbackSource, '/generation.js':generationSource } : {} },
    publicDir: false,
    plugins: [react()],
    build: {
      outDir: '../static',
      emptyOutDir: false,
      rolldownOptions: training ? {
        input: trainingEntry,
        output: { format: 'iife', entryFileNames: 'training.js' },
      } : {
        external: ['/playback.js','/generation.js'],
        output: {
          entryFileNames: 'studio-assets/[name].js',
          chunkFileNames: 'studio-assets/[name]-[hash].js',
          assetFileNames: 'studio-assets/[name][extname]',
        },
      },
    },
    server: {
      host: '127.0.0.1',
      port: devPort,
      strictPort: true,
      proxy: {
        '^/(?!index\\.html(?:[?#]|$))(?:(?:api|previews|font|studio-assets|dubbing-demo)/|[^/]+\\.(?:html|wav|css|js)(?:[?#]|$))': {
          target: backend.origin,
          changeOrigin: true,
          configure(proxy) {
            proxy.on('proxyReq', (outgoing, incoming) => {
              const allowed = ['http://127.0.0.1:' + devPort, 'http://localhost:' + devPort];
              if (allowed.includes(incoming.headers.origin)) outgoing.setHeader('origin', backend.origin);
            });
          },
        },
      },
    },
  };
});
