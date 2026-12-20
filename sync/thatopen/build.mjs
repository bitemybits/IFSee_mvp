import { build } from 'esbuild';
import { mkdirSync, readFileSync, readdirSync, writeFileSync } from 'node:fs';
import { join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const source = resolve(fileURLToPath(new URL('.', import.meta.url)));
const dest = resolve(process.argv[2] || '.');
if (!process.argv[2] || dest === source) throw new Error('Usage: node build.mjs <output-folder>');

const { outputFiles } = await build({
  absWorkingDir: source,
  entryPoints: ['viewer.js'],
  outfile: join(dest, 'viewer.js'),
  bundle: true,
  platform: 'browser',
  format: 'esm',
  target: 'es2022',
  minify: true,
  legalComments: 'external',
  banner: { js: '/*! IFSee viewer | Third-party notices and source links in licenses.txt */' },
  write: false,
});

// That Open embeds dependencies in its published modules. Keep the entire
// production dependency tree's notices, even for code bundled before esbuild.
const read = path => readFileSync(join(source, path), 'utf8').trim();
const notices = [read('notices.txt')];
const { packages } = JSON.parse(read('package-lock.json'));
for (const [dir, pkg] of Object.entries(packages)) {
  if (!dir || pkg.dev) continue;
  const name = dir.split('node_modules/').pop();
  if (['@thatopen/components', '@thatopen/fragments', '@nodable/entities'].includes(name)) continue;
  const license = readdirSync(join(source, dir)).find(file => /^licen[cs]e(\.|$)/i.test(file));
  const text = name === 'isarray'
    ? read(join(dir, 'README.md')).split('## License')[1]
    : read(join(dir, license));
  notices.push(`${name} ${pkg.version} (${pkg.license})\n\n${text.trim()}`);
}
mkdirSync(dest, { recursive: true });
for (const file of outputFiles) {
  if (file.path.endsWith('.LEGAL.txt')) notices.push(file.text.trim());
  else writeFileSync(file.path, file.contents);
}
writeFileSync(join(dest, 'licenses.txt'), notices.join('\n\n') + '\n');
