const assert = require("node:assert/strict");
const test = require("node:test");
const {loadGasSources} = require("../helpers/load_gas_sources");

const plain = (value) => JSON.parse(JSON.stringify(value));

test("capability catalog describes every gateway action and nothing else", () => {
  const context = {};
  loadGasSources(context);
  const handlers = Object.keys(context.gatewayHandlers_()).sort();
  const catalog = plain(context.systemCapabilities());

  assert.deepEqual(catalog.map((item) => item.action).sort(), handlers);
  assert.deepEqual(Object.keys(context.GAS_ACTION_CATALOG).sort(), handlers);
  assert.ok(catalog.every((item) => item.description && item.domain !== "unknown"));
  assert.equal(catalog.find((item) => item.action === "sheets.access_check").readOnly, true);
  assert.equal(catalog.find((item) => item.action === "gmail.messages.forward").readOnly, false);
});

test("access check reports name and status per id without reading tabs or cells", () => {
  const opened = [];
  const context = {
    SpreadsheetApp: {openById: () => { throw new Error("access check must not open spreadsheets"); }},
    DriveApp: {
      getFileById(id) {
        opened.push(id);
        if (id.startsWith("gone")) throw new Error("No item with the given ID could be found, or you do not have permission to access it.");
        if (id.startsWith("deny")) throw new Error("İstenen dokümana erişim izniniz yok.");
        if (id.startsWith("bogus")) throw new Error("Geçersiz dosya veya klasör kimliği: " + id);
        return {
          getName: () => "Kasa",
          getMimeType: () => "application/vnd.google-apps.spreadsheet",
          getLastUpdated: () => new Date("2026-12-20T10:00:00Z"),
        };
      },
    },
  };
  loadGasSources(context);
  const ok = "okokokokokokokokokokokok1";
  const result = plain(context.sheetAccessCheck({
    spreadsheetIds: [ok, "goneGoneGoneGoneGoneGone1", "denyDenyDenyDenyDenyDeny1", "bad id", "bogusBogusBogusBogusBogus1"],
  }));

  assert.deepEqual(
    result.map((r) => [r.accessible, r.name || null, r.errorKind || null]),
    [[true, "Kasa", null], [false, null, "not_found_or_no_permission"], [false, null, "no_permission"], [false, null, "invalid_id"],
     [false, null, "not_found_or_no_permission"]],
  );
  assert.equal(result[0].lastUpdated, "2026-12-20T10:00:00.000Z");
  assert.equal(result[0].isSpreadsheet, true);
  assert.equal(opened.length, 4); // biçimi bozuk kimlik açılmaz
  assert.throws(() => context.sheetAccessCheck({spreadsheetIds: []}), /1-50/);
  assert.throws(() => context.sheetAccessCheck({spreadsheetIds: Array(51).fill(ok)}), /1-50/);
});

test("health keeps answering when one probe fails and reports the build version", () => {
  const context = {
    GAS_BUILD: "2026-12-23T10:00:00Z",
    Session: {getEffectiveUser: () => ({getEmail: () => "nora@dafneconstruction.com"})},
    ScriptApp: {
      AuthMode: {FULL: "FULL"},
      getAuthorizationInfo: () => ({getAuthorizationStatus: () => "NOT_REQUIRED"}),
      getProjectTriggers: () => [1, 2, 3],
    },
    MailApp: {getRemainingDailyQuota: () => { throw new Error("quota api down"); }},
    PropertiesService: {getScriptProperties: () => ({getProperty: () => "log-id"})},
  };
  loadGasSources(context);
  // build_info.js yalnızca dağıtımda yazılır; testte bağlamdaki değer kullanılır.
  const health = plain(context.systemHealth());

  assert.equal(health.version, "2026-12-23T10:00:00Z");
  assert.equal(health.accountDomain, "dafneconstruction.com");
  assert.deepEqual(health.triggers, {used: 3, limit: 20});
  assert.equal(health.mailQuotaRemaining, null);
  assert.deepEqual(health.unavailableProbes, ["mailQuotaRemaining"]);
  assert.equal(health.ok, true);
  assert.ok(health.actionCount >= 40);
});
