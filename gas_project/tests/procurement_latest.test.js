const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

const sourcePath = path.join(__dirname, "..", "src", "core_tools.gs");
const outputSourcePath = path.join(__dirname, "..", "src", "core_drive_outputs.gs");
const gatewayPath = path.join(__dirname, "..", "src", "core_gateway.gs");
const source = fs.readFileSync(sourcePath, "utf8");
const outputSource = fs.readFileSync(outputSourcePath, "utf8");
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

function loadTools(rows, files = null, driveFiles = null) {
  const file = {
    getId: () => "procurement-sheet-id",
    getName: () => "PROCUREMENT_DATA",
    getMimeType: () => "application/vnd.google-apps.spreadsheet",
    getParents: () => iterator([{ getId: () => "root" }]),
    rootAllowed: true,
    rootQueryMatch: true,
    isTrashed: () => false,
    getLastUpdated: () => new Date("2026-11-27T10:00:00Z"),
  };
  const spreadsheetFiles = files || [file];
  const allDriveFiles = driveFiles || spreadsheetFiles;
  const spreadsheet = {
    getSheetByName(name) {
      return name === "Data_Proc"
        ? { getDataRange: () => ({ getValues: () => rows }) }
        : null;
    },
    getSheets() {
      return [
        {
          getSheetId: () => 10,
          getName: () => "Data_Proc",
          getLastRow: () => rows.length,
          getLastColumn: () => headers.length,
          getRange: () => ({ getDisplayValues: () => [headers] }),
        },
      ];
    },
  };
  const context = {
    Date,
    DriveApp: {
      getRootFolder: () => ({ getId: () => "root" }),
      getFilesByName: (name) =>
        iterator(spreadsheetFiles.filter((item) => item.getName() === name)),
      getFilesByType: () => iterator(spreadsheetFiles),
      getFileById: (id) =>
        spreadsheetFiles.find((item) => item.getId() === id) || file,
      searchFiles: (query) => {
        const allowedName = query.match(/title = '([^']+)'/);
        if (allowedName) {
          return iterator(
            spreadsheetFiles.filter(
              (item) =>
                item.rootQueryMatch !== false && item.rootAllowed !== false,
            ),
          );
        }
        return iterator(allDriveFiles);
      },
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
    PropertiesService: {
      getScriptProperties: () => ({ getProperty: () => null }),
    },
  };
  vm.runInNewContext(source, context);
  vm.runInNewContext(outputSource, context);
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
  "İRSALİYE TARİHİ",
  "FATURA TARİHİ",
  "TESLİM ALINAN MİKTAR",
  "KALAN MİKTAR",
];

function record(requestNo, date, item, amount, eventDates = {}) {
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
    eventDates.deliveryDate || "",
    eventDates.invoiceDate || "",
    eventDates.receivedQuantity || 0,
    eventDates.remainingQuantity || 0,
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
  const group = result.latestByDateType.request;

  assert.equal(group.latest.date, "2099-12-11");
  assert.equal(group.latest.isFutureDate, true);
  assert.equal(group.latest.records.length, 1);
  assert.equal(group.latest.records[0].requestNo, "ST-NEW");
  assert.equal(group.latest.records[0].amountExcludingVat, 4500);
  assert.equal(group.latestNotFuture.records[0].requestNo, "ST-OLD");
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
  assert.equal(
    payload.data.latestByDateType.request.latest.records[0].requestNo,
    "ST-NEW",
  );
});

test("latest result includes all records on the newest date and skips invalid dates", () => {
  const tools = loadTools([
    headers,
    record("ST-1", new Date("2020-05-13T00:00:00Z"), "First", 20),
    record("ST-2", new Date("2020-05-13T00:00:00Z"), "Second", 30),
    record("ST-BAD", "not a date", "Invalid", 40),
    record("ST-EMPTY", "  ", "Blank", 10),
  ]);

  const result = tools.procurementGetLatest();

  assert.equal(result.latestByDateType.request.latest.records.length, 2);
  assert.deepEqual(
    Array.from(
      result.latestByDateType.request.latest.records,
      (item) => item.requestNo,
    ),
    ["ST-1", "ST-2"],
  );
  assert.equal(result.latestByDateType.request.latest.isFutureDate, false);
  assert.equal(result.latestByDateType.request.invalidDateCount, 1);
});

test("request, delivery, and invoice dates are resolved independently", () => {
  const tools = loadTools([
    headers,
    record("ST-DELIVERED", new Date("2026-05-01T00:00:00Z"), "Delivered", 20, {
      deliveryDate: new Date("2026-06-02T00:00:00Z"),
      invoiceDate: new Date("2026-06-03T00:00:00Z"),
      receivedQuantity: 1,
    }),
    record("ST-REQUESTED", new Date("2026-06-10T00:00:00Z"), "Requested", 30, {
      invoiceDate: new Date("2026-06-04T00:00:00Z"),
    }),
  ]);

  const result = tools.procurementGetLatest().latestByDateType;

  assert.equal(result.request.latest.records[0].requestNo, "ST-REQUESTED");
  assert.equal(result.delivery.latest.records[0].requestNo, "ST-DELIVERED");
  assert.equal(result.delivery.latest.records[0].receivedQuantity, 1);
  assert.equal(result.invoice.latest.records[0].requestNo, "ST-REQUESTED");
});

test("future and malformed date values are reported without replacing date meanings", () => {
  const tools = loadTools([
    headers,
    record("ST-PAST", new Date("2026-05-01T00:00:00Z"), "Past", 20, {
      deliveryDate: new Date("2026-06-02T00:00:00Z"),
      invoiceDate: new Date("2026-06-03T00:00:00Z"),
      receivedQuantity: 1,
    }),
    record("ST-FUTURE", new Date("2999-12-11T00:00:00Z"), "Future", 30, {
      deliveryDate: new Date("2999-12-12T00:00:00Z"),
      invoiceDate: 6707777,
    }),
  ]);

  const result = tools.procurementGetLatest().latestByDateType;

  assert.equal(result.delivery.latest.isFutureDate, true);
  assert.equal(result.delivery.latestNotFuture.date, "2026-06-02");
  assert.equal(result.delivery.futureDateRecordCount, 1);
  assert.equal(result.invoice.invalidDateCount, 1);
});

test("localized and spreadsheet serial dates are normalized", () => {
  const tools = loadTools([headers]);

  assert.equal(tools.procurementDateToIso("13.05.2026", "UTC"), "2026-05-13");
  assert.equal(tools.procurementDateToIso(46367, "UTC"), "2026-12-11");
});

test("quality summary returns date counters without procurement records", () => {
  const tools = loadTools([
    headers,
    record("ST-FUTURE", new Date("2099-12-11T00:00:00Z"), "Future", 30),
    record("ST-BAD", "not a date", "Invalid", 40),
  ]);

  const summary = tools.procurementQualitySummary();

  assert.equal(summary.sourceSheet, "Data_Proc");
  assert.equal(summary.latestByDateType.request.futureDateRecordCount, 1);
  assert.equal(summary.latestByDateType.request.invalidDateCount, 1);
  assert.equal("latest" in summary.latestByDateType.request, false);
  assert.equal("latestNotFuture" in summary.latestByDateType.request, false);
});

test("authenticated GAS gateway dispatches procurement quality summary", () => {
  const tools = loadTools([
    headers,
    record("ST-PAST", new Date("2020-05-13T00:00:00Z"), "Past", 20),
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
        action: "procurement_quality_summary",
        params: {},
      }),
    },
  });

  const payload = JSON.parse(response.text);
  assert.equal(payload.status, "ok", JSON.stringify(payload));
  assert.equal(
    payload.data.latestByDateType.request.futureDateRecordCount,
    0,
  );
  assert.equal("latest" in payload.data.latestByDateType.request, false);
});

test("monitor inventory finds only allowed spreadsheet tabs without row contents", () => {
  const tools = loadTools([headers, record("ST-1", "2026-01-01", "Item", 10)]);
  const inventory = tools.monitorListSpreadsheets();
  const scopes = tools.monitorGetSheetScopes({
    spreadsheetId: "procurement-sheet-id",
  });

  assert.equal(inventory.length, 1);
  assert.equal(inventory[0].spreadsheetId, "procurement-sheet-id");
  assert.equal(scopes.sheets[0].sheetId, "10");
  assert.equal(scopes.sheets[0].rowCount, 2);
  assert.equal("headers" in scopes.sheets[0], false);
});

test("other Drive files are inventoried by name only", () => {
  const nameOnlyFile = {
    getName: () => "Staff Notes.docx",
    getId: () => {
      throw new Error("file id must not be read");
    },
    getMimeType: () => {
      throw new Error("file type must not be read");
    },
    getLastUpdated: () => {
      throw new Error("file timestamp must not be read");
    },
    getParents: () => {
      throw new Error("file location must not be read");
    },
  };
  const tools = loadTools(
    [headers],
    null,
    [
      {
        getName: () => "PROCUREMENT_DATA",
        getId: () => "procurement-sheet-id",
      },
      nameOnlyFile,
    ],
  );

  assert.deepEqual(
    Array.from(tools.monitorListFileNames()),
    ["PROCUREMENT_DATA", "Staff Notes.docx"],
  );

  const searchTools = loadTools([headers], [], [nameOnlyFile]);
  assert.deepEqual(
    Array.from(
      searchTools.driveSearchFiles({ query: "Staff" }),
      (item) => ({ name: item.name }),
    ),
    [{ name: "Staff Notes.docx" }],
  );
});

test("monitor scope rejects spreadsheets outside the two approved root files", () => {
  const outsideFile = {
    getId: () => "outside-sheet-id",
    getName: () => "PROCUREMENT_DATA",
    getMimeType: () => "application/vnd.google-apps.spreadsheet",
    getParents: () => {
      throw new Error("unapproved file location must not be read");
    },
    rootAllowed: false,
    isTrashed: () => false,
  };
  const tools = loadTools([headers], [outsideFile]);

  assert.throws(
    () => tools.monitorGetSheetScopes({ spreadsheetId: "outside-sheet-id" }),
    /outside the monitoring scope/,
  );
  assert.throws(
    () =>
      tools.sheetReadRange({
        spreadsheetId: "outside-sheet-id",
        sheetName: "Data",
        rangeA1: "A1",
      }),
    /izin verilen ana dizin tablolarından biri değil/,
  );
});

test("root Sheet discovery checks candidate names before reading other metadata", () => {
  const caseVariant = {
    getName: () => "Procurement_Data",
    getId: () => {
      throw new Error("non-exact candidate id must not be read");
    },
    getLastUpdated: () => {
      throw new Error("non-exact candidate timestamp must not be read");
    },
    getUrl: () => {
      throw new Error("non-exact candidate url must not be read");
    },
    rootAllowed: true,
    rootQueryMatch: true,
  };
  const tools = loadTools([headers], [caseVariant]);

  assert.deepEqual(Array.from(tools.monitorListSpreadsheets()), []);
});

test("authenticated GAS gateway dispatches monitor scope inventory", () => {
  const tools = loadTools([headers]);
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
        action: "monitor_list_spreadsheets",
        params: {},
      }),
    },
  });

  const payload = JSON.parse(response.text);
  assert.equal(payload.status, "ok", JSON.stringify(payload));
  assert.equal(payload.data[0].spreadsheetId, "procurement-sheet-id");
});

test("monitor scope returns headers only when requested and never row data", () => {
  const tools = loadTools([headers, record("ST-1", "2026-01-01", "Item", 10)]);

  const metadata = tools.monitorSheetScope({
    spreadsheetId: "procurement-sheet-id",
    sheetId: "10",
  });
  const withHeaders = tools.monitorSheetScope({
    spreadsheetId: "procurement-sheet-id",
    sheetId: "10",
    includeHeaders: true,
  });

  assert.equal(metadata.rowCount, 2);
  assert.equal("headers" in metadata, false);
  assert.deepEqual(Array.from(withHeaders.headers), headers);
  assert.equal("values" in withHeaders, false);
  assert.equal("approvedRootSource" in withHeaders, false);
});

test("latest procurement cannot read a sheet outside the allowed Drive root", () => {
  const outsideFile = {
    getId: () => "outside-sheet-id",
    getName: () => "PROCUREMENT_DATA",
    getMimeType: () => "application/vnd.google-apps.spreadsheet",
    getParents: () => iterator([{ getId: () => "another-folder" }]),
    rootAllowed: false,
  };
  const tools = loadTools([headers], [outsideFile]);

  assert.throws(
    () => tools.procurementGetLatest(),
    /izinli PROCUREMENT_DATA Sheet bulunamadı/,
  );
});
