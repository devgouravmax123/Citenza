// Run against the real frontend, API and worker on disposable localhost data.
const assert = require('node:assert/strict');
const { execFileSync } = require('node:child_process');
const { chromium } = require(process.env.CITENZA_PLAYWRIGHT || 'playwright-core');

function syntheticPdf(name, pages) {
  const script = [
    'import fitz, json, sys',
    'doc = fitz.open()',
    'for heading, body in json.load(sys.stdin):',
    '    page = doc.new_page()',
    '    page.insert_text((60, 70), heading)',
    '    page.insert_text((60, 95), body)',
    'sys.stdout.buffer.write(doc.tobytes())',
  ].join('\n');
  const buffer = execFileSync(process.env.CITENZA_PYTHON || 'python', ['-c', script], { input: JSON.stringify(pages) });
  return { name: name + '.pdf', mimeType: 'application/pdf', buffer };
}

async function run() {
  const browser = await chromium.launch({ channel: 'chrome', headless: true, args: ['--disable-background-networking'] });
  try {
    const page = await browser.newPage();
    page.setDefaultTimeout(25000);
    await page.route('**/*', route => new URL(route.request().url()).hostname === '127.0.0.1'
      ? route.continue() : route.abort());
    const button = name => page.getByRole('button', { name, exact: true });
    async function post(path, click, status) {
      const [response] = await Promise.all([
        page.waitForResponse(r => r.url().endsWith(path) && r.request().method() === 'POST'), click(),
      ]);
      assert.equal(response.status(), status, path);
      return response.json();
    }
    async function upload(name, pages) {
      await page.locator('input[type=file]').setInputFiles(syntheticPdf(name, pages));
      const queued = await post('/guest/upload', () => button('Upload document').click(), 202);
      await page.locator('.document-row').filter({ hasText: name }).getByText('Ready', { exact: true })
        .waitFor({ timeout: 180000 });
      return queued.document_id;
    }
    async function ask(question, status = 200) {
      await page.getByLabel('Research question').fill(question);
      return post('/query', () => button('Ask question').click(), status);
    }

    await page.goto('http://127.0.0.1:5179');
    await post('/guest/session', () => button('Continue as Guest').click(), 201);
    await button('Collections & Documents').click();
    await page.getByLabel('Display Name').fill('Synthetic bench notes');
    await post('/guest/collections', () => button('Create Temporary Collection').click(), 201);
    const documentId = await upload('Sensor notes', [
      ['Abstract', 'We investigate thermal drift in ceramic sensors during repeated measurements.'],
      ['Limitations', 'Our study is limited to indoor measurements in controlled chambers.'],
    ]);
    await button('AI Research').click();
    const question = 'What is this research paper about?';
    const overview = await ask(question);
    assert.equal(overview.synthesis_status, 'FULLY_ANSWERED');
    assert.match(overview.answer_text, /thermal drift/i);
    assert(overview.claim_citations.length && overview.verified_excerpts.every(item => item.document_id === documentId));
    await page.getByRole('button', { name: /^Open citation / }).first().click();
    await page.keyboard.press('Escape');
    assert.match((await ask('What about its limitations?')).answer_text, /indoor/i);
    const location = await ask('Where were the measurements conducted?');
    assert(location.verified_excerpts.some(item => item.excerpt_text.includes('indoor measurements')));
    const factual = await ask('What setting is the study limited to?');
    assert.equal(factual.synthesis_status, 'FULLY_ANSWERED');
    assert.match(factual.answer_text, /indoor/i);
    const absent = await ask('What is the orbital launch date for the lunar shuttle?');
    assert.equal(absent.claim_citations.length, 0);

    await button('Advanced research').click();
    await page.getByRole('checkbox', { name: /Sensor notes/i }).check();
    await page.getByLabel('Research objective').fill(question);
    const research = await post('/research/v1', () => button('Run research').click(), 200);
    assert.equal(research.status, 'complete');
    assert(research.evidence.some(item => item.document_id === documentId && /thermal drift/i.test(item.excerpt)));

    await button('Collections & Documents').click();
    await upload('Optical bench', [['Purpose', 'The optical bench measures the alignment of fixed mirrors.']]);
    await button('AI Research').click();
    await button('Quick Ask').click();
    assert.match((await ask('Summarize this document', 400)).detail, /Several documents/i);
    const named = await ask('Summarize "Optical bench"');
    assert.match(named.answer_text, /alignment of fixed mirrors/i);
    console.log('Passed upload, indexing, cited overview, follow-up, fact, abstention, research and ambiguity.');
  } finally {
    await browser.close();
  }
}

run().catch(error => { console.error(error); process.exitCode = 1; });
