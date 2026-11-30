// Prepares two local synthetic uploads, runs the constrained API benchmark, then ends the guest session.
const assert = require('node:assert/strict');
const child = require('node:child_process');
const fs = require('node:fs');
const path = require('node:path');
const [storage] = process.argv.slice(2);
assert(storage && fs.statSync(storage).isDirectory());
const profile = process.env.CITENZA_BENCHMARK_PROFILE || 'phase9';
const image = process.env.CITENZA_BENCHMARK_IMAGE || profile;
const experimental = process.env.CITENZA_ENABLE_EXPERIMENTAL === '1';
const contentionSamples = Number(process.env.CITENZA_CONTENTION_SAMPLES || 32);
assert(['phase9', 'phase10', 'phase11'].includes(profile) && ['phase9', 'phase10', 'phase11'].includes(image));
assert([12, 32].includes(contentionSamples));
const api = `http://127.0.0.1:${{ phase9: 8194, phase10: 8195, phase11: 8196 }[profile]}/api/v1`;

async function call(route, options = {}, expected = 200) {
  const response = await fetch(api + route, { ...options, signal: AbortSignal.timeout(30_000) });
  assert.equal(response.status, expected, route.split('?')[0]);
  return response.json();
}

async function main() {
  const guest = await call('/guest/session', { method: 'POST' }, 201);
  const headers = { Authorization: 'Bearer ' + guest.token };
  try {
    const collection = await call('/guest/collections', { method: 'POST',
      headers: { ...headers, 'Content-Type': 'application/json' }, body: JSON.stringify({ name: 'Synthetic API benchmark' }) }, 201);
    for (const [index, [title, body]] of [
      ['Archive draft', 'Methodology uses a synthetic scanner.\n\nFor Nordic subscribers, archive retention is 45 days.'],
      ['Archive revision', 'Methodology uses a reference sample.\n\nFor Nordic subscribers, archive retention is 50 days.\n\nDeadline is 2027-02-17.'],
    ].entries()) {
      const form = new FormData();
      form.set('title', title);
      form.set('collection_id', collection.id);
      const relations = ['Cobalt Relay depends on Birch Module.', 'Birch Module uses Evening Clock.'];
      const text = profile === 'phase11' ? body + '\n\n' + relations[index] : body;
      form.set('file', new Blob([text], { type: 'text/plain' }), title + '.txt');
      await call('/guest/upload', { method: 'POST', headers, body: form }, 202);
    }
    let sources = [];
    for (let i = 0; i < 90; i++) {
      const state = await call('/research/v1/sources?collection_id=' + collection.id, { headers });
      sources = state.sources.map(({ document_id, version_id }) => ({ document_id, version_id }));
      if (sources.length === 2) break;
      await new Promise(resolve => setTimeout(resolve, 1000));
    }
    assert.equal(sources.length, 2, 'The two benchmark inputs must finish indexing.');
    const env = {
      APP_ENV: 'test', PYTHON_DOTENV_DISABLED: 1, RESEARCH_ENABLED: 'true', STORAGE_PROVIDER: 'local',
      SYNTHESIS_PROVIDER: 'mock', RETRIEVAL_MODE: 'lexical_only', RETRIEVAL_STRATEGY: 'stable',
      DOCUMENT_PROCESSING: 'structured_v1', INDEXES_DIR: '/sandbox/indexes', UPLOADS_DIR: '/sandbox/uploads',
      PROCESSED_DIR: '/sandbox/processed', RATE_LIMIT_QUERY_PER_MINUTE: 120, RATE_LIMIT_QUERY_BURST: 60,
      DATABASE_URL: `postgresql+psycopg://sebi_api@127.0.0.1:5432/citenza_${profile}_browser`,
    };
    if (profile === 'phase10' || profile === 'phase11') Object.assign(env, { DB_POOL_SIZE: 4, DB_MAX_OVERFLOW: 0, DB_POOL_TIMEOUT: 5,
      MAX_CACHED_COLLECTIONS: 2, OPENBLAS_NUM_THREADS: 1 });
    if (profile === 'phase11') env.EXPERIMENTAL_RESEARCH_ENABLED = String(experimental);
    const fixedStorage = path.resolve(storage);
    const bench = path.join(__dirname, 'phase8_resource.py');
    const fixture = { token: guest.token, collection_id: collection.id, profile, sources,
      experimental, contention_samples: contentionSamples };
    const result = child.spawnSync('docker', ['run', '--pull=never', '--rm', '-i', '--network', `container:citenza-${profile}-db`,
      '--memory', '512m', '--memory-swap', '512m', '--cpus', '.1', '-v', bench + ':/bench.py:ro', '-v', fixedStorage + ':/sandbox:ro',
      ...Object.entries(env).flatMap(([name, value]) => ['-e', name + '=' + value]),
      '--entrypoint', 'python', `citenza-${image}-api:local`, '/bench.py'], { input: JSON.stringify(fixture), encoding: 'utf8', timeout: 180_000 });
    assert.equal(result.status, 0, result.stderr?.split('\n').slice(-12).join('\n') || 'API benchmark failed');
    const measurement = JSON.parse(result.stdout);
    const output = profile === 'phase9' ? 'resource.json' : `resource-${image}${experimental ? '-enabled' : ''}.json`;
    fs.writeFileSync(path.join(fixedStorage, output), JSON.stringify(measurement, null, 2));
    console.log(JSON.stringify(measurement));
  } finally { await call('/guest/session/terminate', { method: 'POST', headers }); }
}

main().catch(error => { console.error(error.message); process.exitCode = 1; });
