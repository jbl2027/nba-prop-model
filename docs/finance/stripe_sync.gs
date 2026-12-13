/**
 * PropPredictor Books: daily Stripe -> "Stripe" tab sync (Google Apps Script).
 *
 * Setup (once, after Stripe goes live):
 *  1. In Stripe: Developers > API keys > Create restricted key, name "Books sheet",
 *     permission Balance: Read (nothing else). Copy the rk_live_... key.
 *  2. In the sheet: Extensions > Apps Script. Paste this file over the default code, save.
 *  3. Project Settings (gear) > Script Properties > Add: STRIPE_KEY = the rk_live_ key.
 *  4. Run setup() once and approve the permissions. It imports everything so far and
 *     schedules syncStripe() every day around 6 AM.
 *
 * Every Stripe balance transaction becomes ledger rows (Date, Description, Account, Amount,
 * Paid from / to, Stripe ID): a charge -> Subscription revenue (gross) + Payment processing fees;
 * refunds and lost disputes -> Refunds and chargebacks; payouts -> Stripe payout (Stripe -> Bank).
 * Rows are matched on Stripe ID, so re-running never duplicates anything.
 * Nothing before START (below) is imported.
 */
const TAB = 'Stripe';
const TZ = 'America/New_York';
// Only Stripe activity from this moment on is imported (user 2026-12-13: older activity on the account is not this business).
const START = '2026-12-13T00:00:00-05:00';

function setup() {
  ScriptApp.getProjectTriggers()
    .filter(t => t.getHandlerFunction() === 'syncStripe')
    .forEach(t => ScriptApp.deleteTrigger(t));
  ScriptApp.newTrigger('syncStripe').timeBased().everyDays(1).atHour(6).inTimezone(TZ).create();
  syncStripe();
}

function syncStripe() {
  const key = PropertiesService.getScriptProperties().getProperty('STRIPE_KEY');
  if (!key) throw new Error('Add STRIPE_KEY in Project Settings > Script Properties.');
  if (key.indexOf('_test_') !== -1 &&
      PropertiesService.getScriptProperties().getProperty('ALLOW_TEST') !== 'yes') {
    throw new Error('STRIPE_KEY is a test-mode key; test charges would land in the books.');
  }
  const sheet = SpreadsheetApp.getActive().getSheetByName(TAB);
  const last = sheet.getLastRow();
  const ids = new Set(last > 1 ? sheet.getRange(2, 6, last - 1, 1).getValues().map(r => String(r[0])) : []);

  const since = Math.floor(new Date(START).getTime() / 1000);

  const rows = [];
  let after = null;
  for (let page = 0; page < 200; page++) {            // 100 per page; stops when Stripe says no more
    let url = 'https://api.stripe.com/v1/balance_transactions?limit=100&created%5Bgte%5D=' + since;
    if (after) url += '&starting_after=' + encodeURIComponent(after);
    const res = UrlFetchApp.fetch(url, {headers: {Authorization: 'Bearer ' + key}, muteHttpExceptions: true});
    if (res.getResponseCode() !== 200) throw new Error('Stripe ' + res.getResponseCode() + ': ' + res.getContentText().slice(0, 300));
    const body = JSON.parse(res.getContentText());
    let allKnown = body.data.length > 0;
    body.data.forEach(t => {
      if (t.created < since) return;
      toRows(t).forEach(r => { if (!ids.has(r[5])) { rows.push(r); ids.add(r[5]); allKnown = false; } });
    });
    if (!body.has_more || allKnown) break;              // newest first: a page we already have = done
    after = body.data[body.data.length - 1].id;
  }
  if (rows.length) {
    rows.sort((a, b) => a[0] - b[0]);
    sheet.getRange(sheet.getLastRow() + 1, 1, rows.length, 6).setValues(rows);
  }
  console.log('Stripe sync: ' + rows.length + ' new rows');
}

function toRows(t) {
  const day = Utilities.parseDate(Utilities.formatDate(new Date(t.created * 1000), TZ, 'yyyy-MM-dd'), TZ, 'yyyy-MM-dd');
  const amt = t.amount / 100, fee = t.fee / 100;
  const desc = (t.description || t.type || '').slice(0, 120);
  const cat = t.reporting_category || t.type;
  const out = [];
  const add = (suffix, label, account, amount, from) => out.push([day, label, account, amount, from, t.id + suffix]);
  if (cat === 'charge' || cat === 'payment') {
    add(':gross', 'Stripe charge: ' + desc, 'Subscription revenue', amt, 'Stripe');
  } else if (cat === 'refund' || cat === 'dispute' || cat === 'payment_refund') {
    add(':gross', 'Stripe ' + cat + ': ' + desc, 'Refunds and chargebacks', -amt, 'Stripe');
  } else if (cat === 'dispute_reversal') {
    add(':gross', 'Dispute won: ' + desc, 'Refunds and chargebacks', -amt, 'Stripe');
  } else if (cat === 'payout' || cat === 'payout_reversal') {
    add(':gross', cat === 'payout' ? 'Stripe payout to bank' : 'Stripe payout returned', 'Stripe payout', -amt, 'Stripe');
  } else if (cat === 'fee') {
    add(':gross', 'Stripe fee: ' + desc, 'Payment processing fees', -amt, 'Stripe');
  } else if (amt !== 0) {
    add(':gross', 'Stripe ' + cat + ': ' + desc, 'Other expenses', -amt, 'Stripe');
  }
  if (fee !== 0) add(':fee', 'Stripe fee on ' + t.id, 'Payment processing fees', fee, 'Stripe');
  return out;
}
