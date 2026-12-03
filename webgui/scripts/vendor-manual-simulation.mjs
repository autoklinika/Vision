// Real browser smoke test for the explicitly isolated, mock-only station.
import assert from 'node:assert/strict';
import process from 'node:process';
import { log } from 'node:console';
import { readFileSync, appendFileSync } from 'node:fs';
import { firefox } from 'playwright';
import { expect } from '@playwright/test';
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
  const drives=page.getByTestId('simulation-drives');
  const gate=page.getByTestId('simulation-gate');
  const enable=page.getByRole('button',{name:'ENABLE',exact:true});
  await drives.waitFor();
  assert.match(await drives.innerText(),/J1: OFF.*J7: OFF/);
  assert.match(await gate.innerText(),/Closed/);
  assert.equal(await focus.isDisabled(),true);
  await enable.click();
  await expect(drives).toHaveText(/J1: ON.*J7: ON/,{timeout:12000});
  await expect(gate).toHaveText(/Open/);
  assert.equal(await focus.isEnabled(),true);

  await focus.click();
  const surface=page.getByRole('group',{name:'Hold a motion key in simulation',exact:true});
  assert.equal(await surface.evaluate(el=>el.ownerDocument.activeElement===el),true);
  // Optional complete keyboard matrix in the isolated mock only.
  if (process.env.VISION_SIM_AXES==='1') {
    const linear=page.getByLabel('Linear speed (mm/s)',{exact:true});
    const angular=page.getByLabel('Angular speed (°/s)',{exact:true});
    await linear.fill('0');
    await expect(focus).toBeDisabled();
    await expect(page.getByRole('alert')).toContainText('1–5 mm/s');
    await linear.fill('3');
    await angular.fill('1.5');
    await expect(focus).toBeEnabled();
    const codes=[['ArrowUp','ArrowUp'],['ArrowDown','ArrowDown'],['ArrowRight','ArrowRight'],
      ['ArrowLeft','ArrowLeft'],['PageUp','PageUp'],['PageDown','PageDown'],
      ['KeyE','e'],['KeyQ','q'],['KeyF','f'],['KeyR','r'],['KeyG','g'],['KeyT','t']];
    for (const [code,key] of codes) {
      await focus.click();
      mark('axis_'+code+'_start');await page.waitForTimeout(100);
      await page.keyboard.down(key);
      await expect(surface.locator('[data-input-key="'+code+'"]')).toHaveAttribute('data-held','true');
      await expect(linear).toBeDisabled();
      await page.waitForTimeout(400);
      await page.keyboard.up(key);
      await expect(surface.locator('[data-input-key="'+code+'"]')).toHaveAttribute('data-held','false');
      await expect(linear).toBeEnabled();
      await page.waitForTimeout(700);mark('axis_'+code+'_settled');
      await page.waitForTimeout(350);mark('axis_'+code+'_end');
      await page.waitForTimeout(100);
    }
    await linear.fill('5');
    await angular.fill('2');
    await focus.click();
    log('All 12 keyboard inputs and speed declarations exercised');
  }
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
  block=false;
  await page.getByRole('button',{name:'HOLD',exact:true}).click();
  await expect(gate).toHaveText(/Closed/,{timeout:12000});
  assert.match(await drives.innerText(),/J1: ON.*J7: ON/);
  assert.equal(await focus.isDisabled(),true);
  await page.waitForTimeout(850);mark('hold_settled');
  await page.waitForTimeout(850);mark('hold_end');
  await page.getByRole('button',{name:'DISABLE',exact:true}).click();
  await expect(drives).toHaveText(/J1: OFF.*J7: OFF/,{timeout:12000});
  assert.equal(await focus.isDisabled(),true);
  log('Real WebGUI: vendor ENABLE / HOLD / DISABLE and release/loss completed');
} finally { await browser.close(); }
