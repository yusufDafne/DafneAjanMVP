const assert = require("node:assert/strict");
const test = require("node:test");
const {loadGasSources} = require("./helpers/load_gas_sources");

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
      return [{getName: () => "Data", getMaxRows: () => 20, getMaxColumns: () => 4}];
    },
    getSheetByName(name) {
      if (name !== "Data") return null;
      return {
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
    [{name: "Data", rows: 20, columns: 4}],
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
      tabs: [{name: "Data", rows: 20, columns: 4}],
    },
  );
  assert.deepEqual(opened, [spreadsheetId]);
  assert.deepEqual(searchQueries, []);
});
