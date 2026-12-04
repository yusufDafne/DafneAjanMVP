const assert = require("node:assert/strict");
const test = require("node:test");
const {loadGasSources} = require("../helpers/load_gas_sources");

function loadTools(grid) {
  const calls = [];
  const sheet = {
    getLastRow: () => grid.length,
    getLastColumn: () => Math.max(...grid.map((row) => row.length)),
    getRange(row, column, rows, columns) {
      calls.push([row, column, rows, columns]);
      const cut = grid.slice(row - 1, row - 1 + rows)
        .map((line) => line.slice(column - 1, column - 1 + columns));
      return {getValues: () => cut, getDisplayValues: () => cut.map((r) => r.map(String))};
    },
  };
  const writes = [];
  const context = {
    SpreadsheetApp: {openById: () => ({getSheetByName: (name) => (name === "Data" ? sheet : null)})},
    Session: {getScriptTimeZone: () => "UTC"},
    Utilities: {formatDate: (date) => date.toISOString().slice(0, 10)},
    Date, writes,
  };
  loadGasSources(context);
  const params = (extra) => ({
    spreadsheetId: "sheet-id", approvedSpreadsheetIds: ["sheet-id"], sheetName: "Data", ...extra,
  });
  return {context, calls, params};
}

const day = (n) => `0${n}.03.2026`;

function matrixGrid() {
  const header = ["Ad", "Birim", ...[1, 2, 3, 4, 5, 6, 7, 8].map(day)];
  // 3 personel; ilk 4 gün dolu (bir kodlu hücre), son 4 gün boş
  return [
    header,
    ["A", "X", 8, 8, "İ", 8, "", "", "", ""],
    ["B", "X", 8, "İ", "İ", 8, "", "", "", ""],
    ["C", "X", 8, 8, "İ", "", "", "", "", ""],
    ["", "", "", "", "", "", "", "", "", ""],
  ];
}

test("matrix summary finds the date series from headers and returns only aggregates", () => {
  const {context, params} = loadTools(matrixGrid());
  const result = context.sheetMatrixSummary(params({}));
  const output = JSON.stringify(result);

  assert.equal(result.layout.dateStartColumn, 3);
  assert.equal(result.layout.dateEndColumn, 10);
  assert.equal(result.layout.staticColumns, 2);
  assert.equal(result.layout.firstDate, "2026-03-01");
  assert.equal(result.employeeRows, 3);
  assert.equal(result.lastFilledDate, "2026-03-04");
  assert.equal(result.emptyDaysBeforeLastFilled, 0);
  assert.equal(result.recentDays.length, 4);
  assert.equal(result.recentDays[3].filled, 2);
  assert.equal(result.numbers.sum, 8 * 7);
  assert.deepEqual(JSON.parse(JSON.stringify(result.topCodes)), [{value: "İ", count: 4}]);
  assert.equal(result.monthly[0].activeDays, 4);
  assert.equal(output.includes('"A"'), false);  // personel adı sonuçta yok
});

test("matrix summary accepts an explicit start column and rejects headers without dates", () => {
  const {context, params} = loadTools(matrixGrid());
  assert.equal(context.sheetMatrixSummary(params({dateHeaderStartColumn: 3})).layout.dateStartColumn, 3);
  const flat = loadTools([["a", "b"], [1, 2]]);
  assert.throws(() => flat.context.sheetMatrixSummary(flat.params({})), /tarih sütunları/);
});

test("long table summary reports per-column stats, low-cardinality codes and monthly totals", () => {
  const rows = [["Tarih", "Durum", "Tutar", "Not"]];
  for (let i = 0; i < 6; i++) {
    rows.push([`1${i}.0${1 + (i % 2)}.2026`, i % 3 ? "Açık" : "Kapalı", 100, `n${i}`]);
  }
  const {context, params} = loadTools(rows);
  const result = context.sheetLongTableSummary(params({dateColumn: 1, valueColumn: 3}));
  const [date, status, amount, note] = result.columns;

  assert.equal(result.rowsScanned, 6);
  assert.deepEqual(JSON.parse(JSON.stringify(date.dates)), {min: "2026-01-10", max: "2026-02-15"});
  // az görülen kodlar (Kapalı: 2) döndürülmez
  assert.deepEqual(JSON.parse(JSON.stringify(status.topValues)), [{value: "Açık", count: 4}]);
  assert.deepEqual(JSON.parse(JSON.stringify(amount.numbers)), {sum: 600, min: 100, max: 100});
  assert.equal(note.topValues.length, 0);  // yüksek çeşitlilik / düşük tekrar: değer döndürülmez
  assert.deepEqual(JSON.parse(JSON.stringify(result.monthly.map((m) => [m.month, m.rows, m.valueSum]))),
    [["2026-01", 3, 300], ["2026-02", 3, 300]]);
});

test("analysis scripts reject invalid columns and enforce the cell cap before reading values", () => {
  const {context, params} = loadTools(matrixGrid());
  assert.throws(() => context.sheetLongTableSummary(params({dateColumn: 99})), /geçersiz/);

  const reads = [];
  const huge = {
    SpreadsheetApp: {openById: () => ({getSheetByName: () => ({
      getLastRow: () => 20000,
      getLastColumn: () => 100,
      getRange: (...args) => { reads.push(args); return {getValues: () => [], getDisplayValues: () => [[]]}; },
    })})},
    Session: {getScriptTimeZone: () => "UTC"},
    Utilities: {formatDate: () => "2026-01-01"},
    Date,
  };
  loadGasSources(huge);
  assert.throws(
    () => huge.sheetLongTableSummary({
      spreadsheetId: "s", approvedSpreadsheetIds: ["s"], sheetName: "Data",
    }),
    /hücre sınırını aşıyor/,
  );
  assert.equal(reads.length, 0);  // değer okunmadan reddedilir
});
