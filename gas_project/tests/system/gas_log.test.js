const assert = require("node:assert/strict");
const test = require("node:test");
const {loadGasSources} = require("../helpers/load_gas_sources");

function createHarness() {
  const rows = [["loggedAt", "requestId", "action", "status", "errorCode", "durationMs"]];
  const properties = new Map([
    ["GAS_SECRET_KEY", "main-secret"],
    ["GAS_LOG_SECRET_KEY", "log-secret"],
    ["GAS_LOG_SPREADSHEET_ID", "log-sheet"],
  ]);
  const sheet = {
    appendRow(row) { rows.push(row); },
    getLastRow() { return rows.length; },
    deleteRows(start, count) { rows.splice(start - 1, count); },
    getRange(row, column, count, width) {
      return {getValues: () => rows.slice(row - 1, row - 1 + count).map((r) => r.slice(0, width))};
    },
  };
  const context = {
    console,
    PropertiesService: {getScriptProperties: () => ({getProperty: (key) => properties.get(key) ?? null})},
    SpreadsheetApp: {openById: () => ({getSheetByName: () => sheet, insertSheet: () => sheet})},
    ContentService: {
      MimeType: {JSON: "json"},
      createTextOutput(text) { return {text, setMimeType() { return this; }}; },
    },
  };
  loadGasSources(context);
  const post = (body) => JSON.parse(context.doPost({postData: {contents: JSON.stringify({version: 1, ...body})}}).text);
  return {context, rows, properties, post};
}

test("every doPost writes a metadata-only log row", () => {
  const {rows, post} = createHarness();
  assert.equal(post({requestId: "req-ok", secret: "main-secret", action: "system.ping", params: {}}).status, "ok");
  assert.equal(post({requestId: "req-bad", secret: "wrong", action: "system.ping", params: {}}).error.code, "unauthorized");
  assert.equal(JSON.stringify(rows.slice(1).map((r) => r.slice(1, 5))), JSON.stringify([
    ["req-ok", "system.ping", "ok", ""],
    ["req-bad", "system.ping", "error", "unauthorized"],
  ]));
  assert.equal(JSON.stringify(rows).includes("main-secret"), false);
});

test("logs.read needs the log key, filters, and is not itself logged", () => {
  const {rows, post} = createHarness();
  post({requestId: "a1", secret: "main-secret", action: "system.ping", params: {}});
  post({requestId: "a2", secret: "wrong", action: "system.ping", params: {}});
  const before = rows.length;

  assert.equal(post({requestId: "r0", secret: "main-secret", action: "system.logs.read", params: {}}).error.code, "unauthorized");
  const all = post({requestId: "r1", secret: "log-secret", action: "system.logs.read", params: {}});
  assert.equal(all.body.entries.length, 2);
  const failed = post({requestId: "r2", secret: "log-secret", action: "system.logs.read", params: {status: "error"}});
  assert.equal(JSON.stringify(failed.body.entries.map((e) => e.requestId)), '["a2"]');
  const one = post({requestId: "r3", secret: "log-secret", action: "system.logs.read", params: {requestId: "a1"}});
  assert.equal(one.body.entries.length, 1);
  assert.equal(rows.length, before);
  // The log key must not unlock other actions.
  assert.equal(post({requestId: "r4", secret: "log-secret", action: "system.ping", params: {}}).error.code, "unauthorized");
});

test("a failing log sheet never breaks the request", () => {
  const {context, properties, post} = createHarness();
  context.SpreadsheetApp.openById = () => { throw new Error("quota"); };
  assert.equal(post({requestId: "req-ok", secret: "main-secret", action: "system.ping", params: {}}).status, "ok");
  properties.delete("GAS_LOG_SPREADSHEET_ID");
  assert.equal(post({requestId: "req-2", secret: "main-secret", action: "system.ping", params: {}}).status, "ok");
});
