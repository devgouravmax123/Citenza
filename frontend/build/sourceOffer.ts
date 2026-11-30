import { readFileSync } from 'node:fs';
import type { Plugin } from 'vite';

const repository = 'https://github.com/devgouravmax123/sebi-circular-rag-assistant';

export function sourceOffer(hostedBuild: boolean): Plugin {
  const supplied = process.env.CITENZA_SOURCE_REVISION?.trim();
  const automatic = process.env.VERCEL_GIT_COMMIT_SHA?.trim();
  const revision = supplied || automatic;
  if (supplied && automatic && supplied !== automatic) {
    throw new Error('CITENZA_SOURCE_REVISION must match VERCEL_GIT_COMMIT_SHA.');
  }
  if ((hostedBuild || revision) && !/^[a-f0-9]{40}$/.test(revision ?? '')) {
    throw new Error('A hosted build requires a full Git SHA for the corresponding source offer.');
  }
  const sourceGuide = `${repository}/blob/${revision ?? 'main'}/docs/source-code.md`;
  const releaseSource = revision
    ? `<p>Release <code>${revision}</code></p>
    <p><a href="${repository}/archive/${revision}.tar.gz">Download this release’s corresponding source</a></p>`
    : `<p>This development build has no hosted release identifier.</p>
    <p><a href="${repository}">Browse the source repository</a></p>`;

  return {
    name: 'citenza-source-offer',
    generateBundle() {
      this.emitFile({ type: 'asset', fileName: 'source-code.html', source: `<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <meta name="referrer" content="no-referrer">
  <title>Source code and licenses · Citenza</title>
  <style>
    :root { color-scheme: light dark; font: 1rem/1.6 system-ui, sans-serif; }
    main { max-width: 44rem; margin: 2rem auto; padding: 0 1rem; overflow-wrap: anywhere; }
  </style>
</head>
<body>
  <main>
    <p><a href="./">Back to Citenza</a></p>
    <h1>Source code and licenses</h1>
    <p>Citenza’s original code is licensed under the GNU Affero General Public License, version 3.</p>
    <p>Copyright © 2026 Citenza contributors. The software comes without warranty to the extent permitted by law.</p>
    ${releaseSource}
    <ul>
      <li><a href="./license.txt">GNU AGPL version 3</a></li>
      <li><a href="./notices.txt">Copyright and third-party notices</a></li>
      <li><a href="./frontend-dependency-licenses.md">Bundled frontend licenses</a></li>
      <li><a href="./apache-2.0.txt">Apache License 2.0 for bundled libraries</a></li>
      <li><a href="./tailwind-license.txt">Tailwind CSS license</a></li>
      <li><a href="${sourceGuide}">Build instructions and exact dependency sources</a></li>
    </ul>
  </main>
</body>
</html>` });
      for (const [fileName, path] of [
        ['license.txt', '../../LICENSE'], ['notices.txt', '../../NOTICE.md'],
        ['apache-2.0.txt', '../../licenses/Apache-2.0.txt'], ['tailwind-license.txt', '../node_modules/tailwindcss/LICENSE'],
      ]) {
        this.emitFile({ type: 'asset', fileName, source: readFileSync(new URL(path, import.meta.url), 'utf8') });
      }
    },
  };
}
