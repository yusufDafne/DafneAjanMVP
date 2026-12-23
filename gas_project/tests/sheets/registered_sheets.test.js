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

function createHarness() {
  const opened = [];
  const searchQueries = [];
  const spreadsheet = {
    getId() {
      return "shared-sheet-id";
    },
    getName() {
      return "Shared Operations Data";
    },
    getSheets() {
      return [{
        getName: () => "Data",
        getSheetId: () => 42,
        isSheetHidden: () => true,
        getProtections: () => {
          throw new Error("Metadata must not enumerate protected ranges");
        },
        getMaxRows: () => 20,
        getMaxColumns: () => 4,
        getLastRow: () => 12,
        getLastColumn: () => 3,
        getRange: (row, column, rowCount, columnCount) => ({
          getDisplayValues: () => [
            ["Name", "Value", "Date"].slice(0, columnCount),
          ],
        }),
      }];
    },
    getSheetByName(name) {
      if (name !== "Data") return null;
      return {
        getLastRow() {
          return 12;
        },
        getLastColumn() {
          return 3;
        },
        getDataRange() {
          return {
            getValues() {
              return [["Name", "Value", "Date"]];
            },
          };
        },
        getRange(range) {
          return {
            getValues() {
              return [[range]];
            },
          };
        },
      };
    },
  };
  const context = {
    Date,
    SpreadsheetApp: {
      ProtectionType: {
        SHEET: "SHEET",
        RANGE: "RANGE",
      },
      openById(id) {
        opened.push(id);
        return spreadsheet;
      },
    },
    DriveApp: {
      getFileById() {
        return {
          getLastUpdated: () => new Date("2026-11-30T00:00:00.000Z"),
        };
      },
      getRootFolder() {
        return {getId: () => "root"};
      },
      searchFiles(query) {
        searchQueries.push(query);
        return iterator([]);
      },
    },
  };
  loadGasSources(context);
  return {context, opened, searchQueries};
}

function createDateSummaryHarness(rows) {
  const requestedRanges = [];
  const sheet = {
    getLastRow: () => rows.length,
    getLastColumn: () => Math.max(...rows.map(row => row.length)),
    getRange(row, column, rowCount, columnCount) {
      requestedRanges.push([row, column, rowCount, columnCount]);
      return {
        getValues() {
          return rows
            .slice(row - 1, row - 1 + rowCount)
            .map(values => values.slice(column - 1, column - 1 + columnCount));
        },
      };
    },
  };
  const spreadsheet = {
    getSheetByName: name => name === "Data" ? sheet : null,
  };
  const context = {
    Date,
    SpreadsheetApp: {
      openById: () => spreadsheet,
    },
    Session: {
      getScriptTimeZone: () => "UTC",
    },
    Utilities: {
      formatDate: date => date.toISOString().slice(0, 10),
    },
  };
  loadGasSources(context);
  context.requestedRanges = requestedRanges;
  return context;
}

function createAttendanceMatrixMetadataHarness() {
  const requestedRanges = [];
  const sheets = ["IdariKadro", "Mesai_Puantaj"].map(name => {
    const headers = Array.from({length: 400}, (_, index) =>
      index < 12 ? `Static ${index + 1}` : `2026-01-${String(index - 11).padStart(2, "0")}`);
    return {
      getName: () => name,
      getSheetId: () => name === "IdariKadro" ? 11 : 12,
      isSheetHidden: () => false,
      getMaxRows: () => 1000,
      getMaxColumns: () => 500,
      getLastRow: () => 23,
      getLastColumn: () => 400,
      getRange(row, column, rowCount, columnCount) {
        requestedRanges.push([name, row, column, rowCount, columnCount]);
        return {
          getDisplayValues: () => [
            headers.slice(column - 1, column - 1 + columnCount),
          ],
        };
      },
    };
  });
  const context = {
    Date,
    SpreadsheetApp: {
      openById: () => ({
        getId: () => "shared-sheet-id",
        getSheets: () => sheets,
      }),
    },
    DriveApp: {
      getFileById: () => ({
        getLastUpdated: () => new Date("2026-11-30T00:00:00.000Z"),
      }),
    },
  };
  loadGasSources(context);
  return {context, requestedRanges};
}

test("registered Sheet access requires an exact single-ID approval from the local service", () => {
  const {context, opened} = createHarness();
  const spreadsheetId = "abcdefghijklmnopqrstuvwx1234567890";

  assert.deepEqual(
    JSON.parse(JSON.stringify(context.sheetGetMetadata({
      spreadsheetId,
      approvedSpreadsheetIds: [spreadsheetId],
    }))),
    [{
      name: "Data",
      sheetId: "42",
      isHidden: true,
      rows: 20,
      columns: 4,
      dataRows: 12,
      dataColumns: 3,
      headers: ["Name", "Value", "Date"],
      headersTruncated: false,
      modifiedAt: "2026-11-30T00:00:00.000Z",
    }],
  );
  assert.deepEqual(
    JSON.parse(JSON.stringify(context.sheetReadRange({
      spreadsheetId,
      sheetName: "Data",
      rangeA1: "A1",
      approvedSpreadsheetIds: [spreadsheetId],
    }))),
    [["A1"]],
  );
  assert.equal(opened.length, 2);
  assert.throws(
    () => context.sheetGetMetadata({spreadsheetId}),
    /tam ID allowlist onayında bulunmuyor/,
  );
  assert.throws(
    () => context.sheetGetMetadata({
      spreadsheetId,
      approvedSpreadsheetIds: [spreadsheetId, "another-approved-id"],
    }),
    /tam ID allowlist onayında bulunmuyor/,
  );
});

test("attendance matrix metadata describes both wide tabs without enumerating date headers", () => {
  const {context, requestedRanges} = createAttendanceMatrixMetadataHarness();
  const tabs = JSON.parse(JSON.stringify(context.sheetGetMetadata({
    spreadsheetId: "shared-sheet-id",
    approvedSpreadsheetIds: ["shared-sheet-id"],
  })));

  assert.deepEqual(tabs.map(tab => ({
    name: tab.name,
    headers: tab.headers,
    headersTruncated: tab.headersTruncated,
    matrixLayout: tab.matrixLayout,
  })), [
    {
      name: "IdariKadro",
      headers: Array.from({length: 12}, (_, index) => `Static ${index + 1}`),
      headersTruncated: true,
      matrixLayout: {
        kind: "attendance_matrix",
        headerRow: 1,
        dataStartRow: 2,
        dateHeaderStartColumn: 13,
        dateHeaderStartColumnLetter: "M",
        employeeDataRows: 22,
        headersContainOnlyStaticColumns: true,
      },
    },
    {
      name: "Mesai_Puantaj",
      headers: Array.from({length: 12}, (_, index) => `Static ${index + 1}`),
      headersTruncated: true,
      matrixLayout: {
        kind: "attendance_matrix",
        headerRow: 1,
        dataStartRow: 2,
        dateHeaderStartColumn: 13,
        dateHeaderStartColumnLetter: "M",
        employeeDataRows: 22,
        headersContainOnlyStaticColumns: true,
      },
    },
  ]);
  assert.deepEqual(requestedRanges, [
    ["IdariKadro", 1, 1, 1, 12],
    ["IdariKadro", 1, 1, 10, 26],
    ["Mesai_Puantaj", 1, 1, 1, 12],
    ["Mesai_Puantaj", 1, 1, 10, 26],
  ]);
});

test("date summary scans every date value and returns only aggregate results", () => {
  const {sheetGetDateSummary} = createDateSummaryHarness([
    ["Date", "Name"],
    ["2026-11-24", "PRIVATE EMPLOYEE"],
    ["2025-08-28", "PRIVATE EMPLOYEE"],
    ["2026-01-03", "PRIVATE EMPLOYEE"],
  ]);

  assert.deepEqual(
    JSON.parse(JSON.stringify(sheetGetDateSummary({
      spreadsheetId: "shared-sheet-id",
      approvedSpreadsheetIds: ["shared-sheet-id"],
      sheetName: "Data",
      mode: "column_values",
      columnIndex: 1,
      headerRow: 1,
      dataStartRow: 2,
    }))),
    {
      sheetName: "Data",
      mode: "column_values",
      asOfDate: new Date().toISOString().slice(0, 10),
      dataStartRow: 2,
      rowsScanned: 3,
      columnIndex: 1,
      validDateCount: 3,
      invalidDateCount: 0,
      latestDate: "2026-11-24",
      latestDateRowCount: 1,
    },
  );
});

test("date-header summary distinguishes a blank future header from latest populated date", () => {
  const dateHarness = createDateSummaryHarness([
    [
      "Employee",
      "Department",
      new Date("2026-11-19T00:00:00.000Z"),
      new Date("2026-11-20T00:00:00.000Z"),
      new Date("2099-12-05T00:00:00.000Z"),
      "Notes",
    ],
    ["PRIVATE EMPLOYEE", "Field", "X", "X", "", "Updated"],
    ["PRIVATE EMPLOYEE", "Office", "", "", "", ""],
  ]);
  const {sheetGetDateSummary} = dateHarness;

  const result = JSON.parse(JSON.stringify(sheetGetDateSummary({
    spreadsheetId: "shared-sheet-id",
    approvedSpreadsheetIds: ["shared-sheet-id"],
    sheetName: "Data",
    mode: "date_headers",
    headerRow: 1,
    dataStartRow: 2,
    dateHeaderStartColumn: 3,
  })));

  assert.equal(result.dateColumnCount, 3);
  assert.equal(result.latestDateHeader, "2099-12-05");
  assert.equal(result.futureDateHeaderCount, 1);
  assert.equal(result.latestPopulatedDate, "2026-11-20");
  assert.equal(result.latestPopulatedColumnIndex, 4);
  assert.equal(result.nonEmptyCellsOnLatestPopulatedDate, 1);
  assert.equal(JSON.stringify(result).includes("PRIVATE EMPLOYEE"), false);
  assert.deepEqual(dateHarness.requestedRanges, [
    [1, 3, 1, 4],
    [2, 3, 2, 3],
  ]);
});

test("date summary validates mode, bounds, and exact allowlist approval", () => {
  const {sheetGetDateSummary} = createDateSummaryHarness([
    ["Date"],
    ["2026-11-24"],
  ]);

  assert.throws(
    () => sheetGetDateSummary({
      spreadsheetId: "shared-sheet-id",
      approvedSpreadsheetIds: ["shared-sheet-id"],
      sheetName: "Data",
      mode: "guess",
      columnIndex: 1,
    }),
    /Tarih özeti modu/,
  );
  assert.throws(
    () => sheetGetDateSummary({
      spreadsheetId: "shared-sheet-id",
      approvedSpreadsheetIds: ["shared-sheet-id"],
      sheetName: "Data",
      mode: "column_values",
      columnIndex: 2,
    }),
    /Tarih kolonu geçersiz/,
  );
  assert.throws(
    () => sheetGetDateSummary({
      spreadsheetId: "shared-sheet-id",
      sheetName: "Data",
      mode: "column_values",
      columnIndex: 1,
    }),
    /tam ID allowlist onayında bulunmuyor/,
  );
});

test("a root-named Sheet is not readable without the exact approved ID", () => {
  const {context, opened, searchQueries} = createHarness();

  assert.throws(
    () => context.sheetReadRange({
      spreadsheetId: "root-sheet-id",
      sheetName: "Data",
      rangeA1: "A1",
    }),
    /tam ID allowlist onayında bulunmuyor/,
  );
  assert.throws(
    () => context.sheetExportCsv({spreadsheetId: "root-sheet-id"}),
    /tam ID allowlist onayında bulunmuyor/,
  );
  assert.deepEqual(opened, []);
  assert.deepEqual(searchQueries, []);
});

test("generic CSV export enforces the requested cell limit before reading values", () => {
  const {context} = createHarness();

  assert.throws(
    () => context.sheetExportCsv({
      spreadsheetId: "shared-sheet-id",
      sheetName: "Data",
      approvedSpreadsheetIds: ["shared-sheet-id"],
      maxCells: 1,
      maxCharacters: 100,
    }),
    /hücre sınırını aşıyor/,
  );
});

test("admin can inspect one approved shared Sheet ID and GAS detects its name without Drive search", () => {
  const {context, opened, searchQueries} = createHarness();
  const spreadsheetId = "shared-sheet-id";

  assert.deepEqual(
    JSON.parse(JSON.stringify(context.sheetInspectById({
      spreadsheetId,
      approvedSpreadsheetIds: [spreadsheetId],
    }))),
    {
      spreadsheetId,
      spreadsheetName: "Shared Operations Data",
      tabs: [{
        name: "Data",
        sheetId: "42",
        isHidden: true,
        rows: 20,
        columns: 4,
        dataRows: 12,
        dataColumns: 3,
        headers: ["Name", "Value", "Date"],
        headersTruncated: false,
        modifiedAt: "2026-11-30T00:00:00.000Z",
      }],
    },
  );
  assert.deepEqual(opened, [spreadsheetId]);
  assert.deepEqual(searchQueries, []);
});
