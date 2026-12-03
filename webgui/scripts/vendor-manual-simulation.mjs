// Real browser smoke test for the explicitly isolated, mock-only station.
import assert from 'node:assert/strict';
import process from 'node:process';
import { log } from 'node:console';
import { readFileSync, appendFileSync } from 'node:fs';
import { firefox } from 'playwright';
const { url, password, marker } = JSON.parse(readFileSync(process.argv[2], 'utf8'));
assert.match(url, /^http:\/\/127\.0\.0\.1:\d+$/);
const browser = await firefox.launch({ headless: true });
try {
  const page = await browser.newPage({ locale: 'en-US' });
  const mark = name => appendFileSync(marker, JSON.stringify({name}) + '\n');
  await page.goto(url);
  await page.getByLabel('User name', {exact:true}).fill('simoperator');
  await page.getByLabel('Password', {exact:true}).fill(password);
  await page.getByRole('button',{name:'Sign in',exact:true}).click();
  await page.locator('.vision-workspace').waitFor();
  await page.getByRole('button',{name:'Open navigation',exact:true}).click();
  await page.getByRole('dialog',{name:'Navigation',exact:true}).getByRole('button',{name:'NERO',exact:true}).click();
  await page.getByRole('heading',{name:'NERO MANUAL — simulation',exact:true}).waitFor();
  const focus=page.getByRole('button',{name:'Focus keyboard input',exact:true});
  await focus.click();
  const surface=page.getByRole('group',{name:'Hold a motion key in simulation',exact:true});
  assert.equal(await surface.evaluate(el=>el.ownerDocument.activeElement===el),true);
  mark('release_start');await page.waitForTimeout(100);
  await page.keyboard.down('PageUp');await page.waitForTimeout(1200);await page.keyboard.up('PageUp');
  await page.waitForTimeout(850);mark('release_settled');
  await page.waitForTimeout(850);mark('release_end');
  let block=false;
  await page.route('**/api/v1/simulation/servo',route=>
    block && route.request().method()==='POST' ? route.abort('failed') : route.continue());
  await focus.click();
  mark('loss_start');await page.waitForTimeout(100);
  await page.keyboard.down('PageUp');await page.waitForTimeout(1200);
  block=true;await page.waitForTimeout(500);await page.keyboard.up('PageUp');
  await page.waitForTimeout(850);mark('loss_settled');
  await page.waitForTimeout(850);mark('loss_end');await page.waitForTimeout(150);
  log('Real WebGUI: release and interrupted input completed');
} finally { await browser.close(); }
