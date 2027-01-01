// Run against a disposable local stack in AI_MODE=local. Requires Node 24 and Chromium. Pass --headed for desktop verification.
import assert from 'node:assert/strict';
import { spawn } from 'node:child_process';
import { randomUUID } from 'node:crypto';
import { mkdir, mkdtemp, readFile, rm, writeFile } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { once } from 'node:events';
import { setTimeout as delay } from 'node:timers/promises';

const [chromePath, origin] = process.argv.slice(2);
const verifyChat = process.argv.includes('--stream-chat');
const verifyCollaboration = process.argv.includes('--collaboration');
const verifyReviews = process.argv.includes('--reviews');
const verifyArabicShare = process.argv.includes('--sharing-ar');
const calculationBatch = process.argv.includes('--spreadsheet-calcs-a') ? 'a'
  : process.argv.includes('--spreadsheet-calcs-b') ? 'b' : null;
const verifyWorkbook = process.argv.includes('--spreadsheet-compare');
const verifySpreadsheet = process.argv.includes('--spreadsheet') || calculationBatch !== null || verifyWorkbook;
const verifyAuth = process.argv.includes('--auth');
const syntheticScreening = process.env.DOCUMENT_SCREENING_MODE === 'synthetic-local';
const verifyComposer = process.argv.includes('--composer');
const verifyModels = process.argv.includes('--models');
const probeOldModelCatalog = process.argv.includes('--model-catalog-baseline');
const verifyInteractions = process.argv.includes('--interactions');
const verifyStreamFaults = process.argv.includes('--stream-faults');
const verifyDownload = process.argv.includes('--original-downloads');
const originalName = 'سياسة العمل 100%.txt';
const originalText = 'Annual leave is 25 days. Arabic text: الإجازة السنوية. <b>plain text</b>';
const comparisonWorkbook = verifyWorkbook
  ? (await readFile(new URL('../samples/spreadsheet-acceptance.xlsx', import.meta.url))).toString('base64') : '';
assert(chromePath && origin, 'Provide the Chrome executable and local disposable frontend URL.');
assert.match(origin, /^http:\/\/127\.0\.0\.1:\d+$/);
const headless = !process.argv.includes('--headed');
const profile = await mkdtemp(join(tmpdir(), 'knowledge-preview-'));
const browser = spawn(chromePath, [...(headless ? ['--headless=new', '--disable-gpu'] : []), '--no-first-run', '--remote-debugging-pipe',
  '--no-default-browser-check', '--user-data-dir=' + profile, 'about:blank'],
{ stdio: ['ignore', 'ignore', 'ignore', 'pipe', 'pipe'] });
let requestId = 0;
let buffered = '';
const pending = new Map();
const eventHandlers = new Map();
const exited = once(browser, 'exit');
browser.stdio[4].setEncoding('utf8').on('data', chunk => {
  buffered += chunk;
  let end;
  while ((end = buffered.indexOf('\0')) !== -1) {
    const { id, result, error, method, params } = JSON.parse(buffered.slice(0, end));
    buffered = buffered.slice(end + 1);
    pending.get(id)?.(result, error);
    eventHandlers.get(method)?.(params);
  }
});
function command(method, params = {}, sessionId) {
  const id = ++requestId;
  return new Promise((resolve, reject) => {
    const timer = setTimeout(() => {
      pending.delete(id);
      reject(new Error('Chrome did not answer ' + method));
    }, 30000);
    pending.set(id, (result, error) => {
      clearTimeout(timer);
      pending.delete(id);
      error ? reject(new Error(error.message)) : resolve(result);
    });
    browser.stdio[3].write(JSON.stringify({ id, method, params, sessionId }) + '\0');
  });
}

try {
  const { targetId } = await command('Target.createTarget', { url: 'about:blank' });
  const { sessionId } = await command('Target.attachToTarget', { targetId, flatten: true });
  const send = (method, params) => command(method, params, sessionId);
  const screenshot = async name => {
    if (!process.env.PREVIEW_SCREENSHOTS) return;
    await mkdir(process.env.PREVIEW_SCREENSHOTS, { recursive: true });
    await evaluate(`Promise.allSettled(document.getAnimations()
      .filter(animation => animation.playState === 'running' && animation.effect?.getTiming().iterations !== Infinity)
      .map(animation => animation.finished)).then(() => true)`);
    const { data } = await send('Page.captureScreenshot', { format: 'png', captureBeyondViewport: false });
    await writeFile(join(process.env.PREVIEW_SCREENSHOTS, name + '.png'), Buffer.from(data, 'base64'));
  };
  async function evaluate(expression) {
    const response = await send('Runtime.evaluate', { expression, awaitPromise: true, returnByValue: true });
    if (response.exceptionDetails) {
      throw new Error(response.exceptionDetails.exception?.description || response.result.description || response.exceptionDetails.text);
    }
    return response.result.value;
  }
  async function waitFor(expression, message) {
    for (let attempt = 0; attempt < 150; attempt++) {
      if (await evaluate(expression)) return;
      await delay(200);
    }
    throw new Error(message);
  }
  const identity = randomUUID();
  const password = randomUUID();
  await send('Page.enable');
  await send('Page.navigate', { url: origin });
  await waitFor('Boolean(document.querySelector(".authCard form"))', 'The sign-in form did not load');
  const fixture = await evaluate(`(async () => {
    const send = async (path, options) => {
      let response;
      try {
        response = await fetch('/api' + path, { ...options, signal: AbortSignal.timeout(8000) });
      } catch (error) {
        throw new Error('Fixture request ' + path + ' failed: ' + error.name);
      }
      if (!response.ok) throw new Error(path + ' returned ' + response.status);
      return response.json();
    };
    const json = { 'Content-Type': 'application/json', Accept: 'application/json' };
    const account = await send('/register', { method: 'POST', headers: json, body: JSON.stringify({
      name: 'Preview accessibility', email: 'preview-${identity}@example.com',
      password: '${password}', password_confirmation: '${password}',
    }) });
    const headers = { Authorization: 'Bearer ' + account.token, Accept: 'application/json' };
    const models = await send('/models', { headers });
    if (models.length !== 1 || models[0].id !== 'local-excerpts') {
      throw new Error('The browser test requires a disposable AI_MODE=local stack.');
    }
    const form = new FormData();
    form.append('file', new File([${verifySpreadsheet ? JSON.stringify('Department,Revenue,Note,Date,Costs,Units,Currency\nSales,10.25,"Annual leave is 25 days. Arabic text: الإجازة السنوية. <b>plain text</b>",2026-01-01,2,1,USD\nSales,12.75,Reviewed,2026-02-01,3,3,USD\nOps,4.00,Reviewed,2026-01-03,1,1,USD\n') : JSON.stringify('Annual leave is 25 days. Arabic text: الإجازة السنوية. <b>plain text</b>')}],
      ${verifySpreadsheet ? "'policy.csv', { type: 'text/csv' }" : JSON.stringify(verifyDownload ? originalName : 'policy.txt') + ", { type: 'text/plain' }"}));
    const document = await send('/documents', { method: 'POST', headers, body: form });
    const deadline = performance.now() + 18000;
    while (performance.now() < deadline) {
      const state = await send('/documents/' + document.id, { headers });
      if (state.status === 'ready') {
        if (${verifyAuth} && (state.screening_state !== ${JSON.stringify(syntheticScreening ? 'unverified' : 'clean')} ||
            state.screening_eligible !== true)) {
          throw new Error('Ready document does not match the expected screening policy');
        }
        sessionStorage.setItem('knowledge-token', account.token);
        if (${verifyWorkbook}) {
          const workbook = new FormData();
          const content = Uint8Array.from(atob(${JSON.stringify(comparisonWorkbook)}), value => value.charCodeAt(0));
          workbook.append('file', new File([content], 'comparison.xlsx', { type: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet' }));
          const comparison = await send('/documents', { method: 'POST', headers, body: workbook });
          let ready = false;
          for (let attempt = 0; attempt < 40; attempt++) {
            const state = await send('/documents/' + comparison.id, { headers });
            if (state.status === 'failed') throw new Error('Comparison workbook indexing failed.');
            if (state.status === 'ready') { ready = true; break; }
            await new Promise(resolve => setTimeout(resolve, 500));
          }
          if (!ready) throw new Error('Comparison workbook indexing did not finish.');
        }
        if (${verifyModels}) {
          const organization = await send('/organizations', { method: 'POST', headers: { ...headers, ...json },
            body: JSON.stringify({ name: 'Model policy fixture' }) });
          return { organization: organization.id, document: document.id };
        }
        if (!${verifyCollaboration || verifyReviews || verifyArabicShare}) return true;
        const member = await send('/register', { method: 'POST', headers: json, body: JSON.stringify({
          name: 'Synthetic reviewer', email: 'reviewer-${identity}@example.com',
          password: '${password}', password_confirmation: '${password}',
        }) });
        if (${verifyReviews}) sessionStorage.setItem('review-fixture-token', member.token);
        const authorizedJson = { ...headers, ...json };
        const organization = await send('/organizations', { method: 'POST', headers: authorizedJson,
          body: JSON.stringify({ name: 'Collaboration fixture' }) });
        const status = await fetch('/api/organizations/' + organization.id + '/members', {
          method: 'POST', headers: authorizedJson, body: JSON.stringify({ user_id: member.user.id, role: 'member' }),
        });
        if (status.status !== 204) throw new Error('Unable to prepare workspace membership');
        const answer = await send('/chat', { method: 'POST', headers: { ...authorizedJson, 'X-Organization-Id': organization.id },
          body: JSON.stringify({ question: 'What can you do?', document_ids: [] }) });
        return { organization: organization.id, conversation: answer.conversation_id };
      }
      if (state.status === 'failed') throw new Error('Fixture indexing failed.');
      await new Promise(resolve => setTimeout(resolve, 500));
    }
    return false;
  })()`);
  assert(fixture, 'Fixture indexing did not finish.');
  const modelFixture = { turns: [], removeGemini: false, catalogFailure: null };
  if (verifyModels) {
    const openai = { id: 'gpt-4.1-mini', label: 'gpt-4.1-mini' };
    const gemini = { id: 'gemini/gemini-3.1-flash-lite', label: 'Gemini · gemini-3.1-flash-lite' };
    eventHandlers.set('Fetch.requestPaused', ({ requestId, request }) => {
      const isCatalog = new URL(request.url).pathname === '/api/models';
      let fixture;
      if (isCatalog) fixture = modelFixture.catalogFailure?.body ?? (modelFixture.removeGemini ? [openai] : [openai, gemini]);
      else {
        const turn = JSON.parse(request.postData);
        modelFixture.turns.push(turn);
        fixture = modelFixture.removeGemini && turn.model === gemini.id ? { type: 'error', status: 502, code: 'provider_model_unavailable' }
          : { type: 'final', answer: { answer: 'Synthetic model result.', conversation_id: 1,
            assistant_message_id: modelFixture.turns.length, model: turn.model === gemini.id ? 'gemini/actual-fixture' : openai.id } };
      }
      void send('Fetch.fulfillRequest', { requestId, responseCode: isCatalog ? modelFixture.catalogFailure?.status ?? 200 : 200,
        responseHeaders: [{ name: 'content-type', value: isCatalog ? 'application/json' : 'application/x-ndjson' }],
        body: Buffer.from(JSON.stringify(fixture) + '\n').toString('base64') });
    });
    await send('Fetch.enable', { patterns: [{ urlPattern: '*/api/models' }, { urlPattern: '*/api/chat/stream' }] });
  }
  await send('Page.reload');
  await waitFor('Boolean(document.querySelector(".workspaceNav"))', 'Workspace navigation missing');
  await evaluate(`[...document.querySelectorAll('.workspaceNav button')].find(el => el.textContent === 'Documents').click()`);
  await waitFor(`[...document.querySelectorAll('button')].some(el => el.textContent === 'Preview document')`, 'Preview action missing');
  await evaluate(`(() => {
    const card = [...document.querySelectorAll('.document')].find(el => el.textContent.includes(${JSON.stringify(verifySpreadsheet ? 'policy.csv' : verifyDownload ? originalName : 'policy.txt')}));
    const opener = [...card.querySelectorAll('button')].find(el => el.textContent === 'Preview document');
    opener.focus();
    opener.click();
  })()`);
  await waitFor(`document.querySelector('dialog[open]')?.textContent.includes('25 days')`, 'Preview text did not load');
  assert.equal(await evaluate('document.activeElement.textContent'), 'Document preview');
  await send('Input.dispatchKeyEvent', { type: 'keyDown', key: 'Tab', code: 'Tab', windowsVirtualKeyCode: 9 });
  await send('Input.dispatchKeyEvent', { type: 'keyUp', key: 'Tab', code: 'Tab', windowsVirtualKeyCode: 9 });
  assert.equal(await evaluate('document.activeElement.textContent'), 'Close preview');
  assert.equal(await evaluate(`document.querySelector('dialog p[dir="auto"]').textContent.includes('<b>plain text</b>')`), true);
  assert.equal(await evaluate(`document.querySelector('dialog p[dir="auto"] b') === null`), true);
  const widths = [320, 390, 768, 1280, 1440];
  for (const width of widths) {
    await send('Emulation.setDeviceMetricsOverride', { width, height: 800, deviceScaleFactor: 1, mobile: false });
    const fits = await evaluate(`(() => {
      const rect = document.querySelector('dialog[open]').getBoundingClientRect();
      return rect.left >= 0 && rect.right <= innerWidth && document.documentElement.scrollWidth <= innerWidth;
    })()`);
    assert(fits, 'Preview viewport overflow at ' + width);
  }
  await send('Input.dispatchKeyEvent', { type: 'keyDown', key: 'Escape', code: 'Escape', windowsVirtualKeyCode: 27 });
  await send('Input.dispatchKeyEvent', { type: 'keyUp', key: 'Escape', code: 'Escape', windowsVirtualKeyCode: 27 });
  await waitFor(`document.querySelector('dialog[open]') === null`, 'Escape did not dismiss the preview');
  assert.equal(await evaluate('document.activeElement.textContent'), 'Preview document');
  if (verifyDownload) {
    const control = (container, label) =>
      `Array.from(document.querySelectorAll(${JSON.stringify(container + ' button')})).find(button => button.textContent.trim() === ${JSON.stringify(label)})`;
    const click = async (container, label) => {
      const button = control(container, label);
      await waitFor(`Boolean(${button})`, 'Missing download workflow control: ' + label);
      await evaluate(`${button}.click()`);
    };
    const download = async (slot, container, label, key) => {
      const directory = join(profile, slot);
      await mkdir(directory);
      await command('Browser.setDownloadBehavior', { behavior: 'allow', downloadPath: directory });
      const button = control(container, label);
      await waitFor(`Boolean(${button})`, 'Original download action unavailable in ' + slot);
      assert(await evaluate(`${button}.focus(); document.activeElement === (${button})`), 'Download button did not receive focus');
      const code = key === ' ' ? 'Space' : 'Enter';
      const windowsVirtualKeyCode = key === ' ' ? 32 : 13;
      await send('Input.dispatchKeyEvent', { type: 'keyDown', key, code, windowsVirtualKeyCode, text: key === ' ' ? ' ' : '\r' });
      await send('Input.dispatchKeyEvent', { type: 'keyUp', key, code, windowsVirtualKeyCode });
      let downloaded;
      for (let attempt = 0; attempt < 150; attempt++) {
        downloaded = await readFile(join(directory, originalName)).catch(error => {
          if (error.code !== 'ENOENT') throw error;
        });
        if (downloaded) break;
        await delay(200);
      }
      assert(downloaded, 'Original file was not saved in ' + slot + ': ' +
        await evaluate(`Array.from(document.querySelectorAll('[role="alert"]'), el => el.textContent).join(' ')`));
      assert.deepEqual(downloaded, Buffer.from(originalText), 'Original bytes changed in ' + slot);
    };
    await download('english-list', '.documentGrid:not(.documentTiles) .document', 'Download original', 'Enter');
    await click('.workspaceMain', 'Grid view');
    await download('english-grid', '.documentTiles .document', 'Download original', ' ');
    const chooseLanguage = async (locale, direction) => {
      await evaluate(`(() => {
        const select = document.querySelector('header .profileMenu select');
        select.closest('details').open = true;
        select.value = ${JSON.stringify(locale)};
        select.dispatchEvent(new Event('change', { bubbles: true }));
      })()`);
      await waitFor(`document.documentElement.dir === ${JSON.stringify(direction)}`, 'Workspace language did not change');
      await evaluate("document.querySelector('header .profileMenu select').closest('details').open = false");
    };
    await chooseLanguage('ar', 'rtl');
    await click('.documentGrid', 'معاينة المستند');
    await send('Emulation.setDeviceMetricsOverride', { width: 390, height: 800, deviceScaleFactor: 1, mobile: false });
    await download('arabic-preview', 'dialog[open]', 'تنزيل الملف الأصلي', 'Enter');
    console.log(JSON.stringify({ originalDownload: ['English list with Enter', 'English grid with Space', 'Arabic RTL preview with Enter'], exactBytes: true, unicodeFilename: true }));
    await send('Input.dispatchKeyEvent', { type: 'keyDown', key: 'Escape', code: 'Escape', windowsVirtualKeyCode: 27 });
    await send('Input.dispatchKeyEvent', { type: 'keyUp', key: 'Escape', code: 'Escape', windowsVirtualKeyCode: 27 });
    await waitFor("!document.querySelector('dialog[open]')", 'Download preview did not close');
    await send('Emulation.setDeviceMetricsOverride', { width: 1440, height: 800, deviceScaleFactor: 1, mobile: false });
    await chooseLanguage('en', 'ltr');
  }
  if (verifyCollaboration || verifyReviews || verifyArabicShare) {
    const click = async label => {
      const selector = `[...document.querySelectorAll('button')].find(el => el.textContent.trim() === ${JSON.stringify(label)} && !el.disabled && el.getClientRects().length)`;
      await waitFor(`Boolean(${selector})`, 'Control unavailable: ' + label);
      await evaluate(`${selector}.click()`);
    };
    const setField = (selector, value, type = 'HTMLInputElement') => evaluate(`(() => {
      const input = document.querySelector(${JSON.stringify(selector)});
      Object.getOwnPropertyDescriptor(${type}.prototype, 'value').set.call(input, ${JSON.stringify(value)});
      input.dispatchEvent(new Event('input', { bubbles: true }));
    })()`);
    await waitFor(`[...document.querySelectorAll('option')].some(option => option.value === ${JSON.stringify(fixture.organization)})`, 'Workspace selector missing fixture');
    await evaluate(`(() => { const option = [...document.querySelectorAll('option')].find(item => item.value === ${JSON.stringify(fixture.organization)});
      option.parentElement.value = option.value; option.parentElement.dispatchEvent(new Event('change', { bubbles: true })); })()`);
    await click('Conversations');
    await click('What can you do?');
    await click('Conversations');
    if (verifyArabicShare) {
      await evaluate(`(() => {
        document.querySelectorAll('header .profileMenu summary')[2].click();
        const select = document.querySelector('header details[open] select');
        select.value = 'ar';
        select.dispatchEvent(new Event('change', { bubbles: true }));
      })()`);
      await waitFor(`document.documentElement.lang === 'ar'`, 'Sharing interface did not load Arabic');
      await evaluate(`document.querySelector('header details[open]')?.removeAttribute('open')`);
    }
    const shareLabel = verifyArabicShare ? 'مشاركة مع Synthetic reviewer' : 'Share with Synthetic reviewer';
    const shareAlert = verifyArabicShare ? 'الخادم غير متاح حاليًا. حاول مجددًا بعد قليل.' : 'The server is unavailable. Try again shortly.';
    const shareSuccess = verifyArabicShare ? 'تمت مشاركة المحادثة.' : 'Conversation shared.';
    await click(verifyArabicShare ? 'إدارة مشاركة المحادثة الحالية' : 'Manage sharing for current conversation');
    await click(verifyArabicShare ? 'البحث عن الأعضاء' : 'Find members');
    if (verifyReviews || verifyArabicShare) {
      await send('Network.enable');
      const network = { latency: 0, downloadThroughput: -1, uploadThroughput: -1 };
      await send('Network.emulateNetworkConditions', { offline: true, ...network });
      try {
        await click(shareLabel);
        await waitFor(`document.querySelector('dialog[open] [role="alert"]')?.textContent === ${JSON.stringify(shareAlert)}`,
          'Failed share did not show recovery feedback');
      } finally {
        await send('Network.emulateNetworkConditions', { offline: false, ...network });
      }
    }
    await click(shareLabel);
    if (verifyReviews || verifyArabicShare) {
      await waitFor(`document.querySelector('dialog[open] [role="status"]')?.textContent === ${JSON.stringify(shareSuccess)}`, 'Share retry did not complete');
      console.log(JSON.stringify({ sharingOfflineErrorAndRetry: true, locale: verifyArabicShare ? 'ar' : 'en' }));
    }
    await click(verifyArabicShare ? 'إغلاق المشاركة' : 'Close sharing');
    if (verifyReviews) {
      async function dismissDialog() {
        await send('Input.dispatchKeyEvent', { type: 'keyDown', key: 'Escape', code: 'Escape', windowsVirtualKeyCode: 27 });
        await send('Input.dispatchKeyEvent', { type: 'keyUp', key: 'Escape', code: 'Escape', windowsVirtualKeyCode: 27 });
        await waitFor(`!document.querySelector('dialog[open]')`, 'Dialog did not close');
      }
      async function switchAccount(storageKey) {
        await evaluate(`sessionStorage.setItem('knowledge-token', sessionStorage.getItem(${JSON.stringify(storageKey)})); true`);
        await send('Page.reload');
        await waitFor(`[...document.querySelectorAll('option')].some(option => option.value === ${JSON.stringify(fixture.organization)})`, 'Review workspace missing');
        await evaluate(`(() => { const option = [...document.querySelectorAll('option')].find(item => item.value === ${JSON.stringify(fixture.organization)});
          option.parentElement.value = option.value; option.parentElement.dispatchEvent(new Event('change', { bubbles: true })); })()`);
      }
      await evaluate(`sessionStorage.setItem('review-owner-token', sessionStorage.getItem('knowledge-token')); true`);
      await click('Request conversation review');
      await waitFor(`Boolean(document.querySelector('dialog[open] input[type="text"], dialog[open] input:not([type])'))`, 'Review picker did not open');
      await setField('dialog[open] input:not([type])', 'Synthetic');
      await click('Find reviewers');
      await click('Add Synthetic reviewer');
      await click('Send review request');
      await waitFor(`document.querySelector('dialog[open]')?.textContent.includes('Pending review')`, 'Request was not recorded');
      await dismissDialog();
      await click('Conversations');
      await click('Discuss current conversation');
      await click('Load discussion');
      await waitFor(`Boolean(document.querySelector('dialog[open] textarea'))`, 'Comment input missing');
      await setField('dialog[open] textarea', 'Please review this example.', 'HTMLTextAreaElement');
      await setField('dialog[open] input', 'Synthetic');
      await click('Find eligible members');
      await click('Synthetic reviewer');
      await click('Post comment');
      await waitFor(`document.querySelector('dialog[open] article')?.textContent.includes('@Synthetic reviewer')`, 'Mention was not posted');
      await switchAccount('review-fixture-token');
      await click('Reviews');
      await click('My assigned reviews');
      await waitFor(`[...document.querySelectorAll('main button')].some(button => button.textContent.trim() === 'What can you do?')`, 'Assigned review was not listed');
      const bell = `[...document.querySelectorAll('header summary')].find(el => el.textContent.trim() === 'Notifications (4)')`;
      await waitFor(`Boolean(${bell})`, 'Unread review count unavailable');
      await evaluate(`${bell}.click()`);
      await click('Open notification center');
      const activityPreference = `[...document.querySelectorAll('dialog[open] label')].find(el => el.textContent.includes('Receive other workspace activity notifications'))?.querySelector('input')`;
      await waitFor(`Boolean(${activityPreference}) && !(${activityPreference}).disabled`, 'Activity preference unavailable');
      await evaluate(`${activityPreference}.click()`);
      await waitFor(`(${activityPreference})?.checked === false && !(${activityPreference})?.disabled`, 'Activity preference did not save');
      await evaluate(`${activityPreference}.click()`);
      await waitFor(`(${activityPreference})?.checked && !(${activityPreference})?.disabled`, 'Activity preference did not restore');
      await click('Mark all as read');
      await waitFor(`[...document.querySelectorAll('header summary')].some(el => el.textContent.trim() === 'Notifications')`, 'Unread count did not clear');
      await click('A conversation was shared with you');
      await waitFor(`document.querySelector('section[aria-label="Shared conversation"]')?.textContent.includes('Read-only snapshot')`, 'Share notice did not open the snapshot');
      await click('Close shared conversation');
      await evaluate(`[...document.querySelectorAll('header summary')].find(el => el.textContent.trim() === 'Notifications').click()`);
      await click('Open notification center');
      await click('You were mentioned in a discussion');
      await click('Load discussion');
      await waitFor(`document.querySelector('dialog[open] article')?.textContent.includes('Please review this example.')`, 'Mention link did not open the discussion');
      await dismissDialog();
      const readBell = `[...document.querySelectorAll('header summary')].find(el => el.textContent.trim() === 'Notifications')`;
      await waitFor(`Boolean(${readBell})`, 'Notification bell unavailable');
      await evaluate(`${readBell}.click()`);
      await click('Open notification center');
      await click('You were assigned a review');
      await click('Start review');
      await click('Approve');
      await waitFor(`document.querySelector('dialog[open] [role="status"]')?.textContent.includes('Approved')`, 'Reviewer decision missing');
      await switchAccount('review-owner-token');
      await click('Conversations');
      await click('What can you do?');
      await click('Conversations');
      await click('Manage sharing for current conversation');
      await click('Find members');
      await click('Revoke access for Synthetic reviewer');
      await waitFor(`document.querySelector('dialog[open]')?.textContent.includes('Share with Synthetic reviewer')`, 'Share remained active after revocation');
      await switchAccount('review-fixture-token');
      await evaluate(`sessionStorage.removeItem('review-owner-token'); sessionStorage.removeItem('review-fixture-token'); true`);
      await click('Reviews');
      await click('My assigned reviews');
      await waitFor(`document.querySelector('main')?.textContent.includes('No reviews in this list.')`, 'Revoked assignment was still visible');
      const revokedBell = `[...document.querySelectorAll('header summary')].find(el => el.textContent.trim() === 'Notifications (1)')`;
      await waitFor(`Boolean(${revokedBell})`, 'Expected only one unread revocation notice');
      await evaluate(`${revokedBell}.click()`);
      await waitFor(`document.querySelector('header details[open]')?.textContent.includes('A conversation share ended')`, 'Revocation notice did not appear');
      assert.equal(await evaluate(`[...document.querySelectorAll('header details[open] li button')].length`), 0);
      console.log(JSON.stringify({ reviewAssignment: true, recipientLists: true, reviewerApproval: true, reviewInbox: true,
        mentionInbox: true, shareInbox: true, notificationPreference: true, recipientRevocation: true }));
    } else if (!verifyArabicShare) {
    await click('Discuss current conversation');
    await click('Load discussion');
    await waitFor(`Boolean(document.querySelector('dialog[open] textarea'))`, 'Comment input missing');
    await setField('dialog[open] textarea', 'Please check this answer.', 'HTMLTextAreaElement');
    await setField('dialog[open] input', 'Synthetic');
    await click('Find eligible members');
    await click('Synthetic reviewer');
    await click('Post comment');
    await waitFor(`document.querySelector('dialog[open] article')?.textContent.includes('@Synthetic reviewer')`, 'Mention not attached');
    await click('Resolve thread');
    await waitFor(`document.querySelector('dialog[open] article')?.textContent.includes('Resolved')`, 'Thread was not resolved');
    await click('Load discussion history');
    await waitFor(`document.querySelector('[aria-label="Discussion history"]')?.textContent.includes('resolved')`, 'History did not show resolution');
    console.log(JSON.stringify({ sharingDialog: true, conversationDiscussion: true, mention: true, resolutionHistory: true }));
    }
  }
  if (verifySpreadsheet) {
    const chartType = kind => evaluate(`(() => {
      const select = document.querySelector('.spreadsheetChart select');
      select.value = ${JSON.stringify(kind)};
      select.dispatchEvent(new Event('change', { bubbles: true }));
    })()`);
    const setInput = (selector, value) => evaluate(`(() => {
      const input = document.querySelector(${JSON.stringify(selector)});
      Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(input, ${JSON.stringify(value)});
      input.dispatchEvent(new Event('input', { bubbles: true }));
    })()`);
    await evaluate(`[...document.querySelectorAll('.workspaceNav button')].find(el => el.textContent === 'Spreadsheet analytics').click()`);
    await waitFor(`Boolean([...document.querySelectorAll('select option')].find(el => el.textContent === 'policy.csv'))`, 'Spreadsheet missing');
    await evaluate(`(() => {
      const option = [...document.querySelectorAll('select option')].find(el => el.textContent === 'policy.csv');
      const select = option.closest('select');
      select.value = option.value;
      select.dispatchEvent(new Event('change', { bubbles: true }));
    })()`);
    await evaluate(`[...document.querySelectorAll('button')].find(el => el.textContent === 'Load sheet').click()`);
    await waitFor(`document.querySelector('table')?.textContent.includes('10.25')`, 'Spreadsheet preview rows missing');
    if (!calculationBatch && !verifyWorkbook) {
      await evaluate(`(() => {
        const input = document.querySelector('input[placeholder="Total Revenue by Department"]');
        Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(input, 'Total Revenue by Department');
        input.dispatchEvent(new Event('input', { bubbles: true }));
      })()`);
      await evaluate(`[...document.querySelectorAll('button')].find(el => el.textContent === 'Analyze').click()`);
      await waitFor(`[...document.querySelectorAll('td')].some(el => el.textContent === '23.00')`, 'Spreadsheet calculated result missing');
      assert.equal(await evaluate(`Boolean(document.querySelector('meter[aria-label="Absolute value for Sales"]'))`), true);
      assert.equal(await evaluate(`document.querySelectorAll('.spreadsheetPlot rect').length`), 2);
      await evaluate(`(() => { const button = [...document.querySelectorAll('button')].find(el => el.textContent === 'Open large chart'); button.focus(); button.click(); })()`);
      await waitFor(`document.querySelector('.chartDialog[open] td')?.textContent === '23.00' ||
        [...document.querySelectorAll('.chartDialog[open] td')].some(el => el.textContent === '23.00')`, 'Large chart did not expose exact values');
      await screenshot('spreadsheet-chart');
      await send('Input.dispatchKeyEvent', { type: 'keyDown', key: 'Escape', code: 'Escape', windowsVirtualKeyCode: 27 });
      await send('Input.dispatchKeyEvent', { type: 'keyUp', key: 'Escape', code: 'Escape', windowsVirtualKeyCode: 27 });
      await waitFor(`!document.querySelector('.chartDialog[open]') && document.activeElement?.textContent === 'Open large chart'`, 'Large chart did not restore focus');
      await setInput('.resultFilter input', 'Ops');
      await waitFor(`[...document.querySelectorAll('[aria-label="Spreadsheet analysis results"] tbody td:first-of-type')].map(el => el.textContent).join() === '4.00'`,
        'Table filter changed the wrong rows');
      await chartType('pie');
      await waitFor(`Boolean(document.querySelector('.spreadsheetPie:not(.spreadsheetDonut)'))`, 'Pie chart did not render');
      await chartType('donut');
      await waitFor(`Boolean(document.querySelector('.spreadsheetDonut'))`, 'Donut chart did not render');
      await evaluate(`[...document.querySelectorAll('.spreadsheetLegend button')].find(el => el.textContent.trim() === 'Sales').click()`);
      await waitFor(`document.querySelector('.spreadsheetChart [role="status"]')?.textContent.includes('23.00')`, 'Chart value did not announce');
      await setInput('.spreadsheetChart input[type="search"]', 'Ops');
      await waitFor(`document.querySelectorAll('.spreadsheetPlot rect').length === 1 && document.querySelector('.spreadsheetPlot title')?.textContent === 'Ops: 4.00'`,
        'The chart filter did not retain only Ops');
      await setInput('input[placeholder="Total Revenue by Department"]', 'Total Revenue by month using Date');
      await evaluate(`[...document.querySelectorAll('button')].find(el => el.textContent === 'Analyze').click()`);
      await waitFor(`document.querySelector('[aria-label="Spreadsheet analysis results"] td')?.textContent === '14.25'`, 'January total did not match the fixture');
      for (const [type, shape] of [['line', 'polyline'], ['area', 'polygon'], ['scatter', 'circle']]) {
        await chartType(type);
        await waitFor(`Boolean(document.querySelector('.spreadsheetPlot ${shape}'))`, type + ' chart did not render');
      }
      await setInput('input[placeholder="Total Revenue by Department"]', 'Pivot total Revenue by Department, Note');
      await evaluate(`[...document.querySelectorAll('button')].find(el => el.textContent === 'Analyze').click()`);
      await waitFor(`Boolean(document.querySelector('.spreadsheetChart option[value="stacked"]'))`, 'Additive pivot did not offer a stacked chart');
      await chartType('stacked');
      await waitFor(`document.querySelectorAll('.spreadsheetPlot rect').length === 3`, 'Pivot segments do not match the fixture');
      await evaluate(`[...document.querySelectorAll('.spreadsheetLegend button')].find(el => el.textContent.trim() === 'Reviewed').click()`);
      await waitFor(`document.querySelectorAll('.spreadsheetPlot rect').length === 1 &&
        document.querySelector('.spreadsheetPlot title')?.textContent.endsWith('10.25')`, 'Hiding a series changed the remaining value');
    }
    const analysisCases = [
      ['combined filters and grouping', 'Total Revenue by Department, Note where Revenue > 11 AND Department = "Sales" OR Department = "Ops"', 'total', ['12.75', '4.00']],
      ['pivot', 'Pivot total Revenue by Department, Note where Note = "Reviewed"', 'total', ['12.75', '4.00']],
      ['weighted average', 'Weighted average Revenue weighted by Units where Department = "Sales"', 'weighted average', ['12.125']],
      ['top ranking', 'Top 1 by total Revenue by Department where Currency = "USD"', 'total', ['23.00']],
      ['bottom ranking', 'Bottom 1 by total Revenue by Department where Currency = "USD"', 'total', ['4.00']],
      ['gross profit', 'Gross profit Revenue less Costs where Department = "Sales"', 'gross profit', ['18.00']],
      ['net profit', 'Net profit Revenue less Costs where Department = "Sales"', 'net profit', ['18.00']],
      ['gross margin', 'Gross margin Revenue less Costs where Department = "Ops"', 'gross margin', ['75.00']],
      ['net margin', 'Net margin Revenue less Costs where Department = "Ops"', 'net margin', ['75.00']],
      ['running total', 'Running total Revenue ordered by Date where Department = "Sales"', 'running total', ['10.25', '23.00']],
      ['cumulative growth', 'Cumulative growth Revenue ordered by Date where Department = "Sales"', 'cumulative growth', ['0.00', '124.39']],
      ['median', 'Median Revenue where Department = "Sales"', 'median', ['11.50']],
      ['standard deviation', 'Standard deviation Revenue where Department = "Sales"', 'standard deviation', ['1.25']],
    ];
    const batch = calculationBatch === 'a' ? analysisCases.slice(0, 7) : analysisCases.slice(7);
    if (calculationBatch) {
      for (const [label, query, operation, expected] of batch) {
        await setInput('input[placeholder="Total Revenue by Department"]', query);
        await evaluate(`[...document.querySelectorAll('button')].find(el => el.textContent === 'Analyze').click()`);
        await waitFor(`(() => {
          const table = document.querySelector('[aria-label="Spreadsheet analysis results"] table');
          const values = [...table?.querySelectorAll('tbody tr') ?? []].map(row => Number(row.querySelector('td').textContent));
          const operation = [...document.querySelectorAll('.comparisonPanel [role="status"]')].find(el => el.textContent.startsWith(${JSON.stringify(operation + ' · ')}));
          return Boolean(operation) && JSON.stringify(values) === ${JSON.stringify(JSON.stringify(expected.map(Number)))};
        })()`, 'Spreadsheet result mismatch for ' + label);
        if (label === 'pivot') {
          await waitFor(`Boolean(document.querySelector('[aria-label="Pivot result"] table'))`, 'Pivot table did not render');
        }
      }
      console.log(JSON.stringify({ verifiedCalculations: batch.map(([label]) => label) }));
    } else if (!verifyWorkbook) {
      await command('Browser.setDownloadBehavior', { behavior: 'allow', downloadPath: profile });
      await evaluate(`(() => {
        const input = document.querySelector('input[placeholder="Total Revenue by Department"]');
        Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(input,
          'Total Revenue by Department, Note where Revenue > 11');
        input.dispatchEvent(new Event('input', { bubbles: true }));
      })()`);
      await evaluate(`[...document.querySelectorAll('button')].find(el => el.textContent === 'Analyze').click()`);
      await waitFor(`document.querySelector('[aria-label="Spreadsheet analysis results"] td')?.textContent === '12.75'`, 'Advanced grouped total missing');
      await evaluate(`[...document.querySelectorAll('button')].find(el => el.textContent === 'Export XLSX').click()`);
      let workbook;
      for (let attempt = 0; attempt < 60 && !workbook; attempt += 1) {
        await delay(200);
        workbook = await readFile(join(profile, 'spreadsheet-analysis.xlsx')).catch(error => {
          if (error.code !== 'ENOENT') throw error;
        });
      }
      assert(workbook?.length > 1000 && workbook.subarray(0, 2).equals(Buffer.from('PK')), 'XLSX was not downloaded');
      await evaluate(`[...document.querySelectorAll('button')].find(el => el.textContent === 'Export CSV').click()`);
      let csvReport;
      for (let attempt = 0; attempt < 60 && !csvReport; attempt += 1) {
        await delay(200);
        csvReport = await readFile(join(profile, 'spreadsheet-analysis.csv'), 'utf8').catch(error => {
          if (error.code !== 'ENOENT') throw error;
        });
      }
      assert(csvReport?.includes('"12.75"') && csvReport.includes('"Source rows"'), 'CSV was not downloaded with the calculated value and row references');
      await evaluate(`[...document.querySelectorAll('button')].find(el => el.textContent === 'Download PDF').click()`);
      let downloadedPdf;
      for (let attempt = 0; attempt < 60 && !downloadedPdf; attempt += 1) {
        await delay(200);
        downloadedPdf = await readFile(join(profile, 'spreadsheet-analysis.pdf')).catch(error => {
          if (error.code !== 'ENOENT') throw error;
        });
      }
      assert(downloadedPdf?.subarray(0, 5).equals(Buffer.from('%PDF-')), 'The authorized PDF report did not download');
      await waitFor(`[...document.querySelectorAll('button')].some(el => el.textContent.trim() === 'Print or save PDF' && !el.disabled)`, 'Print action is missing after the PDF download');
      await evaluate(`window.print = () => { document.body.dataset.printRequested = 'yes'; };
        [...document.querySelectorAll('button')].find(el => el.textContent.trim() === 'Print or save PDF').click(); true`);
      await waitFor(`document.body.dataset.printRequested === 'yes'`, 'Print did not open after validating spreadsheet access');
      await send('Emulation.setEmulatedMedia', { media: 'print' });
      await waitFor(`document.querySelector('.spreadsheetPrintReport')?.getClientRects().length > 0 &&
        document.querySelector('.workspace > header').getClientRects().length === 0`, 'Print layout did not isolate the report');
      const pdf = await send('Page.printToPDF', { printBackground: true, displayHeaderFooter: false });
      assert(Buffer.from(pdf.data, 'base64').subarray(0, 5).equals(Buffer.from('%PDF-')), 'Printable spreadsheet did not render a PDF');
      await send('Emulation.setEmulatedMedia', { media: '' });
      const rtlDownloads = join(profile, 'arabic-reports');
      await mkdir(rtlDownloads);
      await command('Browser.setDownloadBehavior', { behavior: 'allow', downloadPath: rtlDownloads });
      await evaluate(`(() => {
        document.querySelectorAll('header .profileMenu summary')[2].click();
        const select = document.querySelector('header details[open] select');
        select.value = 'ar';
        select.dispatchEvent(new Event('change', { bubbles: true }));
      })()`);
      await waitFor(`document.documentElement.dir === 'rtl' && document.querySelector('[aria-label="نتائج تحليل جدول البيانات"] td')?.textContent.includes('١٢٫٧٥')`,
        'Arabic spreadsheet layout did not retain the calculated result');
      await waitFor(`Boolean([...document.querySelectorAll('.comparisonPanel [role="status"]')].find(el => el.textContent.includes('المجموع')))`,
        'Arabic calculation label did not render');
      await evaluate(`document.querySelector('header details[open]')?.removeAttribute('open');
        [...document.querySelectorAll('button')].find(el => el.textContent === 'تنزيل PDF').click(); true`);
      let arabicPdf;
      for (let attempt = 0; attempt < 60 && !arabicPdf; attempt += 1) {
        await delay(200);
        arabicPdf = await readFile(join(rtlDownloads, 'spreadsheet-analysis.pdf')).catch(error => {
          if (error.code !== 'ENOENT') throw error;
        });
      }
      assert(arabicPdf?.subarray(0, 5).equals(Buffer.from('%PDF-')) && !arabicPdf.equals(downloadedPdf),
        'Arabic report was not downloaded as a separate PDF');
      console.log(JSON.stringify({ spreadsheetPreview: true, groupedTotal: '23.00', advancedTotal: '12.75',
        chartAccessibleName: true, interactiveChart: true, csvDownload: true, xlsxDownload: true, pdfDownload: true,
        printablePdf: true, arabicPdfDownload: true, arabicSpreadsheetStatePreserved: true,
        charts: ['bar', 'pie', 'donut', 'line', 'area', 'scatter', 'stacked'], chartFilter: true, largeChartFocus: true, resultFilter: true, januaryTotal: '14.25' }));
    }
    if (verifyWorkbook) {
      await evaluate(`(() => {
        document.querySelectorAll('header .profileMenu summary')[2].click();
        const select = document.querySelector('header details[open] select');
        select.value = 'ar';
        select.dispatchEvent(new Event('change', { bubbles: true }));
      })()`);
      await waitFor(`document.documentElement.dir === 'rtl'`, 'Arabic workbook layout did not apply');
      await evaluate(`document.querySelector('header details[open]')?.removeAttribute('open')`);
      await evaluate(`(() => {
        const option = [...document.querySelectorAll('select option')].find(el => el.textContent === 'comparison.xlsx');
        const select = option.closest('select');
        select.value = option.value;
        select.dispatchEvent(new Event('change', { bubbles: true }));
      })()`);
      await evaluate(`[...document.querySelectorAll('button')].find(el => el.textContent === 'تحميل ورقة العمل').click()`);
      await waitFor(`document.querySelector('input[placeholder="Total Revenue by Department"]') !== null`, 'Workbook preview failed');
      await setInput('input[placeholder="Total Revenue by Department"]', 'Compare sheets "January" and "February" using total Revenue');
      await evaluate(`[...document.querySelectorAll('button')].find(el => el.textContent === 'تحليل').click()`);
      await waitFor(`(() => {
        const rows = [...document.querySelectorAll('[aria-label="نتائج تحليل جدول البيانات"] tbody tr')];
        return rows.length === 2 && rows[0].textContent.includes('January') && rows[0].textContent.includes('٧٠') &&
          rows[0].lastElementChild.textContent === '٢، ٣' && rows[1].textContent.includes('February') &&
          rows[1].textContent.includes('٢٠٠') && rows[1].lastElementChild.textContent === '٢';
      })()`, 'Multi-sheet results and source rows did not match the fixture');
      console.log(JSON.stringify({ multiSheetComparison: true, January: 70, February: 200, localizedSourceRows: true }));
    }
  }
  if (verifyChat) {
    await evaluate(`(() => {
      document.querySelector('.document input[type=checkbox]').click();
      [...document.querySelectorAll('.workspaceNav button')].find(el => el.textContent === 'AI Assistant').click();
    })()`);
    await waitFor('Boolean(document.querySelector("#question"))', 'Chat composer missing');
    await evaluate(`(() => {
      const input = document.querySelector('#question');
      Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value').set.call(input, 'How many days of annual leave do we get?');
      input.dispatchEvent(new Event('input', { bubbles: true }));
    })()`);
    await waitFor(`[...document.querySelectorAll('button')].some(el => el.textContent === 'Send question' && !el.disabled)`, 'Chat composer did not accept input');
    await evaluate(`[...document.querySelectorAll('button')].find(el => el.textContent === 'Send question').click()`);
    await waitFor(`document.querySelector('.thread .assistant .answerContent')?.textContent.includes('25 days')`, 'Verified stream answer did not render');
    assert.equal(await evaluate(`Boolean(document.querySelector('.thread .assistant .sources'))`), true);
    assert.equal(await evaluate(`document.querySelector('[aria-label="Provisional answer"]') === null`), true);
    console.log(JSON.stringify({ localStreamingRoute: true, verifiedCitation: true }));
    await evaluate(`[...document.querySelectorAll('button')].find(el => el.textContent.trim() === 'Sources').click()`);
    await waitFor(`Boolean(document.querySelector('.sourcePicker[open] input[type="checkbox"]:checked'))`, 'Original source was not selected');
    await evaluate(`document.querySelector('.sourcePicker[open] input[type="checkbox"]:checked').click()`);
    await evaluate(`[...document.querySelectorAll('.sourcePicker[open] button')].find(el => el.textContent === 'Done').click()`);
    await waitFor(`!document.querySelector('.sourcePicker')`, 'Source picker did not close');
    const regenerate = `[...document.querySelectorAll('.thread button')].find(el => el.textContent === 'Regenerate answer')`;
    await waitFor(`Boolean(${regenerate} && !(${regenerate}).disabled)`, 'Regeneration did not become available');
    await evaluate(`(${regenerate}).focus()`);
    assert.equal(await evaluate(`document.activeElement === (${regenerate})`), true);
    await send('Input.dispatchKeyEvent', { type: 'keyDown', key: 'Enter', code: 'Enter', windowsVirtualKeyCode: 13, text: '\r' });
    await send('Input.dispatchKeyEvent', { type: 'keyUp', key: 'Enter', code: 'Enter', windowsVirtualKeyCode: 13 });
    await waitFor(`document.querySelectorAll('.thread article.message.assistant').length === 2`, 'Regenerated answer did not render');
    assert.equal(await evaluate(`document.querySelectorAll('.thread article.message.user').length`), 1);
    assert.equal(await evaluate(`[...document.querySelectorAll('.thread .assistant')].at(-1)?.querySelector('.sources')?.textContent.includes('25 days')`), true);
    console.log(JSON.stringify({ keyboardRegeneration: true, originalSourceScopePreserved: true, oneUserMessage: true }));
    await evaluate(`[...document.querySelectorAll('.workspaceNav button')].find(el => el.textContent === 'Search').click()`);
    await waitFor('Boolean(document.querySelector("#workspace-search-input"))', 'Search form missing');
    await evaluate(`(() => {
      const input = document.querySelector('#workspace-search-input');
      Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(input, 'annual leave');
      input.dispatchEvent(new Event('input', { bubbles: true }));
    })()`);
    await waitFor(`[...document.querySelectorAll('form button')].some(el => el.textContent === 'Search' && !el.disabled)`, 'Search form did not accept input');
    await evaluate(`[...document.querySelectorAll('form button')].find(el => el.textContent === 'Search').click()`);
    await waitFor(`[...document.querySelectorAll('.workspaceSearchResults mark')].some(el => el.textContent.toLowerCase() === 'annual')`, 'Highlighted authorized passage missing');
    await evaluate(`[...document.querySelectorAll('.workspaceSearchResults button')].find(el => el.textContent.startsWith('policy.txt')).click()`);
    await waitFor(`document.querySelector('dialog[open] mark')?.textContent.includes('25 days')`, 'Search result did not open its verified passage');
    await evaluate(`document.querySelector('dialog[open]').close()`);
    await waitFor(`!document.querySelector('dialog[open]')`, 'Search preview did not close');
    await evaluate(`(() => {
      const input = document.querySelector('#workspace-search-input');
      Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(input, 'qzvmissingfixture');
      input.dispatchEvent(new Event('input', { bubbles: true }));
    })()`);
    await evaluate(`[...document.querySelectorAll('form button')].find(el => el.textContent === 'Search').click()`);
    await waitFor(`[...document.querySelectorAll('[role="status"]')].some(el => el.textContent === 'No matching items in this workspace.')`,
      'Empty result was not announced');
    console.log(JSON.stringify({ keywordPassageSearch: true, highlightedMatch: true, searchPreview: true, emptyResultAnnounced: true }));
  }
  if (verifyModels) {
    const selector = "document.querySelector('.knowledgeComposer .composerModel select')";
    const navigate = name => evaluate(`[...document.querySelectorAll('.workspaceNav button')].find(button => button.textContent === ${JSON.stringify(name)}).click()`);
    const clickControl = async expression => {
      const point = await evaluate(`(() => {
        const target = ${expression};
        if (!target) throw new Error('Model control missing');
        target.scrollIntoView({ block: 'nearest', inline: 'nearest' });
        const rect = target.getBoundingClientRect();
        return { x: rect.left + rect.width / 2, y: rect.top + rect.height / 2 };
      })()`);
      await send('Input.dispatchMouseEvent', { type: 'mousePressed', button: 'left', clickCount: 1, ...point });
      await send('Input.dispatchMouseEvent', { type: 'mouseReleased', button: 'left', clickCount: 1, ...point });
    };
    const choose = async model => {
      await clickControl(selector);
      await waitFor(`(${selector}).matches(':open')`, 'Pointer did not open the model dropdown');
      await clickControl(`Array.from((${selector}).options).find(option => option.value === ${JSON.stringify(model)})`);
      await waitFor(`(${selector})?.value === ${JSON.stringify(model)} && !(${selector}).matches(':open')`, 'Pointer did not choose the requested model');
    };
    const ask = async text => {
      await evaluate(`document.querySelector('#question').focus()`);
      await send('Input.insertText', { text });
      await waitFor(`!document.querySelector('.knowledgeComposer .sendQuestion')?.disabled`, 'Composer would not submit the model fixture');
      await evaluate(`document.querySelector('.knowledgeComposer .sendQuestion').click()`);
    };
    await navigate('Home');
    if (!probeOldModelCatalog) {
      await waitFor(`document.getElementById('composer-model-status')?.textContent.includes('disabled for this workspace')`, 'Personal provider processing was not denied by default');
      assert.deepEqual(await evaluate(`Array.from((${selector}).options).filter(option => !option.disabled).map(option => option.value)`), ['']);
      await clickControl("document.querySelector('.profileMenu summary bdi').closest('summary')");
      const consentForm = "document.querySelector('.profileMenu[open] form')";
      await clickControl(`${consentForm}.querySelector('input[name=allow_provider]')`);
      await clickControl(`${consentForm}.querySelector('button')`);
      // Informational entries are already present while consent is disabled.
      await waitFor(`['gpt-4.1-mini', 'gemini/gemini-3.1-flash-lite'].every(model =>
        [...(${selector}).options].some(option => option.value === model && !option.disabled))`,
      'Saving synthetic consent did not enable the approved model choices');
    }
    await waitFor(`(${selector})?.options.length === 3`, 'Configured model groups were not rendered');
    if (!probeOldModelCatalog) await clickControl("document.querySelector('.profileMenu[open] summary')");
    assert.deepEqual(await evaluate(`Array.from((${selector}).querySelectorAll('optgroup'), group => group.label)`),
      probeOldModelCatalog ? ['OpenAI', 'Google Gemini'] : ['External models']);
    assert.equal(await evaluate(`(${selector}).selectedOptions[0].textContent`), 'Default model');
    await choose('gemini/gemini-3.1-flash-lite');
    await send('Page.reload');
    await waitFor(`(${selector})?.value === 'gemini/gemini-3.1-flash-lite' && !(${selector})?.selectedOptions[0].disabled`, 'Saved model was not restored from this browser');
    await navigate('AI Assistant');
    assert.equal(await evaluate(`(${selector}).value`), 'gemini/gemini-3.1-flash-lite');
    await navigate('Home');
    await ask('Verify the Gemini fixture');
    await waitFor(`document.querySelector('.view-chat .responseModel')?.textContent.includes('gemini/actual-fixture')`, 'Answer attribution did not use the model returned by the stream');
    assert.equal(modelFixture.turns[0].model, 'gemini/gemini-3.1-flash-lite');
    await choose('gpt-4.1-mini');
    await ask('Verify the OpenAI fixture');
    await waitFor(`document.querySelectorAll('.responseModel').length === 2`, 'OpenAI fixture result was not shown');
    assert.equal(modelFixture.turns[1].model, 'gpt-4.1-mini');
    assert.equal(modelFixture.turns[1].conversation_id, 1);
    await choose('gemini/gemini-3.1-flash-lite');
    modelFixture.removeGemini = true;
    await ask('Verify an unavailable model');
    await waitFor(`(${selector})?.selectedOptions[0].disabled && document.getElementById('composer-model-status')?.textContent.includes('unavailable')`, 'Removed model did not require an explicit new choice');
    assert.equal(await evaluate(`document.querySelector('.knowledgeComposer .sendQuestion').disabled`), true);
    assert.equal(modelFixture.turns.length, 3);
    await choose('');
    await evaluate(`document.querySelector('.knowledgeComposer .sendQuestion').click()`);
    await waitFor(`document.querySelectorAll('.responseModel').length === 3`, 'Default retry did not complete');
    assert.equal(Object.hasOwn(modelFixture.turns[3], 'model'), false);
    if (probeOldModelCatalog) {
      modelFixture.catalogFailure = { status: 200, body: [] };
      await send('Page.reload');
      await waitFor(`document.getElementById('composer-model-status')?.textContent.includes('Model list unavailable')`, 'Legacy empty catalog did not load');
      await clickControl(selector);
      assert.equal(await evaluate(`(${selector}).disabled && !(${selector}).matches(':open')`), true);
      console.log(JSON.stringify({ healthyCatalogOpened: true, legacyEmptyCatalogDisabledSelector: true }));
    } else {
      modelFixture.removeGemini = false;
      modelFixture.catalogFailure = { status: 503, body: { message: 'Service unavailable' } };
      await send('Page.reload');
      const retry = `[...document.querySelectorAll('.composerModelStatus button')].find(button => button.textContent === 'Retry loading models')`;
      await waitFor(`Boolean(${retry})`, 'A failed model request had no recovery action');
      await clickControl(selector);
      await waitFor(`(${selector}).matches(':open')`, 'Selector did not open on catalog failure');
      await send('Input.dispatchKeyEvent', { type: 'keyDown', key: 'Escape', code: 'Escape', windowsVirtualKeyCode: 27 });
      await waitFor(`!(${selector}).matches(':open')`, 'Escape did not dismiss the selector');
      for (const body of [[], { data: [{ id: 'invalid-envelope' }] }]) {
        modelFixture.catalogFailure = { status: 200, body };
        await clickControl(retry);
        await waitFor(`Boolean(${retry}) && [...(${selector}).options].filter(option => !option.disabled).length === 1`,
          'An unusable catalog did not retain retry and Default as its only enabled option');
      }
      modelFixture.catalogFailure = null;
      await clickControl(retry);
      await waitFor(`(${selector})?.options.length === 3 && !(${retry})`, 'Retry did not restore the provider choices');

      await clickControl(`[...document.querySelectorAll('.knowledgeComposer button')].find(button => button.textContent.trim() === 'Sources')`);
      await waitFor(`Boolean(document.querySelector('.sourcePicker[open] input[type="checkbox"]'))`, 'Sources did not open');
      await clickControl(`document.querySelector('.sourcePicker[open] input[type="checkbox"]')`);
      await clickControl(`[...document.querySelectorAll('.sourcePicker button')].find(button => button.textContent === 'Done')`);
      await waitFor(`document.querySelector('.attachmentChip')?.textContent.includes('policy.txt')`, 'The authorized attachment was not selected');
      await choose('gemini/gemini-3.1-flash-lite');
      await ask('Verify the attached Gemini fixture');
      await waitFor(`document.querySelector('.responseModel')?.textContent.includes('gemini/actual-fixture')`, 'Attached question did not complete');
      assert.deepEqual(modelFixture.turns.at(-1).document_ids, [fixture.document]);
      assert.equal(modelFixture.turns.at(-1).model, 'gemini/gemini-3.1-flash-lite');

      const workspace = id => evaluate(`(() => {
        const select = document.querySelector('.workspaceSelect select');
        select.value = ${JSON.stringify(id)};
        select.dispatchEvent(new Event('change', { bubbles: true }));
      })()`);
      await workspace(fixture.organization);
      await waitFor(`document.getElementById('composer-model-status')?.textContent.includes('disabled for this workspace')`, 'Organization policy was not shown');
      assert.deepEqual(await evaluate(`Array.from((${selector}).options).filter(option => !option.disabled).map(option => option.value)`), ['']);
      await workspace('');
      await waitFor(`(${selector})?.value === 'gemini/gemini-3.1-flash-lite'`, 'Switching to the personal workspace lost its model preference');
      await choose('');
      console.log(JSON.stringify({ catalogHttpFailure: true, emptyCatalog: true, malformedCatalog: true, catalogRetry: true, modelWithAttachment: true, policyRestricted: true }));
    }
    await evaluate(`(() => { document.querySelector('.profileMenu summary bdi').closest('summary').click();
      document.querySelector('.profileMenu[open] button[aria-pressed]').click();
      const language = document.querySelector('.profileMenu[open] select'); language.value = 'ar';
      language.dispatchEvent(new Event('change', { bubbles: true })); document.querySelector('.profileMenu[open]').open = false; })()`);
    await waitFor(`document.documentElement.dir === 'rtl' && (${selector})?.selectedOptions[0].textContent === 'النموذج الافتراضي'`, 'Arabic default label was missing');
    if (!probeOldModelCatalog) {
      await evaluate(`(${selector}).focus()`);
      assert.equal(await evaluate(`document.activeElement === (${selector})`), true);
      await send('Input.dispatchKeyEvent', { type: 'keyDown', key: ' ', code: 'Space', text: ' ', unmodifiedText: ' ', windowsVirtualKeyCode: 32 });
      await send('Input.dispatchKeyEvent', { type: 'keyUp', key: ' ', code: 'Space', windowsVirtualKeyCode: 32 });
      await waitFor(`(${selector}).matches(':open')`, 'Keyboard did not open the Arabic selector');
      await send('Input.dispatchKeyEvent', { type: 'keyDown', key: 'Escape', code: 'Escape', windowsVirtualKeyCode: 27 });
      await waitFor(`!(${selector}).matches(':open')`, 'Escape did not dismiss the Arabic selector');
    }
    await send('Emulation.setDeviceMetricsOverride', { width: 390, height: 844, deviceScaleFactor: 1, mobile: true });
    if (!probeOldModelCatalog) {
      await choose('gpt-4.1-mini');
      await choose('');
      modelFixture.catalogFailure = { status: 200, body: [{ id: 'local-excerpts', label: 'Local excerpts' }] };
      await send('Page.reload');
      await waitFor(`document.documentElement.dir === 'rtl' && (${selector})?.options.length === 4`, 'Arabic local-mode catalog not shown');
      assert.deepEqual(await evaluate(`Array.from((${selector}).querySelectorAll('optgroup'), group => group.label)`),
        ['النماذج المحلية', 'النماذج الخارجية']);
      assert.deepEqual(await evaluate(`Array.from((${selector}).querySelectorAll('option:disabled'), option => option.value)`),
        ['gpt-4.1-mini', 'gemini/gemini-3.1-flash-lite']);
      assert.equal(await evaluate(`document.getElementById('composer-model-status').textContent`), 'النماذج الخارجية غير متاحة في الوضع المحلي.');
      await choose('local-excerpts');
      await evaluate(`(${selector}).focus()`);
      for (const [key, code, windowsVirtualKeyCode] of [[' ', 'Space', 32], ['ArrowUp', 'ArrowUp', 38], ['Enter', 'Enter', 13]]) {
        await send('Input.dispatchKeyEvent', { type: 'keyDown', key, code, windowsVirtualKeyCode,
          ...(code === 'Space' ? { text: ' ', unmodifiedText: ' ' } : {}) });
        await send('Input.dispatchKeyEvent', { type: 'keyUp', key, code, windowsVirtualKeyCode });
        if (code === 'Space') await waitFor(`(${selector}).matches(':open')`, 'Keyboard did not open the local model choices');
      }
      await waitFor(`(${selector}).value === '' && !(${selector}).matches(':open')`, 'Keyboard did not select Default from the local catalog');
    }
    assert.equal(await evaluate(`document.documentElement.scrollWidth <= document.documentElement.clientWidth`), true);
    console.log(JSON.stringify({ modelFixtures: true, providerGroups: true, homeToChatSelection: true, streamPayloads: true,
      actualModelAttribution: true, explicitUnavailableRecovery: true, savedPreference: true, arabicDarkMobile: true }));
  }
  if (verifyInteractions) {
    await send('Network.enable');
    let searchRequests = 0;
    eventHandlers.set('Network.requestWillBeSent', ({ request }) => {
      if (new URL(request.url).pathname === '/api/search') searchRequests++;
    });
    await send('Emulation.setEmulatedMedia', { features: [{ name: 'prefers-reduced-motion', value: 'reduce' }] });
    await evaluate(`document.querySelector('.account > button').focus()`);
    await send('Input.dispatchKeyEvent', { type: 'keyDown', key: 'k', code: 'KeyK', modifiers: 2, windowsVirtualKeyCode: 75 });
    await send('Input.dispatchKeyEvent', { type: 'keyUp', key: 'k', code: 'KeyK', modifiers: 2, windowsVirtualKeyCode: 75 });
    await waitFor(`document.activeElement?.id === 'palette-input'`, 'Keyboard command did not focus the palette');
    assert.equal(await evaluate(`getComputedStyle(document.querySelector('.commandPalette')).animationName`), 'none');
    await screenshot('command-palette');
    await send('Input.insertText', { text: 'Search the knowledge base' });
    await waitFor(`document.querySelectorAll('.commandPalette [role="option"]').length === 1`, 'Palette filter forgot the search action');
    await send('Input.dispatchKeyEvent', { type: 'keyDown', key: 'Enter', code: 'Enter', windowsVirtualKeyCode: 13 });
    await send('Input.dispatchKeyEvent', { type: 'keyUp', key: 'Enter', code: 'Enter', windowsVirtualKeyCode: 13 });
    await waitFor(`Boolean(document.querySelector('#workspace-search-input')) && !document.querySelector('.commandPalette')`, 'Enter did not open Search');
    assert.equal(searchRequests, 0, 'Filtering or navigating from the palette made a search API request');
    await evaluate(`[...document.querySelectorAll('.workspaceNav button')].find(el => el.textContent === 'Documents').click()`);
    await waitFor(`Boolean(document.querySelector('.documentGrid'))`, 'Document library did not open');
    await evaluate(`[...document.querySelectorAll('button')].find(el => el.textContent === 'Grid view').click()`);
    await waitFor(`Boolean(document.querySelector('.documentTiles .fileMark'))`, 'Grid toggle did not retain document type badges');
    await send('Emulation.setEmulatedMedia', { features: [{ name: 'prefers-reduced-motion', value: 'no-preference' }] });
    await evaluate(`[...document.querySelectorAll('.workspaceNav button')].find(el => el.textContent === 'Home').click()`);
    await waitFor(`Boolean(document.querySelector('.homeHero'))`, 'Home did not open');
    console.log(JSON.stringify({ paletteKeyboard: true, reducedMotion: true, documentGrid: true, paletteSearchRequests: searchRequests }));
  }
  if (verifyComposer) {
    const composerStage = process.env.PREVIEW_SCREENSHOTS || join('artifacts', 'workspace-redesign-local', 'screenshots');
    await mkdir(composerStage, { recursive: true });
    const click = label => evaluate(`(() => {
      const button = [...document.querySelectorAll('button')].find(el => el.textContent.trim() === ${JSON.stringify(label)} && !el.disabled && el.getClientRects().length);
      if (!button) throw new Error('Missing available button: ' + ${JSON.stringify(label)});
      button.focus(); button.click();
    })()`);
    const drop = files => evaluate(`(() => {
      const transfer = new DataTransfer();
      for (const [name, content] of ${JSON.stringify(files)}) transfer.items.add(new File([content], name));
      document.querySelector('.knowledgeComposer').dispatchEvent(new DragEvent('drop', { bubbles: true, cancelable: true, dataTransfer: transfer }));
    })()`);
    const screen = async name => {
      const { data } = await send('Page.captureScreenshot', { format: 'png', captureBeyondViewport: false });
      await writeFile(join(composerStage, name + '.png'), Buffer.from(data, 'base64'));
    };
    const press = async (key, code, windowsVirtualKeyCode, text) => {
      await send('Input.dispatchKeyEvent', { type: 'keyDown', key, code, windowsVirtualKeyCode, text });
      await send('Input.dispatchKeyEvent', { type: 'keyUp', key, code, windowsVirtualKeyCode });
    };
    const pointerClick = async expression => {
      const point = await evaluate(`(() => {
        const button = ${expression};
        button.scrollIntoView({ block: 'center', behavior: 'instant' });
        const rect = button.getBoundingClientRect();
        return { x: rect.x + rect.width / 2, y: rect.y + rect.height / 2 };
      })()`);
      await send('Input.dispatchMouseEvent', { type: 'mousePressed', ...point, button: 'left', clickCount: 1 });
      await send('Input.dispatchMouseEvent', { type: 'mouseReleased', ...point, button: 'left', clickCount: 1 });
    };
    await send('Emulation.setDeviceMetricsOverride', { width: 1280, height: 900, deviceScaleFactor: 1, mobile: false });
    await click('Home');
    await waitFor(`Boolean(document.querySelector('.homeHero .knowledgeComposer'))`, 'Home composer is missing');
    await click('Sources');
    await waitFor(`document.activeElement?.type === 'search' && Boolean(document.querySelector('.sourcePicker[open]'))`, 'Source picker did not focus its search field');
    await send('Input.dispatchKeyEvent', { type: 'keyDown', key: 'Escape', code: 'Escape', windowsVirtualKeyCode: 27 });
    await send('Input.dispatchKeyEvent', { type: 'keyUp', key: 'Escape', code: 'Escape', windowsVirtualKeyCode: 27 });
    await waitFor(`!document.querySelector('.sourcePicker[open]') && document.activeElement?.textContent.includes('Sources')`, 'Source picker did not restore focus');
    const openSourcesWithFocusElsewhere = () => evaluate(`(() => {
      document.querySelector('.homeHero .knowledgeComposer textarea').focus();
      window.sourcePickerTrigger = [...document.querySelectorAll('.homeHero .knowledgeComposer button')]
        .find(button => button.textContent.trim() === 'Sources');
      if (document.activeElement === window.sourcePickerTrigger) throw new Error('Expected focus outside the invoking button');
      window.sourcePickerTrigger.click();
    })()`);
    await openSourcesWithFocusElsewhere();
    await waitFor(`document.activeElement?.type === 'search' && Boolean(document.querySelector('.sourcePicker[open]'))`, 'Source picker did not focus search after programmatic activation');
    await press('Escape', 'Escape', 27);
    await waitFor(`!document.querySelector('.sourcePicker[open]') && document.activeElement === window.sourcePickerTrigger`, 'Escape did not restore focus to the invoking Sources button');
    await openSourcesWithFocusElsewhere();
    const firstSource = `document.querySelector('.sourcePicker[open] .sourceChoices input[type="checkbox"]')`;
    await waitFor(`Boolean(${firstSource})`, 'Source picker did not show the indexed fixture');
    const selectedBefore = await evaluate(`(${firstSource}).focus(); (${firstSource}).checked`);
    await press(' ', 'Space', 32, ' ');
    await waitFor(`(${firstSource}).checked === ${!selectedBefore}`, 'Space did not toggle the source');
    await press(' ', 'Space', 32, ' ');
    await waitFor(`(${firstSource}).checked === ${selectedBefore}`, 'Space did not restore the original selection');
    await evaluate(`document.querySelector('.sourcePicker[open] footer button').focus()`);
    await press('Enter', 'Enter', 13, '\r');
    await waitFor(`!document.querySelector('.sourcePicker[open]') && document.activeElement === window.sourcePickerTrigger`, 'Done did not restore focus to the invoking Sources button');
    await drop([['invalid.exe', 'unsupported']]);
    await waitFor(`document.querySelector('[role="alert"]')?.textContent.includes('supported document format')`, 'Unsupported upload was not rejected');
    await send('Page.setInterceptFileChooserDialog', { enabled: true });
    await click('Attach documents');
    const { root } = await send('DOM.getDocument');
    const { nodeId } = await send('DOM.querySelector', { nodeId: root.nodeId, selector: '.knowledgeComposer input[type="file"]' });
    await send('DOM.setFileInputFiles', { nodeId, files: [join(process.cwd(), 'samples', 'company-policy.txt')] });
    await send('Page.setInterceptFileChooserDialog', { enabled: false });
    await waitFor(`Array.from(document.querySelectorAll('.attachmentChip')).some(el => el.textContent.includes('company-policy.txt') && el.textContent.includes('Ready'))`, 'The file picker did not attach and index its document');
    await evaluate(`document.querySelector('[aria-label="Remove attachment company-policy.txt"]').click()`);
    await drop([['leave.txt', 'Annual leave is 25 days.'], ['hours.txt', 'The weekly schedule is 37 hours.']]);
    await waitFor(`Array.from(document.querySelectorAll('.attachmentChip')).filter(el => el.textContent.includes('Ready')).length === 2`, 'Both uploaded sources did not become ready and selected');
    await screen('home-desktop');
    await drop([['broken.pdf', '%PDF-1.4\n1 0 obj\n<<>>\nendobj\n%%EOF']]);
    await waitFor(`Array.from(document.querySelectorAll('.attachmentChip')).some(el => el.textContent.includes('broken.pdf') && Boolean(el.querySelector('button:not([aria-label])')) && !el.querySelector('button:not([aria-label])').disabled)`, 'Failed upload or indexing did not offer retry');
    await click('Retry');
    await waitFor(`Array.from(document.querySelectorAll('.attachmentChip')).some(el => el.textContent.includes('broken.pdf') && Boolean(el.querySelector('button:not([aria-label])')) && !el.querySelector('button:not([aria-label])').disabled)`, 'Failed file did not return to a recoverable state');
    await evaluate(`document.querySelector('[aria-label="Remove attachment broken.pdf"]').click()`);
    await evaluate(`document.querySelector('[aria-label="Remove attachment hours.txt"]').click()`);
    assert.equal(await evaluate(`(async () => (await (await fetch('/api/documents', { headers: {
      Authorization: 'Bearer ' + sessionStorage.getItem('knowledge-token'), Accept: 'application/json'
    }})).json()).data.some(item => item.name === 'hours.txt'))()`), true);
    await send('Network.enable');
    await send('Network.emulateNetworkConditions', { offline: false, latency: 2500, downloadThroughput: -1, uploadThroughput: -1 });
    await evaluate(`document.querySelector('#question').focus()`);
    await send('Input.insertText', { text: 'How many days of annual leave do we get?' });
    await send('Input.dispatchKeyEvent', { type: 'keyDown', key: 'Enter', code: 'Enter', windowsVirtualKeyCode: 13 });
    await send('Input.dispatchKeyEvent', { type: 'keyUp', key: 'Enter', code: 'Enter', windowsVirtualKeyCode: 13 });
    await waitFor(`Boolean([...document.querySelectorAll('.knowledgeComposer button')].find(el => el.textContent === 'Stop generation'))`, 'Stop generation was not available');
    await click('Stop generation');
    await send('Network.emulateNetworkConditions', { offline: false, latency: 0, downloadThroughput: -1, uploadThroughput: -1 });
    await waitFor(`!document.querySelector('.knowledgeComposer textarea')?.disabled && Boolean(document.querySelector('.knowledgeComposer textarea')?.value)`, 'Cancelled request did not retain the draft');
    await click('Send question');
    await waitFor(`document.querySelector('.view-chat .assistant .answerContent')?.textContent.includes('25 days')`, 'Home question did not open chat with a cited answer');
    assert.equal(await evaluate(`document.querySelectorAll('.view-chat .thread .message.user').length`), 1);
    await waitFor(`Boolean(document.querySelector('.view-chat .sources details'))`, 'Chat did not display supporting evidence');
    await evaluate(`document.querySelector('.view-chat .inlineCitation').click()`);
    await waitFor(`document.querySelector('dialog[open] mark')?.textContent.includes('25 days')`, 'Inline citation did not open its verified passage');
    await click('Close preview');
    await screen('assistant-desktop');
    await click('Compare documents');
    await click('Select documents');
    await evaluate(`Array.from(document.querySelectorAll('.sourcePicker label')).find(el => el.textContent.includes('hours.txt')).querySelector('input').click()`);
    await click('Done');
    await click('Compare selected documents');
    await waitFor(`document.querySelector('.comparisonTarget h3')?.textContent.includes('hours.txt')`, 'Selected sources did not reach document comparison');
    await click('Business reports');
    await waitFor(`Boolean(document.querySelector('#reports-title'))`, 'Business reports view did not load');
    await click('Generate draft');
    await waitFor(`Boolean(document.querySelector('[aria-labelledby="reports-title"] textarea'))`, 'A report draft did not open');
    await click('Preview edited text');
    await waitFor(`document.querySelector('.reportReading .answerContent')?.textContent.includes('25 days')`, 'Report preview did not render the authorized draft text');
    await click('Home');
    await waitFor(`Array.from(document.querySelectorAll('.overviewLists section')).some(el => el.querySelector('h2')?.textContent === 'Recent reports' && Boolean(el.querySelector('li button')))`, 'Generated draft was missing from Home activity');
    await click('AI Assistant');
    await evaluate(`(() => { document.querySelector('.profileMenu summary bdi').closest('summary').click();
      document.querySelector('.profileMenu[open] button[aria-pressed]').click();
      const select = document.querySelector('.profileMenu[open] select'); select.value = 'ar';
      select.dispatchEvent(new Event('change', { bubbles: true }));
      document.querySelector('.profileMenu[open]').open = false; })()`);
    await waitFor(`document.documentElement.dir === 'rtl' && Boolean(document.querySelector('[data-theme="dark"]'))`, 'Arabic or dark mode did not apply');
    await send('Emulation.setDeviceMetricsOverride', { width: 390, height: 844, deviceScaleFactor: 1, mobile: true });
    await evaluate(`document.querySelector('button[aria-controls="workspace-sidebar"][aria-expanded="true"]')?.click()`);
    assert.equal(await evaluate(`document.documentElement.scrollWidth <= document.documentElement.clientWidth`), true);
    await evaluate(`window.sourcePickerTrigger = [...document.querySelectorAll('.view-chat .knowledgeComposer button')]
      .find(button => button.textContent.trim() === 'المصادر'); true`);
    await pointerClick('window.sourcePickerTrigger');
    await waitFor(`document.activeElement?.type === 'search' && Boolean(document.querySelector('.sourcePicker[open]'))`, 'Arabic mobile source picker did not focus search');
    assert.equal(await evaluate(`getComputedStyle(document.querySelector('.sourcePicker')).direction`), 'rtl');
    await pointerClick(`document.querySelector('.sourcePicker[open] header button')`);
    await waitFor(`!document.querySelector('.sourcePicker[open]') && document.activeElement === window.sourcePickerTrigger`, 'Arabic mobile Close did not restore focus');
    await screen('assistant-arabic-mobile');
    console.log(JSON.stringify({ homeComposer: true, filePicker: true, multiFileDrop: true, automaticSourceSelection: true,
      failedFileRetry: true, removingAttachmentKeptDocument: true, keyboardSubmit: true, stopAndRetry: true, inlineCitationPreview: true,
      documentComparison: true, businessReportDraft: true, rtlDarkMobile: true, sourcePickerEscapeFocus: true,
      sourcePickerKeyboardSelection: true, sourcePickerArabicMobilePointerFocus: true }));
  }
  if (verifyStreamFaults) {
    await evaluate(`(() => {
      const fetchReal = window.fetch.bind(window);
      window.wireTurns = [];
      window.wireAborts = 0;
      window.fetch = (url, options) => {
        if (url !== '/api/chat/stream') return fetchReal(url, options);
        const turn = JSON.parse(options.body);
        const attempt = window.wireTurns.push(turn);
        const encoder = new TextEncoder();
        const write = (controller, text) => controller.enqueue(encoder.encode(text));
        return Promise.resolve(new Response(new ReadableStream({
          async start(controller) {
            options.signal.addEventListener('abort', () => window.wireAborts++, { once: true });
            write(controller, '{"type":"status","stage":"generating"}\\n{"type":"heart');
            await new Promise(resolve => setTimeout(resolve, 100));
            write(controller, 'beat"}\\n{"type":"claim","text":"Provisional offline claim"}\\n');
            await new Promise(resolve => setTimeout(resolve, 150));
            if (attempt === 2) write(controller, 'null\\n');
            if (attempt === 3) write(controller, JSON.stringify({ type: 'final', answer: {
              conversation_id: 801, assistant_message_id: 802, answer: 'Verified offline result', model: 'local-excerpts', sources: [] } }) + '\\n');
            controller.close();
          },
        }), { headers: { 'Content-Type': 'application/x-ndjson',
                        'X-Request-Id': 'd59d6f16-12a8-4567-8bfd-fa4b721a3d9d' } }));
      };
      [...document.querySelectorAll('.workspaceNav button')].find(button => button.textContent === 'Home').click();
    })()`);
    await waitFor(`Boolean(document.querySelector('#question'))`, 'Composer was not available');
    await evaluate(`document.querySelector('#question').focus()`);
    await send('Input.insertText', { text: 'Test offline stream recovery' });
    const submit = `document.querySelector('.knowledgeComposer .sendQuestion')`;
    for (const attempt of [1, 2, 3]) {
      await waitFor(`!(${submit})?.disabled`, 'The interrupted turn was not retryable');
      await evaluate(submit + '.click()');
      await waitFor(`document.querySelector('.provisionalAnswer')?.textContent.includes('Provisional offline claim')`,
        'A provisional update did not survive the Home-to-chat transition or incremental network reads');
      if (attempt < 3) {
        await waitFor(`document.querySelector('[role="alert"]')?.textContent.includes('d59d6f16-12a8-4567-8bfd-fa4b721a3d9d') &&
          !document.querySelector('.provisionalAnswer')`, 'An invalid or incomplete response did not produce a clear error');
        assert.equal(await evaluate(`document.querySelectorAll('.thread .message').length`), 0);
      }
    }
    await waitFor(`document.querySelector('.thread .answerContent')?.textContent === 'Verified offline result'`, 'Retry final message did not render');
    assert.equal(await evaluate(`new Set(window.wireTurns.map(turn => turn.client_turn_id)).size`), 1);
    assert.equal(await evaluate(`window.wireAborts`), 0);
    assert.equal(await evaluate(`document.querySelectorAll('.thread .message').length`), 2);
    console.log(JSON.stringify({ partialNetworkFrames: true, rerenderDuringStreaming: true, missingFinalRejected: true,
      malformedEventRejected: true, sameTurnRetried: true, browserAborts: 0 }));
  }
  if (verifyAuth) {
    if (verifyChat && await evaluate(`Boolean(document.querySelector('dialog[open]'))`)) {
      await send('Input.dispatchKeyEvent', { type: 'keyDown', key: 'Escape', code: 'Escape', windowsVirtualKeyCode: 27 });
      await send('Input.dispatchKeyEvent', { type: 'keyUp', key: 'Escape', code: 'Escape', windowsVirtualKeyCode: 27 });
      await waitFor(`!document.querySelector('dialog[open]')`, 'Search preview remained open before authentication checks');
    }
    async function signOut() {
      await evaluate(`[...document.querySelectorAll('header summary')].find(el => el.textContent.trim() === 'Preview accessibility' ||
        el.textContent.trim() === 'Browser registration').click()`);
      await evaluate(`[...document.querySelectorAll('header button')].find(el => el.textContent.trim() === 'Sign out').click()`);
      await waitFor(`Boolean(document.querySelector('.authCard form'))`, 'Sign-out did not return to authentication');
    }
    await signOut();
    for (const [locale, message, offlineMessage] of [
      ['en', 'Invalid email or password.', 'The server is unavailable. Try again shortly.'],
      ['ar', 'البريد الإلكتروني أو كلمة المرور غير صحيحة.', 'الخادم غير متاح حاليًا. حاول مجددًا بعد قليل.'],
    ]) {
      await evaluate(`(() => {
        const select = document.querySelector('.authCard select');
        select.value = ${JSON.stringify(locale)};
        select.dispatchEvent(new Event('change', { bubbles: true }));
      })()`);
      await waitFor(`document.documentElement.lang === ${JSON.stringify(locale)}`, 'Authentication language did not change');
      await evaluate(`(() => {
        const form = document.querySelector('.authCard form');
        form.elements.email.value = ${JSON.stringify('preview-' + identity + '@example.com')};
        form.elements.password.value = 'synthetic-invalid-password';
        form.requestSubmit();
      })()`);
      await waitFor(`Boolean([...document.querySelectorAll('.authCard [role="alert"]')].find(el => el.textContent === ${JSON.stringify(message)}))`,
        'Failed authentication message was not announced in ' + locale);
      await send('Network.enable');
      const latency = { latency: 0, downloadThroughput: -1, uploadThroughput: -1 };
      await send('Network.emulateNetworkConditions', { offline: true, ...latency });
      try {
        await evaluate(`document.querySelector('.authCard form').requestSubmit()`);
        await waitFor(`document.querySelector('.authCard [role="alert"]')?.textContent === ${JSON.stringify(offlineMessage)}`,
          'Disconnected authentication did not display a localized alert in ' + locale);
      } finally {
        await send('Network.emulateNetworkConditions', { offline: false, ...latency });
      }
    }
    await evaluate(`(() => {
      const select = document.querySelector('.authCard select');
      select.value = 'en';
      select.dispatchEvent(new Event('change', { bubbles: true }));
    })()`);
    await evaluate(`(() => {
      const form = document.querySelector('.authCard form');
      form.elements.email.value = ${JSON.stringify('preview-' + identity + '@example.com')};
      form.elements.password.value = ${JSON.stringify(password)};
      form.requestSubmit();
    })()`);
    await waitFor(`Boolean(document.querySelector('.workspaceNav'))`, 'Sign-in did not open the workspace');
    await evaluate(`[...document.querySelectorAll('.workspaceNav button')].find(el => el.textContent === 'Documents').click()`);
    await waitFor(`document.querySelector('#workspace-heading')?.textContent === 'Documents'`, 'Language test did not reach the document view');
    async function setLanguage(language) {
      await evaluate(`(() => {
        document.querySelectorAll('header .profileMenu summary')[2].click();
        const select = document.querySelector('header details[open] select');
        select.value = ${JSON.stringify(language)};
        select.dispatchEvent(new Event('change', { bubbles: true }));
      })()`);
      await waitFor(`document.documentElement.lang === ${JSON.stringify(language)}`, 'Account language change did not apply');
      await evaluate(`document.querySelector('header details[open]')?.removeAttribute('open')`);
    }
    const viewHeadings = {
      en: ['Home', 'AI Assistant', 'Conversations', 'Search', 'Documents', 'Compare documents', 'Business reports',
        'Spreadsheet analytics', 'Usage analytics', 'Feedback review', 'Organization'],
      ar: ['الرئيسية', 'المساعد الذكي', 'المحادثات', 'البحث', 'المستندات', 'مقارنة المستندات', 'تقارير الأعمال',
        'تحليل جداول البيانات', 'تحليلات الاستخدام', 'مراجعة الملاحظات', 'المؤسسة'],
    };
    async function visitWorkspaceViews(language) {
      for (const width of [390, 768, 1280, 1440]) {
        await send('Emulation.setDeviceMetricsOverride', { width, height: 800, deviceScaleFactor: 1, mobile: false });
        for (const heading of viewHeadings[language]) {
          await evaluate(`document.querySelector('button[aria-controls="workspace-sidebar"][aria-expanded="false"]')?.click()`);
          const button = `[...document.querySelectorAll('.workspaceNav button')].find(el => el.textContent === ${JSON.stringify(heading)})`;
          await waitFor(`Boolean(${button} && !${button}.disabled)`, 'Workspace navigation unavailable for ' + heading);
          await evaluate(`${button}.click()`);
          await waitFor(`document.querySelector('#workspace-heading')?.textContent === ${JSON.stringify(heading)}`, 'Untranslated workspace heading');
          assert(await evaluate('document.documentElement.scrollWidth <= innerWidth'), `${language} ${heading} overflow at ${width}`);
        }
      }
    }
    await setLanguage('ar');
    assert.equal(await evaluate('document.documentElement.dir'), 'rtl');
    assert.equal(await evaluate(`document.querySelector('#workspace-heading').textContent`), 'المستندات');
    const expectedReady = syntheticScreening ? 'جاهز للاختبار ببيانات اصطناعية (غير مفحوص)' : 'جاهز';
    await waitFor(`document.querySelector('.document .status.ready')?.textContent === ${JSON.stringify(expectedReady)}`,
      'Arabic document status does not match the screening policy');
    await waitFor(`[...document.querySelectorAll('button')].some(el => el.textContent === 'معاينة المستند')`,
      'The document preview action is unavailable in the Arabic shell');
    await evaluate(`[...document.querySelectorAll('button')].find(el => el.textContent === 'معاينة المستند').click()`);
    await waitFor(`document.querySelector('dialog[open] h2')?.textContent === 'معاينة المستند' &&
      document.querySelector('dialog[open]')?.textContent.includes('25 days')`, 'Arabic preview did not preserve its English source passage');
    await evaluate(`[...document.querySelectorAll('dialog[open] button')].find(el => el.textContent === 'إغلاق المعاينة').click()`);
    for (const width of [320, 768, 1280, 1440]) {
      await send('Emulation.setDeviceMetricsOverride', { width, height: 800, deviceScaleFactor: 1, mobile: false });
      assert(await evaluate('document.documentElement.scrollWidth <= innerWidth'), 'RTL shell overflow at ' + width);
    }
    await visitWorkspaceViews('ar');
    await evaluate(`localStorage.removeItem('knowledge-interface-locale'); true`);
    await send('Page.reload');
    await waitFor(`document.documentElement.dir === 'rtl' && Boolean(document.querySelector('.workspaceNav'))`,
      'Account language did not survive a reload');
    assert.equal(await evaluate(`(async () => {
      const token = sessionStorage.getItem('knowledge-token');
      return (await fetch('/api/logout', { method: 'POST', headers: { Authorization: 'Bearer ' + token } })).status;
    })()`), 204);
    await evaluate(`document.querySelector('button[aria-controls="workspace-sidebar"][aria-expanded="false"]')?.click()`);
    await evaluate(`[...document.querySelectorAll('.workspaceNav button')].find(el => el.textContent === 'تقارير الأعمال').click()`);
    await waitFor(`document.querySelector('.authCard [role="alert"]')?.textContent === 'انتهت جلستك. سجّل الدخول للمتابعة.'`,
      'Revoked session did not return the user to localized sign-in');
    await evaluate(`(() => {
      const form = document.querySelector('.authCard form');
      form.elements.email.value = ${JSON.stringify('preview-' + identity + '@example.com')};
      form.elements.password.value = ${JSON.stringify(password)};
      form.requestSubmit();
    })()`);
    await waitFor(`document.documentElement.dir === 'rtl' && Boolean(document.querySelector('.workspaceNav'))`,
      'Sign-in after session expiry did not restore the Arabic preference');
    await setLanguage('en');
    await visitWorkspaceViews('en');
    await signOut();
    await evaluate(`document.querySelector('.authCard .link').click()`);
    await waitFor(`Boolean(document.querySelector('.authCard [name="password_confirmation"]'))`, 'Registration form is missing');
    await evaluate(`(() => {
      const form = document.querySelector('.authCard form');
      form.elements.name.value = 'Browser registration';
      form.elements.email.value = ${JSON.stringify('register-' + identity + '@example.com')};
      form.elements.password.value = ${JSON.stringify(password)};
      form.elements.password_confirmation.value = ${JSON.stringify(password)};
      form.requestSubmit();
    })()`);
    await waitFor(`Boolean(document.querySelector('.workspaceNav'))`, 'Registration did not open the workspace');
    await signOut();
    console.log(JSON.stringify({ browserLogin: true, browserRegistration: true, browserLogout: true, persistedArabicShell: true,
      headingsPerLanguage: viewHeadings.en.length, bilingualViewWidths: [390, 768, 1280, 1440], bilingualInvalidCredentials: true,
      bilingualOfflineAuthenticationRecovery: true, arabicRevokedSessionRecovery: true }));
  }
  console.log(JSON.stringify({ widths, keyboardDismissal: true, focusRestored: true, mixedDirectionPlainText: true }));
} finally {
  await command('Browser.close').catch(() => browser.kill());
  const closed = await Promise.race([exited.then(() => true), delay(4000, false)]);
  if (closed) await rm(profile, { recursive: true, force: true, maxRetries: 4 }).catch(() => {});
}
