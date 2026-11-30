import { resolve } from 'node:path';
import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';
import tailwindcss from '@tailwindcss/vite';
import { buildApiBaseDefine } from './src/shared/server.js';

export default defineConfig({
  base: './',
  plugins: [react(), tailwindcss()],
  // Dirección de la API fijada al compilar (SCANTRUE_API_BASE; por defecto la local).
  define: { __SCANTRUE_API_BASE__: buildApiBaseDefine() },
  // El fondo vectorial se importa de web/: una sola copia de React para los dos.
  resolve: { dedupe: ['react', 'react-dom'] },
  build: {
    outDir: 'dist',
    emptyOutDir: true,
    rollupOptions: {
      input: {
        popup: resolve(import.meta.dirname, 'popup.html'),
        sidepanel: resolve(import.meta.dirname, 'sidepanel.html'),
      },
    },
  },
});
