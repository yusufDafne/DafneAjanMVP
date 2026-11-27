const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

const sourcePath = path.join(__dirname, "..", "src", "core_tools.gs");
const gatewayPath = path.join(__dirname, "..", "src", "core_gateway.gs");
const source = fs.readFileSync(sourcePath, "utf8");
const gatewaySource = fs.readFileSync(gatewayPath, "utf8");

function iterator(items) {
  let index = 0;
  return {
    hasNext() {
      return index < items.length;
    },
    next() {
      return items[index++];
    },
  };
}

function loadTools(rows, files = null) {
  const file = {
    getId: () => "procurement-sheet-id",
    getName: () => "PROCUREMENT_DATA",
    getMimeType: () => "application/vnd.google-apps.spreadsheet",
    getParents: () => iterator([{ getId: () => "root" }]),
  };
  const spreadsheetFiles = files || [file];
  const spreadsheet = {
    getSheetByName(name) {
      return name === "Data_Proc"
        ? { getDataRange: () => ({ getValues: () => rows }) }
        : null;
    },
  };
  const context = {
    Date,
    DriveApp: {
      getRootFolder: () => ({ getId: () => "root" }),
      getFilesByName: () => iterator(spreadsheetFiles),
      getFileById: () => file,
    },
    SpreadsheetApp: {
      openById: () => spreadsheet,
    },
    Session: {
      getScriptTimeZone: () => "UTC",
    },
    Utilities: {
      formatDate: (date) => date.toISOString().slice(0, 10),
    },
  };
  vm.runInNewContext(source, context);
  return context;
}

const headers = [
  "TALEP NO",
  "TALEP TARİHİ",
  "ENVANTER",
  "BİRİM",
  "AÇIKLAMA",
  "TALEP MİKTARI",
  "TALEP DURUMU",
  "TEDARİK EDİLEN FİRMA",
  "BİRİM FİYAT",
  "PARA BİRİMİ",
  "TUTAR (KDV HARİÇ)",
  "TUTAR (KDV DAHİL)",
];

function record(requestNo, date, item, amount) {
  return [
    requestNo,
    date,
    item,
    "ADET",
    "",
    1,
    "GELDİ",
    "Tedarikçi",
    amount,
    "LYD",
    amount,
    amount,
  ];
}

test("latest procurement is selected by date, not the last sheet row", () => {
  const tools = loadTools([
    headers,
    record("ST-OLD", new Date("2026-05-13T00:00:00Z"), "Old item", 20),
    record("ST-NEW", new Date("2099-12-11T00:00:00Z"), "New item", 4500),
    record("ST-ROW-LAST", new Date("2026-04-01T00:00:00Z"), "Later row", 10),
  ]);

  const result = tools.procurementGetLatest();

  assert.equal(result.latestDate, "2099-12-11");
  assert.equal(result.isFutureDate, true);
  assert.equal(result.records.length, 1);
  assert.equal(result.records[0].requestNo, "ST-NEW");
  assert.equal(result.records[0].amountExcludingVat, 4500);
});

test("authenticated GAS gateway dispatches procurement latest action", () => {
  const tools = loadTools([
    headers,
    record("ST-NEW", new Date("2099-12-11T00:00:00Z"), "New item", 4500),
  ]);
  tools.PropertiesService = {
    getScriptProperties: () => ({ getProperty: () => "expected-secret" }),
  };
  tools.initSystemSheets = () => ({ initialized: true });
  tools.disableMasterSchedulerTrigger = () => ({ disabled: true });
  tools.ContentService = {
    MimeType: { JSON: "application/json" },
    createTextOutput: (text) => ({
      text,
      setMimeType() {
        return this;
      },
    }),
  };
  vm.runInNewContext(gatewaySource, tools);

  const response = tools.doPost({
    postData: {
      contents: JSON.stringify({
        secret: "expected-secret",
        action: "procurement_get_latest",
        params: {},
      }),
    },
  });

  const payload = JSON.parse(response.text);
  assert.equal(payload.status, "ok", JSON.stringify(payload));
  assert.equal(payload.data.records[0].requestNo, "ST-NEW");
});

test("latest result includes all records on the newest date and skips invalid dates", () => {
  const tools = loadTools([
    headers,
    record("ST-1", new Date("2020-05-13T00:00:00Z"), "First", 20),
    record("ST-2", new Date("2020-05-13T00:00:00Z"), "Second", 30),
    record("ST-BAD", "not a date", "Invalid", 40),
  ]);

  const result = tools.procurementGetLatest();

  assert.equal(result.records.length, 2);
  assert.deepEqual(
    Array.from(result.records, (item) => item.requestNo),
    ["ST-1", "ST-2"],
  );
  assert.equal(result.isFutureDate, false);
});

test("localized and spreadsheet serial dates are normalized", () => {
  const tools = loadTools([headers]);

  assert.equal(tools.procurementDateToIso("13.05.2026", "UTC"), "2026-05-13");
  assert.equal(tools.procurementDateToIso(46367, "UTC"), "2026-12-11");
});

test("latest procurement cannot read a sheet outside the allowed Drive root", () => {
  const outsideFile = {
    getId: () => "outside-sheet-id",
    getName: () => "PROCUREMENT_DATA",
    getMimeType: () => "application/vnd.google-apps.spreadsheet",
    getParents: () => iterator([{ getId: () => "another-folder" }]),
  };
  const tools = loadTools([headers], [outsideFile]);

  assert.throws(
    () => tools.procurementGetLatest(),
    /izinli PROCUREMENT_DATA Sheet bulunamadı/,
  );
});
