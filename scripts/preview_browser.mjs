// Run against a disposable local stack in AI_MODE=local. Requires Node 24 and Chromium.
import assert from 'node:assert/strict';
import { spawn } from 'node:child_process';
import { randomUUID } from 'node:crypto';
import { mkdir, mkdtemp, readFile, rm } from 'node:fs/promises';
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
const comparisonWorkbook = verifyWorkbook
  ? (await readFile(new URL('../samples/spreadsheet-acceptance.xlsx', import.meta.url))).toString('base64') : '';
assert(chromePath && origin, 'Provide the Chrome executable and local disposable frontend URL.');
assert.match(origin, /^http:\/\/127\.0\.0\.1:\d+$/);
const profile = await mkdtemp(join(tmpdir(), 'knowledge-preview-'));
const browser = spawn(chromePath, ['--headless=new', '--disable-gpu', '--no-first-run', '--remote-debugging-pipe',
  '--no-default-browser-check', '--user-data-dir=' + profile, 'about:blank'],
{ stdio: ['ignore', 'ignore', 'ignore', 'pipe', 'pipe'] });
let requestId = 0;
let buffered = '';
const pending = new Map();
const exited = once(browser, 'exit');
browser.stdio[4].setEncoding('utf8').on('data', chunk => {
  buffered += chunk;
  let end;
  while ((end = buffered.indexOf('\0')) !== -1) {
    const { id, result, error } = JSON.parse(buffered.slice(0, end));
    buffered = buffered.slice(end + 1);
    pending.get(id)?.(result, error);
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
      ${verifySpreadsheet ? "'policy.csv', { type: 'text/csv' }" : "'policy.txt', { type: 'text/plain' }"}));
    const document = await send('/documents', { method: 'POST', headers, body: form });
    const deadline = performance.now() + 18000;
    while (performance.now() < deadline) {
      const state = await send('/documents/' + document.id, { headers });
      if (state.status === 'ready') {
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
  await send('Page.reload');
  await waitFor('Boolean(document.querySelector(".workspaceNav"))', 'Workspace navigation missing');
  await evaluate(`[...document.querySelectorAll('.workspaceNav button')].find(el => el.textContent === 'Documents').click()`);
  await waitFor(`[...document.querySelectorAll('button')].some(el => el.textContent === 'Preview document')`, 'Preview action missing');
  await evaluate(`(() => {
    const card = [...document.querySelectorAll('.document')].find(el => el.textContent.includes(${JSON.stringify(verifySpreadsheet ? 'policy.csv' : 'policy.txt')}));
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
      await evaluate(`window.print = () => { document.body.dataset.printRequested = 'yes'; };
        [...document.querySelectorAll('button')].find(el => el.textContent === 'Print or save PDF').click(); true`);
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
        charts: ['bar', 'pie', 'donut', 'line', 'area', 'scatter'], chartFilter: true, januaryTotal: '14.25' }));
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
    await waitFor(`document.querySelector('.thread .assistant p')?.textContent.includes('25 days')`, 'Verified stream answer did not render');
    assert.equal(await evaluate(`Boolean(document.querySelector('.thread .assistant .sources'))`), true);
    assert.equal(await evaluate(`document.querySelector('[aria-label="Provisional answer"]') === null`), true);
    console.log(JSON.stringify({ localStreamingRoute: true, verifiedCitation: true }));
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
      en: ['Overview', 'AI Assistant', 'Conversations', 'Search', 'Documents', 'Compare documents', 'Business reports',
        'Spreadsheet analytics', 'Usage analytics', 'Feedback review', 'Organization'],
      ar: ['نظرة عامة', 'المساعد الذكي', 'المحادثات', 'البحث', 'المستندات', 'مقارنة المستندات', 'تقارير الأعمال',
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
    await waitFor(`document.querySelector('.document .status.ready')?.textContent === 'جاهز'`, 'Document status is untranslated');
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
