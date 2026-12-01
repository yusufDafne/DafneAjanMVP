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
    SpreadsheetApp: {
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
