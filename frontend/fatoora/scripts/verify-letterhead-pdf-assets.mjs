import assert from 'node:assert/strict';
import { readFile, readdir, stat } from 'node:fs/promises';
import { resolve } from 'node:path';

const { version } = JSON.parse(await readFile('node_modules/pdfjs-dist/package.json', 'utf8'));
const assets = resolve('dist/pdfjs', version);
assert.ok((await stat(resolve(assets, 'pdf.worker.js'))).size > 100_000, 'PDF worker must be deployed locally');
for (const directory of ['cmaps', 'standard_fonts', 'wasm']) {
  const files = await readdir(resolve(assets, directory));
  assert.ok(files.length > 0, `Missing PDF ${directory} support`);
  for (const file of files) {
    const source = await readFile(resolve('node_modules/pdfjs-dist', directory, file));
    const deployed = await readFile(resolve(assets, directory, file));
    assert.ok(source.equals(deployed), `PDF support asset differs from the installed version: ${file}`);
  }
}
console.log(`Letterhead PDF.js ${version}: local worker, fonts, CMaps and codecs verified in the build.`);
