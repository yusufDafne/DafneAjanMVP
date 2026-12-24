const assert = require("node:assert/strict");
const test = require("node:test");
const {loadGasSources} = require("../helpers/load_gas_sources");

function sheet(grid, formulas = null, name = "tab") {
  return {
    getLastRow: () => grid.length,
    getLastColumn: () => Math.max(...grid.map((r) => r.length)),
    getSheetId: () => 3,
    getName: () => name,
    getRange(row, column, rows, columns) {
      const cut = (source) => source.slice(row - 1, row - 1 + rows).map((line) => {
        const padded = line.slice();
        while (padded.length < column - 1 + columns) padded.push("");
        return padded.slice(column - 1, column - 1 + columns);
      });
      return {getValues: () => cut(grid), getFormulas: () => cut(formulas || grid.map((r) => r.map(() => "")))};
    },
  };
}

function load(files) {
  const context = {
    SpreadsheetApp: {
      openById: (id) => ({
        getId: () => id,
        getSheetByName: (n) => (files[id] || {})[n] || null,
        getSheets: () => Object.values(files[id] || {}),
      }),
    },
    Session: {getScriptTimeZone: () => "Europe/Istanbul"},
    Utilities: {formatDate: (date, zone) => new Intl.DateTimeFormat("sv-SE", {timeZone: zone}).format(date)},
  };
  loadGasSources(context);
  return (name, params) => JSON.parse(JSON.stringify(context[name](params)));
}

const CASH = sheet([
  ["TARİH", "FİRMA", "TUTAR", "T.C."],
  ["2026-12-01", "Şahin İnşaat", -100, "111"],
  ["2026-12-02", " şahin inşaat ", -50, "222"],
  ["2026-12-02", "Acme", 30, "333"],
  ["2026-12-03", "", 10, ""],
]);
const PROC = sheet([
  ["TEDARİK EDİLEN FİRMA", "TUTAR"],
  ["SAHIN INSAAT", 150],
  ["Beta", 70],
]);
const run = load({cash: {Data_Cash: CASH}, proc: {Data_Proc: PROC}});
const approved = {approvedSpreadsheetIds: ["cash", "proc"]};

test("key overlap returns only ratios and counts, folds Turkish letters and skips blanks", () => {
  const result = run("sheetTableKeyOverlap", {
    ...approved,
    left: {spreadsheetId: "cash", sheetName: "Data_Cash", column: "FİRMA"},
    right: {spreadsheetId: "proc", sheetName: "Data_Proc", column: "TEDARİK EDİLEN FİRMA"},
  });
  assert.deepEqual(
    [result.distinctA, result.distinctB, result.common, result.overlapRatioA, result.overlapRatioB, result.filledA],
    [2, 2, 1, 0.5, 0.5, 3],
  );
  const text = JSON.stringify(result);
  assert.ok(!/ahin|Acme|Beta/i.test(text), "no cell value may leave GAS");
});

test("key overlap refuses sensitive columns and unregistered ids", () => {
  assert.throws(() => run("sheetTableKeyOverlap", {
    ...approved,
    left: {spreadsheetId: "cash", sheetName: "Data_Cash", column: "T.C."},
    right: {spreadsheetId: "proc", sheetName: "Data_Proc", column: "TEDARİK EDİLEN FİRMA"},
  }), /Hassas/);
  assert.throws(() => run("sheetTableKeyOverlap", {
    approvedSpreadsheetIds: ["cash"],
    left: {spreadsheetId: "cash", sheetName: "Data_Cash", column: "FİRMA"},
    right: {spreadsheetId: "proc", sheetName: "Data_Proc", column: "TEDARİK EDİLEN FİRMA"},
  }), /allowlist/);
});

test("sum_diff groups split rows by key and compares absolute totals", () => {
  const result = run("sheetTableMatch", {
    ...approved,
    mode: "sum_diff",
    left: {spreadsheetId: "cash", sheetName: "Data_Cash", keyColumns: ["FİRMA"], amountColumn: "TUTAR"},
    right: {spreadsheetId: "proc", sheetName: "Data_Proc", keyColumns: ["TEDARİK EDİLEN FİRMA"], amountColumn: "TUTAR"},
  });
  // " şahin inşaat " ile "Şahin İnşaat" ayrı anahtar kalır (match yalnızca küçük harf katlar); "SAHIN INSAAT" eşleşmez.
  assert.equal(result.mode, "sum_diff");
  assert.equal(result.count, 0);
  assert.throws(() => run("sheetTableMatch", {
    ...approved,
    mode: "sum_diff",
    left: {spreadsheetId: "cash", sheetName: "Data_Cash", keyColumns: ["FİRMA"]},
    right: {spreadsheetId: "proc", sheetName: "Data_Proc", keyColumns: ["TEDARİK EDİLEN FİRMA"]},
  }), /amountColumn/);
});

test("sum_diff flags a key whose totals differ beyond tolerance", () => {
  const left = sheet([["İŞLEM", "TUTAR"], ["A1", -60], ["A1", -40], ["B2", 10]]);
  const right = sheet([["İŞLEM", "TUTAR"], ["A1", 100], ["B2", 12.5]]);
  const local = load({l: {L: left}, r: {R: right}});
  const result = local("sheetTableMatch", {
    approvedSpreadsheetIds: ["l", "r"],
    mode: "sum_diff",
    sumTolerance: 1,
    left: {spreadsheetId: "l", sheetName: "L", keyColumns: ["İŞLEM"], amountColumn: "TUTAR"},
    right: {spreadsheetId: "r", sheetName: "R", keyColumns: ["İŞLEM"], amountColumn: "TUTAR"},
  });
  assert.equal(result.count, 1);
  assert.deepEqual([result.items[0].key, result.items[0].diff, result.items[0].leftRows], [["B2"], -2.5, 1]);
});

test("formula ratio counts formulas without returning values or formula text", () => {
  const report = sheet(
    [["Özet", "Toplam"], ["a", 5], ["b", 7]],
    [["", ""], ["", "=SUM(X:X)"], ["", "=SUM(Y:Y)"]],
    "RAPOR",
  );
  const local = load({s: {RAPOR: report, Data: CASH}});
  const result = local("sheetFormulaRatio", {spreadsheetId: "s", approvedSpreadsheetIds: ["s"], sheetNames: ["RAPOR"]});
  assert.equal(result.length, 1);
  assert.deepEqual([result[0].nonEmpty, result[0].formulas, result[0].ratio], [6, 2, 0.333]);
  assert.ok(!/SUM|Özet/.test(JSON.stringify(result)));
});
