// The runner uses the actual Citenza UI and only loopback services.
const assert = require('node:assert/strict');
const { randomUUID } = require('node:crypto');
const fs = require('node:fs');
const path = require('node:path');
const { chromium } = require(process.env.CITENZA_PLAYWRIGHT || 'playwright-core');

const phase10 = process.env.CITENZA_BROWSER_PROFILE === 'phase10';
const base = `http://127.0.0.1:${phase10 ? 8195 : 8192}/api/v1`;
const website = `http://127.0.0.1:${phase10 ? 5179 : 5175}`;
const chooseButton = phase10 ? 'Choose files' : 'Choose document';
const [fixtures, output, scope] = process.argv.slice(2);
assert(fixtures && output, 'Pass the held-out fixture directory and a new JSON output path.');
assert(!scope || ['--only-member', '--only-guest', '--only-equation'].includes(scope), 'Unknown browser test scope.');

const cases = [
  ['native.pdf', 'How long are Juniper telemetry records retained?', '24 months', 'Page 1'],
  ['scanned.pdf', 'When must Juniper optical scans be reviewed?', 'seven days', 'Page 1 · OCR'],
  ['table.pdf', 'What is the Juniper retention in months in the table?', 'Retention (months): 24', 'table 1, row 2'],
  ['equations.pdf', 'What is Equation 2?', '(2)', 'Equation 2'],
  ['format.csv', 'What is the Juniper value for months?', 'Months: 24', 'CSV row 2'],
  ['format.md', 'How long are Juniper telemetry records retained?', '24 months', 'Line 3'],
  ['format.txt', 'How long are Juniper telemetry records retained?', '24 months', 'Line 3'],
  ['format.docx', 'How long are Juniper telemetry records retained?', '24 months', 'Paragraph 1'],
  ['format.pptx', 'How long are Juniper telemetry records retained?', '24 months', 'Slide 1'],
  ['format.xlsx', 'What is the Juniper value for months?', 'Months: 24', 'Retention · A2:B2'],
  ['corrupt.pdf', null, null, null],
];

async function request(route, expected, visitor, method = 'GET', body) {
  const response = await fetch(base + route, { method, signal: AbortSignal.timeout(30_000),
    headers: { ...(visitor && {'Authorization':'Bearer '+visitor.token}), ...(body && {'Content-Type':'application/json'}) },
    body: body ? JSON.stringify(body) : undefined });
  assert(expected.includes(response.status), `${route} returned ${response.status}`);
  return response;
}

async function localContext(browser) {
  const context = await browser.newContext({ viewport: { width: 1420, height: 950 } });
  await context.route('http{,s}://**/*', route => {
    const origin = new URL(route.request().url()).origin;
    return [website, new URL(base).origin].includes(origin) ? route.continue() : route.abort();
  });
  return context;
}

async function verifyMember(browser, observer, report) {
  const unique = randomUUID().replaceAll('-', '').slice(0, 12);
  const credentials = { email: `phase7-${unique}@example.com`, password: randomUUID() };
  const user = await (await request('/auth/signup', [201], null, 'POST', credentials)).json();
  report.user = user.id;
  const context = await localContext(browser);
  const page = await context.newPage();
  let member, collectionRoute;
  try {
    await page.goto(website);
    await page.getByRole('button', { name: 'Sign In', exact: true }).first().click();
    const dialog = page.getByRole('dialog');
    await dialog.getByLabel('Email', { exact: false }).fill(credentials.email);
    await dialog.getByLabel('Password', { exact: false }).fill(credentials.password);
    const [loggedIn] = await Promise.all([
      page.waitForResponse(r => r.url() === base + '/auth/login' && r.request().method() === 'POST'),
      dialog.getByRole('button', { name: 'Sign In', exact: true }).click(),
    ]);
    assert.equal(loggedIn.status(), 200);
    member = { token: (await loggedIn.json()).access_token };
    const spaces = await (await request('/workspaces', [200], member)).json();
    assert.deepEqual(spaces, []);
    const workspace = await (await request('/workspaces', [201], member, 'POST', {
      name: 'Phase 7 synthetic workspace', slug: 'phase7-' + unique,
    })).json();
    report.workspace = workspace.id;
    const collectionsRoute = '/workspaces/' + workspace.id + '/collections';
    const initial = await (await request(collectionsRoute, [200], member)).json();
    assert.deepEqual(initial, []);
    const name = 'Phase 7 synthetic member collection';
    const collection = await (await request(collectionsRoute, [201], member, 'POST', {
      id: 'phase7_' + unique, name,
    })).json();
    report.collection = collection.id;
    collectionRoute = collectionsRoute + '/' + collection.id;
    await page.reload();
    await page.getByRole('button', { name: 'Collections & Documents' }).click();
    await page.getByRole('button', { name, exact: true }).click();
    await page.getByRole('button', { name: chooseButton, exact: true }).waitFor();
    await page.locator('input[type=file]').setInputFiles(path.join(fixtures, 'format.csv'));
    await page.getByLabel('Document Title').fill('Synthetic authenticated CSV');
    const start = performance.now();
    const [saved] = await Promise.all([
      page.waitForResponse(r => r.url() === base + collectionRoute + '/upload' && r.request().method() === 'POST'),
      page.getByRole('button', { name: 'Upload document', exact: true }).click(),
    ]);
    assert.equal(saved.status(), 202);
    report.document = (await saved.json()).document_id;
    const documentRoute = collectionRoute + '/documents/' + report.document;
    await request(documentRoute + '/download', [401,403,404], observer);
    const original = await request(documentRoute + '/download', [200], member);
    assert.match(original.headers.get('Content-Type'), /^text\/csv/);
    assert.deepEqual(Buffer.from(await original.arrayBuffer()), fs.readFileSync(path.join(fixtures, 'format.csv')));
    const row = page.locator('.document-row').filter({ hasText: 'Synthetic authenticated CSV' });
    await row.getByText(/^(Ready|Failed)$/).waitFor({ timeout: 140_000 });
    assert.equal(await row.getByText(/^(Ready|Failed)$/).textContent(), 'Ready');
    report.visible_state_ms = Math.round(performance.now() - start);
    const query = 'What is the Juniper value for months?';
    await request('/query', [404], observer, 'POST', { collection_id: collection.id, query });
    const answer = await (await request('/query', [200], member, 'POST', { collection_id: collection.id, query })).json();
    assert(answer.verified_excerpts.some(e => e.excerpt_text.includes('Months: 24') && e.source_locator?.label.includes('CSV row 2')));
    await request(documentRoute, [200,202], member, 'DELETE');
    await request(documentRoute + '/download', [404], member);
    report.passed = true;
  } finally {
    if (member && collectionRoute) await request(collectionRoute, [200,202,404], member, 'DELETE');
    await context.close();
  }
}

async function main() {
  const browser = await chromium.launch({ channel: 'chrome', headless: true, args: ['--disable-background-networking'] });
  const observer = await (await request('/guest/session', [201], null, 'POST')).json();
  const result = { tests: [], zero_provider_requests: true };
  try {
    const selected = scope === '--only-member' ? [] : scope === '--only-equation' ? cases.filter(([name]) => name === 'equations.pdf') : cases;
    for (const [name, query, expected, location] of selected) {
      const context = await localContext(browser);
      const page = await context.newPage();
      page.setDefaultTimeout(32_000);
      const errors = [];
      page.on('pageerror', error => errors.push(error.name));
      let visitor;
      const report = { file: name };
      result.tests.push(report);
      async function post(route, status, action) {
        const [response] = await Promise.all([
          page.waitForResponse(r => r.url() === base + route && r.request().method() === 'POST'), action(),
        ]);
        assert.equal(response.status(), status, route);
        return response.json();
      }
      try {
        await page.goto(website);
        visitor = await post('/guest/session', 201, () => page.getByRole('button', { name: 'Continue as Guest' }).click());
        report.session = visitor.session_id;
        assert.deepEqual(await (await request('/guest/collections', [200], visitor)).json(), []);
        await page.getByRole('button', { name: 'Collections & Documents' }).click();
        await page.getByLabel('Display Name').fill('Phase 7 synthetic ' + name);
        const collection = await post('/guest/collections', 201, () => page.getByRole('button', { name: 'Create Temporary Collection' }).click());
        report.collection = collection.id;
        await page.getByRole('button', { name: chooseButton, exact: true }).waitFor();
        await page.locator('input[type=file]').setInputFiles(path.join(fixtures, name));
        await page.getByLabel('Document Title').fill('Synthetic ' + name);
        const start = performance.now();
        const uploaded = await post('/guest/upload', 202, () => page.getByRole('button', { name: 'Upload document', exact: true }).click());
        report.document = uploaded.document_id;
        assert.equal(uploaded.status, 'queued');
        await request('/guest/documents/' + report.document + '/download', [404], observer);
        const row = page.locator('.document-row').filter({ hasText: 'Synthetic ' + name });
        await row.getByText(/^(Ready|Failed)$/).waitFor({ timeout: 140_000 });
        assert.equal(await row.getByText(/^(Ready|Failed)$/).textContent(), query ? 'Ready' : 'Failed', name);
        report.visible_state_ms = Math.round(performance.now() - start);
        if (!query) {
          assert.match(await page.locator('body').innerText(), /worker could not read this file/i);
          assert.equal((await (await request('/guest/documents', [200], visitor)).json())[0].is_published, false);
          report.failed_without_publication = true;
        } else {
          await request('/query', [404], observer, 'POST', { collection_id: collection.id, query });
          await page.getByRole('button', { name: 'AI Research', exact: true }).click();
          await page.getByLabel('Research question').fill(query);
          const answer = await post('/query', 200, () => page.getByRole('button', { name: 'Ask question' }).click());
          const evidence = answer.verified_excerpts.find(x => x.document_id === uploaded.document_id && x.excerpt_text.includes(expected));
          assert(evidence, 'Expected passage absent for '+name);
          assert(evidence.source_locator?.label.includes(location), 'Source locator mismatch for '+name);
          if (!name.endsWith('.pdf')) assert.equal(evidence.page_start, null);
          report.answer_status = answer.synthesis_status;
          report.verified_passage = true;
          report.claim_citations = answer.claim_citations.reduce((sum, claim) => sum + (claim.citations?.length || 0), 0);
          if (name === 'equations.pdf' || name === 'table.pdf') {
            assert(answer.answer_text?.includes(expected), 'Expected exact answer absent for ' + name);
            assert(answer.claim_citations.some(claim => claim.citations?.some(citation =>
              citation.source_chunk_id === evidence.source_chunk_id)), 'Expected claim citation absent for ' + name);
          }
          const panel = page.getByRole('complementary', { name: 'Supporting sources' });
          if (answer.verified_excerpts.length > 1) {
            await panel.getByRole('combobox', { name: 'Selected source' }).selectOption(String(answer.verified_excerpts.indexOf(evidence)));
          }
          await panel.getByText(location, { exact: false }).filter({ visible: true }).first().waitFor();
          if (name === 'scanned.pdf') {
            assert(evidence.source_locator.confidence > 0);
            await page.getByRole('button', { name: 'Preview cited page' }).click();
            await page.getByRole('dialog').getByText('Cited page 1').waitFor();
            await page.getByRole('link', { name: 'Open cited page' }).waitFor();
            await page.getByRole('button', { name: 'Close PDF preview' }).click();
            report.original_preview = true;
          }
        }
        page.once('dialog', dialog => dialog.accept());
        const ended = await post('/guest/session/terminate', 200, () => page.getByRole('button', { name: 'End Session', exact: true }).click());
        assert(!ended.is_active);
        await request('/guest/documents/' + report.document + '/download', [401,403], visitor);
        report.revoked = true;
        assert.deepEqual(errors, []);
        console.log(name, report.visible_state_ms + 'ms', report.answer_status || 'failed as expected');
      } finally {
        if (visitor && !report.revoked) await request('/guest/session/terminate', [200,401,403], visitor, 'POST');
        await context.close();
      }
    }
    if (scope !== '--only-guest' && scope !== '--only-equation') {
      result.authenticated = {};
      await verifyMember(browser, observer, result.authenticated);
    }
    result.passed = true;
  } finally {
    try { await request('/guest/session/terminate', [200], observer, 'POST'); }
    finally {
      await browser.close();
      fs.writeFileSync(output, JSON.stringify(result, null, 2), { flag: 'wx' });
    }
  }
}

main().catch(error => { console.error(error.message); process.exitCode = 1; });
