const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

function loadFunctions(files, context) {
  for (const file of files) {
    const sourcePath = path.join(__dirname, "..", "..", "src", file);
    vm.runInNewContext(fs.readFileSync(sourcePath, "utf8"), context, {
      filename: sourcePath,
    });
  }
  return context;
}

test("Drive inventory returns bounded pages for user and Shared Drive scopes", () => {
  const calls = [];
  const context = loadFunctions(
    ["modules/drive/inventory.js"],
    {
      Drive: {
        Drives: {
          list(options) {
            calls.push(["drives", options]);
            return {drives: [{id: "drive-1", name: "Shared"}], nextPageToken: "next"};
          },
        },
        Files: {
          list(options) {
            calls.push(["files", options]);
            return {
              files: [{
                id: "file-1",
                name: "Puantaj",
                mimeType: "application/vnd.google-apps.spreadsheet",
                driveId: "drive-1",
                parents: ["folder-1"],
              }],
              incompleteSearch: false,
            };
          },
        },
      },
    },
  );

  const drives = context.driveListSharedDrives({pageSize: 10});
  const page = context.driveInventoryPage({
    scopeType: "shared_drive",
    driveId: "drive-1",
    pageSize: 10,
    pageToken: "continuation",
  });

  assert.deepEqual(JSON.parse(JSON.stringify(drives)), {
    drives: [{id: "drive-1", name: "Shared"}],
    nextPageToken: "next",
  });
  assert.equal(page.files[0].id, "file-1");
  assert.equal(page.files[0].name, "Puantaj");
  assert.equal(calls[1][1].corpora, "drive");
  assert.equal(calls[1][1].driveId, "drive-1");
  assert.equal(calls[1][1].supportsAllDrives, true);
  assert.equal(calls[1][1].pageToken, "continuation");
  assert.throws(
    () => context.driveInventoryPage({scopeType: "shared_drive", driveId: "drive-1", pageSize: 101}),
    /sayfa boyutu/,
  );
});

test("Sheet profile batch returns aggregate types and quality, never cell values", () => {
  const headers = ["Tarih", "Miktar", "Durum"];
  const values = [
    [new Date("2026-01-01T00:00:00Z"), 5, "Onaylı"],
    ["", "beş", "#N/A"],
    ["", "", ""],
  ];
  const sheet = {
    getLastRow: () => 4,
    getLastColumn: () => 3,
    getRange(row, column, rowCount, columnCount) {
      if (row === 1) {
        return {getDisplayValues: () => [headers.slice(0, columnCount)]};
      }
      return {
        getValues: () => values.slice(row - 2, row - 2 + rowCount)
          .map((item) => item.slice(0, columnCount)),
      };
    },
  };
  const context = loadFunctions(
    ["modules/sheets/sheet_tools.js"],
    {
      SpreadsheetApp: {
        openById: () => ({
          getSheetByName: (name) => name === "Data" ? sheet : null,
        }),
      },
      Date,
    },
  );

  const profile = context.sheetProfileBatch({
    spreadsheetId: "approved-sheet-id",
    approvedSpreadsheetIds: ["approved-sheet-id"],
    sheetName: "Data",
    startRow: 2,
    rowCount: 500,
  });
  const output = JSON.stringify(profile);

  assert.equal(profile.rowCount, 3);
  assert.equal(profile.blankRows, 1);
  assert.equal(profile.columns[0].typeCounts.date, 1);
  assert.equal(profile.columns[1].typeCounts.number, 1);
  assert.equal(profile.columns[1].typeCounts.text, 1);
  assert.equal(profile.columns[2].errorCount, 1);
  assert.equal(profile.columns[2].typeCounts.error, 1);
  assert.equal(output.includes("Onaylı"), false);
  assert.equal(output.includes("beş"), false);
  assert.throws(
    () => context.sheetProfileBatch({
      spreadsheetId: "approved-sheet-id",
      approvedSpreadsheetIds: ["approved-sheet-id"],
      sheetName: "Data",
      startRow: 1,
      rowCount: 500,
    }),
    /Profil aralığı/,
  );
});

test("Sheet profile batch still returns headers when there are no data rows", () => {
  const context = loadFunctions(
    ["modules/sheets/sheet_tools.js"],
    {
      SpreadsheetApp: {
        openById: () => ({
          getSheetByName: () => ({
            getLastRow: () => 1,
            getLastColumn: () => 2,
            getRange: () => ({
              getDisplayValues: () => [["Email", "Status"]],
            }),
          }),
        }),
      },
    },
  );
  const profile = context.sheetProfileBatch({
    spreadsheetId: "approved-sheet-id",
    approvedSpreadsheetIds: ["approved-sheet-id"],
    sheetName: "Data",
    startRow: 2,
    rowCount: 500,
  });

  assert.equal(profile.rowCount, 0);
  assert.deepEqual(
    JSON.parse(JSON.stringify(profile.columns.map((column) => column.header))),
    ["Email", "Status"],
  );
});
