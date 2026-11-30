import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';
import tailwindcss from '@tailwindcss/vite';

// Dirección de la API local a la que el servidor de Vite reenvía `/api`.
const API_LOCAL = 'http://127.0.0.1:8000';
// `./levantar.sh --publico` expone la web con un túnel de Cloudflare y arranca Vite con
// SCANTRUE_PUBLICO=1 y VITE_API_BASE=/api: el navegador habla con la API por el mismo origen.
const publico = process.env.SCANTRUE_PUBLICO === '1';

// La web reutiliza la lógica de presentación de la extensión (../frontend/src):
// niveles del resultado, desglose por modelo, fechas y estado de los servicios.
export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: {
    fs: { allow: ['..'] },
    // Los túneles (Cloudflare, ngrok) entran con un Host `*.trycloudflare.com` / `*.ngrok-*.app|dev`
    // que Vite rechazaría.
    allowedHosts: ['.trycloudflare.com', '.ngrok-free.app', '.ngrok-free.dev', '.ngrok.app'],
    // `/api/x` -> `http://127.0.0.1:8000/x`. Al ser el mismo origen no hace falta CORS.
    proxy: { '/api': { target: API_LOCAL, rewrite: (path) => path.replace(/^\/api/, '') } },
    // Tras el túnel (https, sin puerto) el WebSocket de recarga en caliente no conecta y Vite
    // recargaría la página en bucle; en modo público se desactiva.
    ...(publico ? { hmr: false } : {}),
  },
  build: { outDir: 'dist', emptyOutDir: true },
});
