// Empaqueta la extensión ya construida (frontend/dist) en public/scantrue-extension.zip para que la
// portada la ofrezca como descarga. Primero: `npm run build` en frontend/. Luego: `npm run extension` aquí.
import { crc32, deflateRawSync } from 'node:zlib';
import { existsSync, mkdirSync, readdirSync, readFileSync, writeFileSync } from 'node:fs';
import { dirname, join, relative, sep } from 'node:path';
import { fileURLToPath } from 'node:url';

const root = join(dirname(fileURLToPath(import.meta.url)), '..');
const source = join(root, '..', 'frontend', 'dist');
const target = join(root, 'public', 'scantrue-extension.zip');

if (!existsSync(join(source, 'manifest.json'))) {
  console.error('No hay build de la extensión: ejecuta `npm run build` en frontend/ primero.');
  process.exit(1);
}

function files(dir) {
  return readdirSync(dir, { withFileTypes: true }).flatMap((entry) => (
    entry.isDirectory() ? files(join(dir, entry.name)) : [join(dir, entry.name)]
  ));
}

const parts = [];
const central = [];
let offset = 0;
for (const file of files(source).sort()) {
  const name = Buffer.from(relative(source, file).split(sep).join('/'));
  const data = readFileSync(file);
  const packed = deflateRawSync(data);
  const header = Buffer.alloc(30);
  header.writeUInt32LE(0x04034b50, 0);
  header.writeUInt16LE(20, 4);
  header.writeUInt16LE(0x0800, 6); // nombres en UTF-8
  header.writeUInt16LE(8, 8); // deflate
  header.writeUInt32LE(crc32(data), 14);
  header.writeUInt32LE(packed.length, 18);
  header.writeUInt32LE(data.length, 22);
  header.writeUInt16LE(name.length, 26);
  parts.push(header, name, packed);
  const entry = Buffer.alloc(46);
  entry.writeUInt32LE(0x02014b50, 0);
  entry.writeUInt16LE(20, 4);
  entry.writeUInt16LE(20, 6);
  entry.writeUInt16LE(0x0800, 8);
  entry.writeUInt16LE(8, 10);
  entry.writeUInt32LE(crc32(data), 16);
  entry.writeUInt32LE(packed.length, 20);
  entry.writeUInt32LE(data.length, 24);
  entry.writeUInt16LE(name.length, 28);
  entry.writeUInt32LE(offset, 42);
  central.push(entry, name);
  offset += header.length + name.length + packed.length;
}
const directory = Buffer.concat(central);
const end = Buffer.alloc(22);
end.writeUInt32LE(0x06054b50, 0);
end.writeUInt16LE(central.length / 2, 8);
end.writeUInt16LE(central.length / 2, 10);
end.writeUInt32LE(directory.length, 12);
end.writeUInt32LE(offset, 16);

mkdirSync(dirname(target), { recursive: true });
writeFileSync(target, Buffer.concat([...parts, directory, end]));
console.log(`${relative(process.cwd(), target) || target}: ${central.length / 2} archivos`);
