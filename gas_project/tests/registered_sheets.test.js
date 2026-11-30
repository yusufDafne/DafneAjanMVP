const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

const sourcePath = path.join(__dirname, "..", "src", "core_tools.gs");
const source = fs.readFileSync(sourcePath, "utf8");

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
  const spreadsheet = {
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
      searchFiles() {
        return iterator([]);
      },
    },
  };
  vm.runInNewContext(source, context);
  return {context, opened};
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
    /izin verilen ana dizin tablolarından biri değil/,
  );
  assert.throws(
    () => context.sheetGetMetadata({
      spreadsheetId,
      approvedSpreadsheetIds: [spreadsheetId, "another-approved-id"],
    }),
    /izin verilen ana dizin tablolarından biri değil/,
  );
});
