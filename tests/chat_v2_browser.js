// Drives a real browser through the new chat's "dropped connection" cases. Run by tests/test_chat_v2_browser.py,
// which starts a server and passes BASE_URL, CHAT_USER and CHAT_PASS. Prints "OK" at the end; any failure exits non-zero.
const { chromium } = require('playwright');
const BASE = process.env.BASE_URL, USER = process.env.CHAT_USER, PASS = process.env.CHAT_PASS;
const SHOT = process.env.SHOT_DIR || '';

function check(ok, what) { if (!ok) throw new Error('FAILED: ' + what); console.log('ok -', what); }
const sleep = ms => new Promise(r => setTimeout(r, ms));

async function signIn(page) {
  await page.goto(BASE + '/');
  await page.fill('#loginUsername', USER);
  await page.fill('#loginPassword', PASS);
  await page.click('#loginForm button[type=submit]');
  await page.waitForFunction(() => !document.getElementById('emailForm').hidden || document.getElementById('loginLayer').classList.contains('hidden'));
  if (await page.isVisible('#emailForm')) {   // the first sign-in asks for an email address
    await page.fill('#myEmail', 'person@example.com');
    await page.fill('#myEmailAgain', 'person@example.com');
    await page.click('#emailForm button[type=submit]');
  }
  await page.waitForFunction(() => !document.getElementById('profileForm').hidden || document.getElementById('loginLayer').classList.contains('hidden'));
  if (await page.isVisible('#profileForm')) {   // and then for a phone number
    await page.fill('#profilePhone', '9876543210');
    await page.click('#profileForm button[type=submit]');
  }
  await page.waitForSelector('#chatInput', { timeout: 20000 });
}
async function replyCount(page, text) { return page.locator('.cx-msg.ai .cx-text', { hasText: text }).count(); }

(async () => {
  const browser = await chromium.launch();
  const context = await browser.newContext({ viewport: { width: 390, height: 800 }, deviceScaleFactor: 1 });
  const page = await context.newPage();
  const errors = [];
  page.on('pageerror', e => errors.push(String(e)));
  page.on('console', m => { if (m.type() === 'error' && /Content Security Policy/i.test(m.text())) errors.push(m.text()); });
  const requestIds = new Set();
  let dropEvents = false;
  await context.route('**/api/ai/turns', route => { if (route.request().method() === 'POST') { try { requestIds.add(JSON.parse(route.request().postData()).client_request_id); } catch (e) {} } route.continue(); });
  await context.route('**/api/ai/turns/*/events*', route => (dropEvents ? route.abort() : route.continue()));

  if (process.env.DEBUG_NET) page.on('request', r => { if (r.url().includes('/api/')) console.log('REQ', r.method(), r.url().replace(BASE, '')); });
  await signIn(page);

  // 1. Plain send: the reply shows once and nothing is left in storage.
  await page.fill('#chatInput', 'What is on my plate today?');
  await page.click('#chatSend');
  await page.waitForSelector('.cx-msg.ai:not(.thinking)', { timeout: 30000 });
  check(requestIds.size === 1, 'one turn was sent');
  check((await page.locator('.cx-msg.ai:not(.thinking)').count()) === 1, 'one reply on screen');
  check((await page.evaluate(() => sessionStorage.getItem('studioos-chat-turn'))) === null, 'storage cleared after the reply');
  if (SHOT) await page.screenshot({ path: SHOT + '/chat_v2_reply.png' });

  // 2. Connection drops while the turn runs, then comes back: the reply shows exactly once.
  dropEvents = true;
  await page.fill('#chatInput', 'What is on my plate this week?');
  await page.click('#chatSend');
  await page.waitForFunction(() => !!sessionStorage.getItem('studioos-chat-turn'), null, { timeout: 10000 });   // the turn is remembered: now cut the connection
  await context.setOffline(true);
  await sleep(3500);
  check((await page.locator('.cx-msg.ai.thinking').count()) === 1, 'still waiting while offline');
  check((await page.locator('.cx-msg.ai:not(.thinking)').count()) === 1, 'no second reply while offline');
  if (SHOT) await page.screenshot({ path: SHOT + '/chat_v2_offline.png' });
  dropEvents = false;
  await context.setOffline(false);
  await page.waitForFunction(() => document.querySelectorAll('.cx-msg.ai:not(.thinking)').length === 2, null, { timeout: 30000 });
  await sleep(2500);
  check((await page.locator('.cx-msg.ai:not(.thinking)').count()) === 2, 'reply appeared once after coming back online');
  check(requestIds.size === 2, 'resending after the drop kept the same request id (no duplicate turn)');
  check((await page.evaluate(() => sessionStorage.getItem('studioos-chat-turn'))) === null, 'storage cleared again');

  // 3. Reload while the turn is unfinished: the page picks it up again.
  dropEvents = true;
  await page.fill('#chatInput', 'What is on my plate next week?');
  await page.click('#chatSend');
  await page.waitForSelector('.cx-thinking-row', { timeout: 10000 });
  await page.waitForFunction(() => { try { return !!JSON.parse(sessionStorage.getItem('studioos-chat-turn')).turn_id; } catch (e) { return false; } }, null, { timeout: 10000 });
  dropEvents = false;
  await page.reload();
  await page.waitForFunction(() => document.querySelectorAll('.cx-msg.ai:not(.thinking)').length === 3, null, { timeout: 30000 });
  await sleep(2000);
  check((await page.locator('.cx-msg.ai:not(.thinking)').count()) === 3, 'reload mid-turn resumed and showed the reply once');
  check(requestIds.size === 3, 'reload did not start a new turn');
  check((await page.evaluate(() => sessionStorage.getItem('studioos-chat-turn'))) === null, 'storage cleared after resumed reply');

  // 4. Stop calls cancel and forgets the turn.
  let cancelled = 0;
  await context.route('**/api/ai/turns/*/cancel', route => { cancelled++; route.continue(); });
  dropEvents = true;
  await page.fill('#chatInput', 'What is on my plate in a fortnight?');
  await page.click('#chatSend');
  await page.waitForFunction(() => { try { return !!JSON.parse(sessionStorage.getItem('studioos-chat-turn')).turn_id; } catch (e) { return false; } }, null, { timeout: 10000 });
  const stoppedId = await page.evaluate(() => JSON.parse(sessionStorage.getItem('studioos-chat-turn')).turn_id);
  const beforeStop = await page.locator('.cx-msg.ai:not(.thinking)').count();
  await page.click('.cx-stop');
  await page.waitForFunction(() => !document.querySelector('.cx-msg.ai.thinking'), null, {timeout: 15000});
  const result = await page.evaluate(async id => (await fetch('/api/ai/turns/' + encodeURIComponent(id))).json(), stoppedId);
  if (result.status === 'cancelled') {
    await page.waitForSelector('text=Reply stopped', {timeout: 10000});
    check(await page.locator('.cx-msg.ai:not(.thinking)').count() === beforeStop, 'cancelled turn adds no answer');
  } else {
    check(result.status === 'done' && result.reply_message_id, 'only a confirmed save may win the stop race');
    check(await page.locator('.cx-msg.ai:not(.thinking)').count() === beforeStop + 1, 'one saved reply after Stop');
  }
  check(cancelled === 1, 'Stop asked the server to cancel the turn');
  check((await page.evaluate(() => sessionStorage.getItem('studioos-chat-turn'))) === null, 'storage cleared after Stop');
  dropEvents = false;

  // 5. A server fault while sending: the SAME request id is sent again and one reply shows.
  let failNext = 0;
  const attempts = [];
  await context.route('**/api/ai/turns', route => {
    if (route.request().method() !== 'POST') return route.fallback();
    try { attempts.push(JSON.parse(route.request().postData()).client_request_id); } catch (e) {}
    if (failNext > 0) { failNext--; return route.fulfill({ status: 503, contentType: 'application/json', body: '{"detail":"down"}' }); }
    return route.fallback();
  });
  failNext = 1;
  // Stop above can leave the saved reply on screen (that is correct when the answer was already saved),
  // so count replies relative to now instead of assuming an exact number.
  // The stopped turn may still finish on the server a moment later; let it settle before counting.
  await page.waitForFunction(() => !document.querySelector('.cx-msg.ai.thinking'), null, { timeout: 15000 });
  await sleep(4000);
  const repliesBefore = await page.locator('.cx-msg.ai:not(.thinking)').count();
  await page.fill('#chatInput', 'What is on my plate after that?');
  await page.click('#chatSend');
  await page.waitForFunction(n => document.querySelectorAll('.cx-msg.ai:not(.thinking)').length === n + 1, repliesBefore, { timeout: 30000 });
  check(attempts.length === 2 && attempts[0] === attempts[1], 'a 503 while sending was retried with the same request id (attempts: ' + JSON.stringify(attempts) + ')');
  check((await page.locator('.cx-msg.ai:not(.thinking)').count()) === repliesBefore + 1, 'one reply after the retried send');

  // 6. A stored turn that belongs to someone else is dropped, never followed.
  await page.evaluate(() => sessionStorage.setItem('studioos-chat-turn', JSON.stringify({
    request_id: 'someone-elses-request-0001', user: 'somebody-else', turn_id: '', last_seq: 0, session_id: '', body: { message: 'Not mine' } })));
  const before = attempts.length;
  await page.reload();
  await page.waitForSelector('#chatInput', { timeout: 20000 });
  await sleep(1500);
  check(attempts.length === before, 'another person\'s stored turn was not sent');
  check((await page.evaluate(() => sessionStorage.getItem('studioos-chat-turn'))) === null, 'another person\'s stored turn was cleared');

  check(errors.length === 0, 'no script or security-policy errors: ' + errors.join(' | '));
  await browser.close();
  console.log('OK');
})().catch(e => { console.error(e.message || e); process.exit(1); });
