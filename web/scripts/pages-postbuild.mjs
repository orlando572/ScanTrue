// Prepara dist/ para GitHub Pages: 404.html (copia de index.html, así las rutas profundas como
// /ScanTrue/admin cargan la SPA) y .nojekyll (Pages no debe procesar el sitio con Jekyll).
import { copyFileSync, existsSync, writeFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const dist = join(dirname(fileURLToPath(import.meta.url)), '..', 'dist');
if (!existsSync(join(dist, 'index.html'))) {
  console.error('No hay dist/index.html: ejecuta `vite build` primero.');
  process.exit(1);
}
copyFileSync(join(dist, 'index.html'), join(dist, '404.html'));
writeFileSync(join(dist, '.nojekyll'), '');
console.log('dist/404.html y dist/.nojekyll listos');
