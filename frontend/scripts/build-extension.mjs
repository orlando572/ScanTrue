import { build } from 'esbuild';
import { readFileSync, writeFileSync } from 'node:fs';
import { buildApiBaseDefine } from '../src/shared/server.js';

await build({
  entryPoints: {
    'service-worker': 'src/extension/service-worker.js',
    'content-script': 'src/extension/content-script.js',
  },
  outdir: 'dist/extension',
  entryNames: '[name]',
  bundle: true,
  format: 'iife',
  platform: 'browser',
  target: 'chrome120',
  minify: true,
  logLevel: 'info',
  define: { __SCANTRUE_API_BASE__: buildApiBaseDefine() },
});

// Si la API se fijó con SCANTRUE_API_BASE, su origen se añade a host_permissions del manifest de dist
// (frontend/public/manifest.json no cambia). Sin permiso de host, Chrome bloquearía las peticiones.
const apiBase = JSON.parse(buildApiBaseDefine());
if (apiBase) {
  const manifestPath = 'dist/manifest.json';
  const manifest = JSON.parse(readFileSync(manifestPath, 'utf8'));
  const permission = `${new URL(apiBase).origin}/*`;
  manifest.host_permissions = [...new Set([...(manifest.host_permissions ?? []), permission])];
  writeFileSync(manifestPath, `${JSON.stringify(manifest, null, 2)}\n`);
}
