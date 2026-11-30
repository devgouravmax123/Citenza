// Local browser proof of the one-time registered-user retry and its queue boundaries.
const assert = require('node:assert/strict');
const { execFileSync } = require('node:child_process');
const { randomUUID } = require('node:crypto');
const fs = require('node:fs');
const { chromium } = require(process.env.CITENZA_PLAYWRIGHT || 'playwright-core');
const web = 'http://127.0.0.1:5179';
const api = 'http://127.0.0.1:8195/api/v1';
const [output] = process.argv.slice(2);
const checks = [];

function sql(statement) {
  return execFileSync('docker', ['exec', 'citenza-phase10-db', 'psql', '-U', 'neondb_owner', '-d',
    'citenza_phase10_browser', '-v', 'ON_ERROR_STOP=1', '-Atc', statement], { encoding: 'utf8' }).trim();
}

async function call(route, expected, { token, method = 'GET', data, form } = {}) {
  const response = await fetch(api + route, { method, signal: AbortSignal.timeout(15_000),
    headers: { ...(token && { Authorization: 'Bearer ' + token }), ...(data && { 'Content-Type': 'application/json' }) },
    body: data ? JSON.stringify(data) : form });
  assert.equal(response.status, expected, `${method} ${route.split('/').pop()}`);
  return response.json();
}

async function main() {
  assert(output);
  assert.equal(sql('SELECT current_database()'), 'citenza_phase10_browser');
  const seed = randomUUID().replaceAll('-', '').slice(0, 12);
  const owner = { email: `phase10-owner-${seed}@example.com`, password: randomUUID() };
  const viewer = { email: `phase10-viewer-${seed}@example.com`, password: randomUUID() };
  await call('/auth/signup', 201, { method: 'POST', data: owner });
  await call('/auth/signup', 201, { method: 'POST', data: viewer });
  const outsider = (await call('/auth/login', 200, { method: 'POST', data: viewer })).access_token;
  const browser = await chromium.launch({ channel: 'chrome', headless: true, args: ['--disable-background-networking'] });
  const context = await browser.newContext({ viewport: { width: 1440, height: 960 }, serviceWorkers: 'block' });
  await context.route('**/*', route => [web, new URL(api).origin].includes(new URL(route.request().url()).origin) ? route.continue() : route.abort());
  const page = await context.newPage();
  let token, collection, paused = false;
  try {
    await page.goto(web);
    await page.getByRole('button', { name: 'Sign In', exact: true }).click();
    const dialog = page.getByRole('dialog');
    await dialog.getByLabel('Email').fill(owner.email);
    await dialog.getByLabel('Password').fill(owner.password);
    const [login] = await Promise.all([page.waitForResponse(api + '/auth/login'), dialog.getByRole('button', { name: 'Sign In', exact: true }).click()]);
    token = (await login.json()).access_token;
    const ws = await call('/workspaces', 201, { token, method: 'POST', data: { name: 'Synthetic retry workspace', slug: 'retry-' + seed } });
    assert.match(ws.id, /^[\da-f-]{36}$/);
    const base = `/workspaces/${ws.id}/collections`;
    const selected = await call(base, 201, { token, method: 'POST', data: { id: 'retry_' + seed, name: 'Synthetic retry collection' } });
    collection = base + '/' + selected.id;
    const form = new FormData();
    form.set('file', new Blob(['For synthetic studies, retain the sample ledger for 31 days.'], { type: 'text/plain' }), 'retry.txt');
    form.set('title', 'Synthetic retry document');
    execFileSync('docker', ['pause', 'citenza-phase10-worker']);
    paused = true;
    const job = await call(collection + '/upload', 202, { token, method: 'POST', form });
    assert.match(job.job_id, /^[\da-f-]{36}$/);
    const where = `WHERE id = '${job.job_id}' AND workspace_id = '${ws.id}' AND current_database() = 'citenza_phase10_browser'`;
    assert.equal(sql(`UPDATE public.ingestion_jobs SET status = 'failed', stage = 'finished', attempt_count = 3,
      completed_at = clock_timestamp(), error_details = '{"category":"non_retryable"}'::jsonb ${where} AND status = 'queued'`), 'UPDATE 1');
    const retry = collection + '/ingestion-jobs/' + job.job_id + '/retry';
    await call(retry, 401, { method: 'POST' });
    await call(retry, 404, { method: 'POST', token: outsider });
    sql(`INSERT INTO public.workspace_memberships (workspace_id, user_id, role)
         SELECT '${ws.id}', id, 'viewer' FROM public.users WHERE email = '${viewer.email}'`);
    await call(retry, 403, { method: 'POST', token: outsider });
    await call(retry, 409, { method: 'POST', token });
    checks.push('unauthenticated, foreign, viewer and permanent-failure retries denied');
    sql(`UPDATE public.ingestion_jobs SET error_details = '{"category":"max_attempts_exceeded"}'::jsonb ${where}`);
    await call(retry, 429, { method: 'POST', token });
    sql(`UPDATE public.ingestion_jobs SET completed_at = clock_timestamp() - interval '1 minute' ${where}`);
    checks.push('post-failure cooldown enforced');

    const catalog = page.waitForResponse(api + base);
    await page.reload();
    await catalog;
    await page.getByRole('button', { name: 'Collections & Documents', exact: true }).click();
    const retryButton = page.getByRole('button', { name: 'Retry indexing', exact: true });
    const started = Date.now();
    const [response, repeated] = await Promise.all([
      page.waitForResponse(item => item.url() === api + retry && item.request().method() === 'POST'),
      retryButton.click().then(() => call(retry, 202, { method: 'POST', token })),
    ]);
    assert.equal(response.status(), 202);
    assert.equal(repeated.job_id, job.job_id);
    assert.equal(sql(`SELECT status || ':' || attempt_count || ':' || max_attempts FROM public.ingestion_jobs ${where}`), 'queued:3:4');
    checks.push('browser retry and duplicate submission preserved one existing job');
    execFileSync('docker', ['unpause', 'citenza-phase10-worker']);
    paused = false;
    await page.locator('.document-row').filter({ hasText: 'Synthetic retry document' }).getByText('Ready', { exact: true }).waitFor({ timeout: 120000 });
    const readyMs = Date.now() - started;
    await call(retry, 409, { method: 'POST', token });
    await call(collection + '/documents/' + job.document_id, 200, { method: 'DELETE', token });
    await call(retry, 404, { method: 'POST', token });
    checks.push('real worker republished once, completed and deleted jobs could not be retried');
    fs.writeFileSync(output, JSON.stringify({ checks, readyMs, passed: true }, null, 2), { flag: 'wx' });
  } finally {
    if (paused) execFileSync('docker', ['unpause', 'citenza-phase10-worker']);
    if (token && collection) await call(collection, 200, { method: 'DELETE', token });
    await browser.close();
  }
}

main().catch(error => { console.error(error.message); process.exitCode = 1; });
