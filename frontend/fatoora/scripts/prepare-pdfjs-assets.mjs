import { cp, mkdir, readFile } from 'node:fs/promises';
import { resolve } from 'node:path';

const source = resolve('node_modules/pdfjs-dist');
const { version } = JSON.parse(await readFile(resolve(source, 'package.json'), 'utf8'));
const target = resolve('public/pdfjs', version);
await mkdir(target, { recursive: true });
// Serve module workers as .js so all deployed Nginx versions use a JS MIME type.
await cp(resolve(source, 'build/pdf.worker.mjs'), resolve(target, 'pdf.worker.js'));
for (const directory of ['cmaps', 'standard_fonts', 'wasm']) {
  await cp(resolve(source, directory), resolve(target, directory), { recursive: true });
}
console.log(`Prepared local PDF.js ${version} worker, fonts, CMaps and codecs.`);
