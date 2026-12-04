const assert = require("node:assert/strict");
const test = require("node:test");
const {loadGasSources} = require("../helpers/load_gas_sources");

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
    getName: () => "Satın Alma POG",
    getMimeType: () => "application/vnd.google-apps.spreadsheet",
    getUrl: () => "https://drive.test/procurement-sheet-id",
    getParents: () => iterator([{ getId: () => "root" }]),
    rootAllowed: true,
    rootQueryMatch: true,
    isTrashed: () => false,
    getLastUpdated: () => new Date("2026-11-27T10:00:00Z"),
  };
  const spreadsheetFiles = files || [file];
  const searchQueries = [];
  const spreadsheet = {
    getSheetByName(name) {
      return name === "Data_Proc" || name === "MonthlyPurchases"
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
        searchQueries.push(query);
        return iterator(spreadsheetFiles);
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
  loadGasSources(context);
  context.searchQueries = searchQueries;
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
const approvedSheet = {
  spreadsheetId: "procurement-sheet-id",
  approvedSpreadsheetIds: ["procurement-sheet-id"],
};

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

  const result = tools.procurementGetLatest(approvedSheet);
  const group = result.latestByDateType.request;

  assert.equal(group.latest.date, "2099-12-11");
  assert.equal(group.latest.isFutureDate, true);
  assert.equal(group.latest.records.length, 1);
  assert.equal(group.latest.records[0].requestNo, "ST-NEW");
  assert.equal(group.latest.records[0].amountExcludingVat, 4500);
  assert.equal(group.latestNotFuture.records[0].requestNo, "ST-OLD");
});

test("procurement report accepts a dynamically discovered tab name", () => {
  const tools = loadTools([
    headers,
    record("ST-NEW", new Date("2026-05-13T00:00:00Z"), "New item", 20),
  ]);

  const result = tools.procurementGetLatest({
    ...approvedSheet,
    sheetName: "MonthlyPurchases",
  });

  assert.equal(result.sourceSheet, "MonthlyPurchases");
  assert.equal(result.latestByDateType.request.latest.records[0].requestNo, "ST-NEW");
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

  const response = tools.doPost({
    postData: {
      contents: JSON.stringify({
        version: 1,
        requestId: "procurement-latest",
        secret: "expected-secret",
        action: "sheets.procurement.latest",
        params: approvedSheet,
      }),
    },
  });

  const payload = JSON.parse(response.text);
  assert.equal(payload.status, "ok", JSON.stringify(payload));
  assert.equal(
    payload.body.latestByDateType.request.latest.records[0].requestNo,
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

  const result = tools.procurementGetLatest(approvedSheet);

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

  const result = tools.procurementGetLatest(approvedSheet).latestByDateType;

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

  const result = tools.procurementGetLatest(approvedSheet).latestByDateType;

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

  const summary = tools.procurementQualitySummary(approvedSheet);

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

  const response = tools.doPost({
    postData: {
      contents: JSON.stringify({
        version: 1,
        requestId: "procurement-quality",
        secret: "expected-secret",
        action: "sheets.procurement.quality_summary",
        params: approvedSheet,
      }),
    },
  });

  const payload = JSON.parse(response.text);
  assert.equal(payload.status, "ok", JSON.stringify(payload));
  assert.equal(
    payload.body.latestByDateType.request.futureDateRecordCount,
    0,
  );
  assert.equal("latest" in payload.body.latestByDateType.request, false);
});

test("automatic Drive content monitoring is disabled", () => {
  const tools = loadTools([headers, record("ST-1", "2026-01-01", "Item", 10)]);

  assert.deepEqual(Array.from(tools.monitorListSpreadsheets()), []);
  assert.throws(
    () => tools.monitorGetSheetScopes({spreadsheetId: "procurement-sheet-id"}),
    /otomatik içerik izleme etkin değil/,
  );
  assert.throws(
    () => tools.monitorSheetScope({
      spreadsheetId: "procurement-sheet-id",
      sheetId: "10",
    }),
    /otomatik içerik izleme etkin değil/,
  );
});

test("procurement analysis requires the exact source ID approval", () => {
  const tools = loadTools([headers]);

  assert.throws(
    () => tools.procurementGetLatest({spreadsheetId: "procurement-sheet-id"}),
    /tam ID allowlist onayında bulunmuyor/,
  );
});
