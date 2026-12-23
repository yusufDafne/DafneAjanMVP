const assert = require("node:assert/strict");
const test = require("node:test");
const {loadGasSources} = require("../helpers/load_gas_sources");

class FixedDate extends Date {
  constructor(...args) { args.length ? super(...args) : super("2026-12-21T09:00:00+03:00"); }
}
const day = (iso) => new FixedDate(Date.parse(`${iso}T00:00:00+03:00`));

function sheet(grid, gid = 7) {
  return {
    getLastRow: () => grid.length,
    getLastColumn: () => Math.max(...grid.map((r) => r.length)),
    getSheetId: () => gid,
    getName: () => "tab",
    getRange(row, column, rows, columns) {
      const cut = grid.slice(row - 1, row - 1 + rows).map((line) => {
        const padded = line.slice();
        while (padded.length < column - 1 + columns) padded.push("");
        return padded.slice(column - 1, column - 1 + columns);
      });
      return {getValues: () => cut};
    },
  };
}

function load(files) {
  const context = {
    SpreadsheetApp: {
      openById: (id) => {
        if (!files[id]) throw new Error("no access");
        return {getId: () => id, getSheetByName: (n) => files[id][n] || null, getSheets: () => []};
      },
    },
    Session: {getScriptTimeZone: () => "Europe/Istanbul"},
    Utilities: {formatDate: (date, zone) => new Intl.DateTimeFormat("sv-SE", {timeZone: zone}).format(date)},
    Date: FixedDate,
  };
  loadGasSources(context);
  return (name, params) => JSON.parse(JSON.stringify(context[name](params)));
}

const ONAY = sheet([
  ["Rapor başlığı"],
  [],
  ["#", "TALEP NO", "TARİH", "TALEP YERİ", "MALİYET", "SAHİBİ", "KONU", "", "AÇIKLAMA", "MİKTAR", "ONAY", "T.C."],
  ["", "T-1", day("2026-12-01"), "Depo", "M1", "Ali", "Çimento", "", "a", 5, false, "111"],
  ["", "T-2", day("2026-12-15"), "Depo", "M1", "Ayşe", "Demir", "", "b", 3, true, "222"],
  ["", "T-3", day("2026-12-20"), "Saha", "M2", "Ali", "Kum", "", "c", 2, "", "333"],
  ["", "T-4", day("2026-12-20"), "Saha", "M2", "Can", "Taş", "", "d", 1, "RED", "444"],
]);

const PROC = sheet([
  ["TALEP NO", "ENVANTER", "TALEP DURUMU", "TALEP MİKTARI", "TESLİM ALINAN MİKTAR", "FİRMA", "KOD"],
  ["P-1", "Çimento", "GELDİ", 10, 12, "Acme", "K1"],
  ["P-2", "Demir", "GELDİ", 5, 5, "Beta", "K2"],
  ["P-3", "Kum", "GELDİ", 8, 3, "Acme", "K9"],
  ["P-4", "Kum", "BEKLİYOR", 4, "", "Gamma", ""],
  ["P-5", "Demir", "GELDİ", 2, 2, "Beta", "K2"],
]);

const CASH = sheet([
  ["TARİH", "AÇIKLAMA", "FİRMA", "KOD", "PERSONEL"],
  [day("2026-12-02"), "x", "Acme", "K1", true],
  [day("2026-12-03"), "y", "Beta", "K2", false],
]);

const TRACK = sheet([
  ["ENVANTER ADI", "BOŞ", "ÇIKIŞ DEPOSU", "ÇIKIŞ MİKTARI", "", "", "GİRİŞ DEPO"],
  ["Çimento", "", "PROJE A", 20, "", "", "PROJE B"],
  ["Demir", "", "PROJE B", 1, "", "", "PROJE A"],
]);

const REGISTRY = sheet([
  ["projectName", "status", "satinalmaSSID", "kasaSSID", "Not"],
  ["PROJE A", "Aktif", "proc", "cash", "gizli not"],
  ["", "", "", "", ""],
]);

const FILES = {
  talep: {Onay_listesi: ONAY},
  proc: {Data_Proc: PROC},
  cash: {Data_cash: CASH},
  stock: {db_stock_track: TRACK},
  reg: {Projects: REGISTRY},
};
const run = load(FILES);
const approved = (...ids) => ({approvedSpreadsheetIds: ids});

test("header row is found by name and pending (false/blank, not ONAY/RED text) approvals are listed", () => {
  const result = run("sheetTableQuery", {
    spreadsheetId: "talep", ...approved("talep"), sheetName: "Onay_listesi",
    filters: [{column: "ONAY", op: "isFalse"}], select: ["TALEP NO", "SAHİBİ", "TARİH", "T.C."], includeLinks: true,
  });
  assert.equal(result.headerRow, 3);
  assert.equal(result.matchedRows, 2);
  assert.deepEqual(result.columns, ["TALEP NO", "SAHİBİ", "TARİH"]);
  assert.deepEqual(result.rows.map((r) => r.values), [["T-1", "Ali", "2026-12-01"], ["T-3", "Ali", "2026-12-20"]]);
  assert.match(result.rows[0].link, /\/d\/talep\/edit#gid=7&range=B4$/);
  assert.ok(!JSON.stringify(result).includes("111"));
});

test("column letters, period and grouping with aggregates", () => {
  const result = run("sheetTableQuery", {
    spreadsheetId: "talep", ...approved("talep"), sheetName: "Onay_listesi", headerRow: 3,
    dateColumn: "C", period: "range:2026-12-10..2026-12-31", groupBy: ["SAHİBİ"],
    aggregates: [{column: "J", fn: "sum"}],
  });
  assert.equal(result.matchedRows, 3);
  assert.deepEqual(result.groups.map((g) => [g.key[0], g.count, g["sum:J"]]), [["Ali", 1, 2], ["Ayşe", 1, 3], ["Can", 1, 1]]);
  assert.throws(() => run("sheetTableQuery", {
    spreadsheetId: "talep", ...approved("talep"), sheetName: "Onay_listesi", groupBy: ["T.C."],
  }), /Hassas/);
});

test("column-to-column comparison finds over and under deliveries", () => {
  const base = {
    spreadsheetId: "proc", ...approved("proc"), sheetName: "Data_Proc",
    select: ["TALEP NO"],
  };
  const geldi = [{column: "TALEP DURUMU", op: "eq", value: "geldi"}, {column: "TESLİM ALINAN MİKTAR", op: "notEmpty"}];
  const diff = run("sheetTableQuery", {...base, filters: [...geldi, {column: "TESLİM ALINAN MİKTAR", op: "neColumn", other: "TALEP MİKTARI"}]});
  assert.deepEqual(diff.rows.map((r) => r.values[0]), ["P-1", "P-3"]);
  const over = run("sheetTableQuery", {...base, filters: [...geldi, {column: "TESLİM ALINAN MİKTAR", op: "gtColumn", other: "TALEP MİKTARI"}]});
  assert.deepEqual(over.rows.map((r) => r.values[0]), ["P-1"]);
});

test("sinceRow returns only new rows and reports lastDataRow for the cursor", () => {
  const result = run("sheetTableQuery", {spreadsheetId: "cash", ...approved("cash"), sheetName: "Data_cash", sinceRow: 2});
  assert.equal(result.matchedRows, 1);
  assert.equal(result.lastDataRow, 3);
});

test("match lists purchase firm|code pairs missing from cash, distinct", () => {
  const result = run("sheetTableMatch", {
    ...approved("proc", "cash"),
    left: {spreadsheetId: "proc", sheetName: "Data_Proc", keyColumns: ["FİRMA", "KOD"], filters: [{column: "KOD", op: "notEmpty"}]},
    right: {spreadsheetId: "cash", sheetName: "Data_cash", keyColumns: ["FİRMA", "KOD"]},
  });
  assert.equal(result.count, 1);
  assert.deepEqual(result.items[0].key, ["Acme", "K9"]);
  assert.equal(result.items[0].row, 4);
  assert.match(result.items[0].link, /range=G4$/);
  assert.throws(() => run("sheetTableMatch", {
    ...approved("proc"),
    left: {spreadsheetId: "proc", sheetName: "Data_Proc", keyColumns: ["KOD"]},
    right: {spreadsheetId: "cash", sheetName: "Data_cash", keyColumns: ["KOD"]},
  }), /allowlist/);
});

test("balance nets purchases with depot movements and flags negatives", () => {
  const result = run("sheetTableBalance", {
    ...approved("proc", "stock"),
    sources: [
      {spreadsheetId: "proc", sheetName: "Data_Proc", keyColumn: "ENVANTER", qtyColumn: "TESLİM ALINAN MİKTAR",
        filters: [{column: "TALEP DURUMU", op: "eq", value: "GELDİ"}]},
      {spreadsheetId: "stock", sheetName: "db_stock_track", keyColumn: "ENVANTER ADI", qtyColumn: "ÇIKIŞ MİKTARI",
        signRules: [{column: "ÇIKIŞ DEPOSU", equals: "PROJE A", sign: -1}, {column: "GİRİŞ DEPO", equals: "PROJE A", sign: 1}]},
    ],
  });
  // Çimento 12 - 20 = -8; Demir 5 + 2 + 1 = 8; Kum 3
  assert.equal(result.keysEvaluated, 3);
  assert.deepEqual(result.items, [{key: "Çimento", net: -8, positive: 12, negative: -20}]);
});

test("registry read returns only name, status and SSID columns", () => {
  const result = run("projectsRegistryRead", {spreadsheetId: "reg", ...approved("reg")});
  assert.deepEqual(result.columns, ["projectName", "status", "satinalmaSSID", "kasaSSID"]);
  assert.deepEqual(result.projects, [{projectName: "PROJE A", status: "Aktif", satinalmaSSID: "proc", kasaSSID: "cash"}]);
});

test("describe flags sensitive columns, missing columns name what exists", () => {
  const result = run("sheetTableDescribe", {spreadsheetId: "talep", ...approved("talep"), sheetName: "Onay_listesi", expectColumns: ["TALEP NO"]});
  assert.equal(result.headerRow, 3);
  assert.deepEqual(result.columns.find((c) => c.name === "T.C."), {letter: "L", name: "T.C.", sensitive: true});
  assert.throws(() => run("sheetTableQuery", {
    spreadsheetId: "talep", ...approved("talep"), sheetName: "Onay_listesi", select: ["YOK"],
  }), /Sütun bulunamadı: YOK/);
});

test("date bounds compare only real dates: text like 'bekleniyor' is not a future date", () => {
  const INVOICE = sheet([
    ["TALEP NO", "FATURA TARİHİ"],
    ["F-1", day("2026-12-30")],
    ["F-2", day("2026-12-01")],
    ["F-3", "bekleniyor"],
    ["F-4", ""],
  ]);
  const call = load({S: {Data_Proc: INVOICE}});
  const out = call("sheetTableQuery", {
    spreadsheetId: "S", approvedSpreadsheetIds: ["S"], sheetName: "Data_Proc", headerRow: 1,
    filters: [{column: "FATURA TARİHİ", op: "gt", value: "2026-12-22"}], select: ["TALEP NO"],
  });
  assert.equal(out.matchedRows, 1);
  assert.deepEqual(out.rows.map((r) => r.values[0]), ["F-1"]);
});

test("IMPORTRANGE tabs report source id, range and filter wrapper, never formula text", () => {
  const ID = "1AbCdEfGhIjKlMnOpQrStUvWxYz0123456789";
  const tab = (grid, formulas) => ({
    ...sheet(grid),
    getRange(row, column, rows, columns) {
      if (typeof row === "string") return {getDisplayValue: () => ""};
      return {...sheet(grid).getRange(row, column, rows, columns), getFormulas: () => formulas.slice(0, rows)};
    },
  });
  const grid = [["TARİH", "FİRMA", "TUTAR"], [day("2026-12-18"), "Acme", 5]];
  const files = {
    copy: {
      filtered: tab(grid, [["=QUERY(IMPORTRANGE(sources!B2;\"financedata!A:Z\");\"select * where Col2='TAŞERON'\")", "", ""], ["", "", ""]]),
      plain: tab(grid, [["", "", ""], ["", `=IMPORTRANGE("${ID}","data!A2:C")`, ""]]),
      local: tab(grid, [["", "", ""], ["", "", ""]]),
    },
  };
  const context = {
    SpreadsheetApp: {
      openById: () => ({
        getSheetByName: (n) => files.copy[n] || null,
        getRange: (ref) => ({getDisplayValue: () => (ref === "sources!B2" ? `https://docs.google.com/spreadsheets/d/${ID}/edit` : "")}),
      }),
    },
    Session: {getScriptTimeZone: () => "Europe/Istanbul"},
    Utilities: {formatDate: (date, zone) => new Intl.DateTimeFormat("sv-SE", {timeZone: zone}).format(date)},
    Date: FixedDate,
  };
  loadGasSources(context);
  const describe = (sheetName) => JSON.parse(JSON.stringify(context.sheetTableDescribe({spreadsheetId: "copy", ...approved("copy"), sheetName})));

  const filtered = describe("filtered");
  assert.deepEqual(filtered.importedFrom, {cell: "A1", sourceId: ID, range: "financedata!A:Z", filtered: true, wrappers: ["QUERY"], scope: "whole_tab"});
  assert.equal(JSON.stringify(filtered).includes("TAŞERON"), false);
  assert.deepEqual(describe("plain").importedFrom, {cell: "B2", sourceId: ID, range: "data!A2:C", filtered: false, wrappers: [], scope: "partial"});
  assert.equal(describe("local").importedFrom, undefined);
});

test("tab resolver tolerates trailing spaces and case, but never guesses between two tabs", () => {
  const context = {};
  loadGasSources(context);
  const tab = (name) => ({getName: () => name});
  const tabs = [tab("29.08.2026 "), tab("Data_Cash"), tab("Kopya"), tab("KOPYA ")];
  const spreadsheet = {
    getSheetByName: (n) => tabs.find((t) => t.getName() === n) || null,
    getSheets: () => tabs,
  };
  const resolve = (n) => (context.sheetResolveTab_(spreadsheet, n) || {getName: () => null}).getName();

  assert.equal(resolve("29.08.2026"), "29.08.2026 ");
  assert.equal(resolve("data_cash"), "Data_Cash");
  assert.equal(resolve("Kopya"), "Kopya"); // tam ad önce
  assert.equal(resolve("kopya"), null); // iki aday: tahmin yok
  assert.equal(resolve("  "), null);
});

test("sort column need not be selected, and an unsorted truncated list says it is not the latest", () => {
  // 2026-12-23 canlı vaka: sort reddedilince model kesik listeden "en son" ödemeyi 2025 sandı.
  const base = {spreadsheetId: "talep", ...approved("talep"), sheetName: "Onay_listesi", select: ["TALEP NO"], limit: 2};
  const sorted = run("sheetTableQuery", {...base, sort: {by: "TARİH", dir: "desc"}});
  assert.deepEqual(sorted.rows.map((r) => r.values[0]), ["T-3", "T-4"]);
  assert.equal(sorted.hint, undefined);

  const unsorted = run("sheetTableQuery", base);
  assert.equal(unsorted.truncated, true);
  assert.match(unsorted.hint, /en son ya da en büyük değildir/);
});
