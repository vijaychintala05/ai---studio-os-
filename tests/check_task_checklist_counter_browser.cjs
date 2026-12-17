/* Runs the shipped task drawer in Chromium with a slow fictional task API. */
const assert = require('node:assert/strict');
const http = require('node:http');
const {chromium} = require('playwright');

const taskpanel = process.env.TASKPANEL_PATH || require.resolve('../studioos/static/taskpanel.js');
const browserPath = process.env.CHROMIUM_PATH || '/usr/bin/chromium';
(async () => {
  const server = http.createServer((_req, res) => {
    res.writeHead(200, {'content-type': 'text/html'});
    res.end('<!doctype html><main id="senseDrawer"><h1 id="senseDrawerTitle"></h1><p id="senseDrawerSub"></p><div id="senseDrawerBody"></div><div id="senseDrawerFoot"></div></main><div id="senseDrawerScrim"></div>');
  });
  await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
  const browser = await chromium.launch({executablePath: browserPath, headless: true, args: ['--no-sandbox']});
  try {
    for (const width of [360, 390]) {
      const page = await browser.newPage({viewport: {width, height: 800}, isMobile: true, hasTouch: true});
      page.setDefaultTimeout(5000);
      const pageErrors = [];
      page.on('pageerror', error => pageErrors.push(error.message));
      await page.goto(`http://127.0.0.1:${server.address().port}/`);
      await page.evaluate(() => {
        window.state = {user: {id: 1, role: 'admin', display_name: 'Fictional Manager', username: 'manager'}, projects: []};
        window.$ = id => document.getElementById(id);
        window.esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
        window.time = () => '';
        window.dayText = s => s || '';
        window.taskIsClosed = () => false;
        window.roleIn = () => true;
        window.notify = () => {};
        window.pill = (label, tone) => `<span class="tag ${tone || ''}">${label}</span>`;
        window.submissionEvidence = () => '';
        window.openSenseDrawer = (title, subtitle, body) => {
          $('senseDrawerTitle').textContent = title;
          $('senseDrawerSub').textContent = subtitle;
          $('senseDrawerBody').innerHTML = body;
        };
        window.fixture = {
          tasks: new Map([[401, {id: 401, task_code: 'TSK-401', title: 'Fictional checklist 401', project: 'Fictional Atrium', task_type_label: 'Design', priority: 'Medium', status: 'open', is_personal: false, checklist: [{text: 'First fictional check', done: false}, {text: 'Second fictional check', done: false}], subtasks: [], comments: [], review_history: [], type_fields: {}, tags: [], links: [], attachments: [], progress: 0, time_spent_minutes: 0}],
            [402, {id: 402, task_code: 'TSK-402', title: 'Fictional checklist 402', project: 'Fictional Atrium', task_type_label: 'Design', priority: 'Medium', status: 'open', is_personal: false, checklist: [{text: 'Other task check', done: false}], subtasks: [], comments: [], review_history: [], type_fields: {}, tags: [], links: [], attachments: [], progress: 0, time_spent_minutes: 0}]]),
          calls: [], delay: 250, failNext: false, pendingNext: false,
          deferGetId: null, getStarted: false, getReturned: false, releaseGet: null,
        };
        window.api = async (url, options = {}) => {
          const id = Number(url.match(/\/api\/tasks\/(\d+)/)[1]);
          if (!options.method) {
            const snapshot = structuredClone(fixture.tasks.get(id));
            if (fixture.deferGetId === id) {
              fixture.getStarted = true;
              await new Promise(resolve => { fixture.releaseGet = resolve; });
              fixture.deferGetId = null;
              fixture.getReturned = true;
            }
            return snapshot;
          }
          const checklist = JSON.parse(options.body).checklist;
          fixture.calls.push({id, checklist: structuredClone(checklist)});
          await new Promise(resolve => setTimeout(resolve, fixture.delay));
          if (fixture.failNext) { fixture.failNext = false; throw new Error('Fictional save failure'); }
          if (fixture.pendingNext) { fixture.pendingNext = false; return {direct_saved: false, ticket_id: 914}; }
          fixture.tasks.get(id).checklist = structuredClone(checklist);
          return {direct_saved: true};
        };
      });
      await page.addScriptTag({path: taskpanel});
      await page.evaluate(() => openTaskDetailDrawer(401));
      assert.deepEqual(pageErrors, [], `${width}px drawer script errors`);
      const first = page.locator('[data-tp-check-idx="0"]');
      const second = page.locator('[data-tp-check-idx="1"]');
      const count = page.locator('[data-tp-check-summary="401"]');
      assert.equal(await count.textContent(), 'Checklist (0/2)');

      // Fast second click is blocked while the first full-list PATCH is unresolved.
      await first.click();
      await page.waitForFunction(() => fixture.calls.length === 1);
      assert.equal(await page.evaluate(() => document.activeElement.dataset.tpCheckIdx), '0');
      assert.equal(await second.isDisabled(), true);
      await second.evaluate(el => el.click());
      assert.equal(await second.isChecked(), false);
      assert.equal(await page.evaluate(() => fixture.calls.length), 1);
      assert.equal(await page.evaluate(() => document.activeElement.dataset.tpCheckIdx), '0');

      // Reopening the same task during the request must reconcile the new row after success.
      await page.evaluate(async () => openTaskDetailDrawer(401));
      assert.equal(await first.isDisabled(), true);
      assert.equal(await first.isChecked(), false);
      await page.waitForFunction(() => document.querySelector('[data-tp-check-summary="401"]')?.textContent === 'Checklist (1/2)');
      await page.waitForFunction(() => !tpChecklistSaving.has(401));
      assert.equal(await first.isChecked(), true);
      assert.equal(await first.isDisabled(), false);
      assert.equal(await page.evaluate(() => fixture.tasks.get(401).checklist.map(x => x.done).join(',')), 'true,false');

      await second.click();
      await page.waitForFunction(() => fixture.calls.length === 2);
      await page.waitForFunction(() => !fixture.failNext && !tpChecklistSaving.has(401));
      assert.equal(await page.locator('[data-tp-check-idx="1"]').isChecked(), true);
      assert.equal(await page.evaluate(() => fixture.calls[1].checklist.map(x => x.done).join(',')), 'true,true');
      assert.equal(await page.evaluate(() => fixture.tasks.get(401).checklist.map(x => x.done).join(',')), 'true,true');

      // A GET that captured stale data before a successful PATCH cannot overwrite it when it returns later.
      await page.evaluate(() => {
        fixture.deferGetId = 401;
        fixture.getStarted = false;
        fixture.getReturned = false;
        openTaskDetailDrawer(401);
      });
      await page.waitForFunction(() => fixture.getStarted);
      await first.uncheck();
      await page.waitForFunction(() => fixture.calls.length === 3);
      await page.waitForFunction(() => document.querySelector('[data-tp-check-summary="401"]')?.textContent === 'Checklist (1/2)');
      assert.equal(await first.isChecked(), false);
      await page.evaluate(() => fixture.releaseGet());
      await page.waitForFunction(() => fixture.getReturned && document.querySelector('[data-tp-check-summary="401"]')?.textContent === 'Checklist (1/2)');
      assert.equal(await first.isChecked(), false);
      assert.equal(await page.evaluate(() => tpState.detailTask.checklist.map(x => x.done).join(',')), 'false,true');

      // Approval-pending responses do not change the confirmed count or fixture state.
      await page.evaluate(() => { fixture.pendingNext = true; });
      await second.uncheck();
      await page.waitForFunction(() => fixture.calls.length === 4);
      await page.waitForFunction(() => !fixture.pendingNext && !tpChecklistSaving.has(401));
      assert.equal(await count.textContent(), 'Checklist (1/2)');
      assert.equal(await second.isChecked(), true);
      assert.equal(await page.evaluate(() => fixture.tasks.get(401).checklist.map(x => x.done).join(',')), 'false,true');

      await first.check();
      await page.waitForFunction(() => fixture.calls.length === 5);
      await page.waitForFunction(() => document.querySelector('[data-tp-check-summary="401"]')?.textContent === 'Checklist (2/2)');
      assert.equal(await page.evaluate(() => fixture.calls[4].checklist.map(x => x.done).join(',')), 'true,true');
      assert.equal(await page.evaluate(() => fixture.tasks.get(401).checklist.map(x => x.done).join(',')), 'true,true');

      // A failed write leaves confirmed count and saved checklist intact.
      await page.evaluate(() => { fixture.failNext = true; });
      await second.uncheck();
      await page.waitForFunction(() => fixture.calls.length === 6);
      await page.waitForFunction(() => !fixture.failNext && !tpChecklistSaving.has(401));
      assert.equal(await second.isChecked(), true);
      assert.equal(await count.textContent(), 'Checklist (2/2)');
      assert.equal(await page.evaluate(() => fixture.tasks.get(401).checklist.map(x => x.done).join(',')), 'true,true');

      await second.uncheck();
      await page.waitForFunction(() => fixture.calls.length === 7);
      await page.waitForFunction(() => document.querySelector('[data-tp-check-summary="401"]')?.textContent === 'Checklist (1/2)');
      assert.equal(await page.evaluate(() => fixture.calls[6].checklist.map(x => x.done).join(',')), 'true,false');
      assert.equal(await page.evaluate(() => fixture.tasks.get(401).checklist.map(x => x.done).join(',')), 'true,false');

      // A late task 401 result must leave task 402's currently open drawer alone.
      await first.uncheck();
      await page.waitForFunction(() => fixture.calls.length === 8);
      await page.evaluate(() => openTaskDetailDrawer(402));
      await page.waitForFunction(() => document.querySelector('[data-tp-check-summary="402"]'));
      await page.waitForFunction(() => fixture.calls.length === 8 && !tpChecklistSaving.has(401));
      assert.equal(await page.locator('[data-tp-check-summary="402"]').textContent(), 'Checklist (0/1)');
      assert.equal(await page.evaluate(() => tpState.detailTask.id), 402);
      await page.close();
      console.log(`Chromium checklist regression passed at ${width}px`);
    }
  } finally {
    await browser.close();
    await new Promise(resolve => server.close(resolve));
  }
})().catch(err => { console.error(err); process.exitCode = 1; });
