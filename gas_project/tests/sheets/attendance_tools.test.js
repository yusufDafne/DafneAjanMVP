const assert = require("node:assert/strict");
const test = require("node:test");
const {loadGasSources} = require("../helpers/load_gas_sources");

const STATIC = ["AKTİF", "DFN", "İSİM SOYİSİM", "FİRMA", "GÖREV", "UYRUK", "SİGORTA BAŞ.", "SİGORTA BİTİŞ.", "PROJE", "KADRO", "POZİSYON", "T.C."];
// Tarih başlıkları Sheets'ten İstanbul gece yarısı = önceki günün 21:00Z olarak gelir.
class FixedDate extends Date {
  constructor(...args) { args.length ? super(...args) : super("2026-12-07T09:00:00+03:00"); }
}
const istanbulMidnight = (iso) => new FixedDate(Date.parse(`${iso}T00:00:00+03:00`));
const DAYS = ["2026-11-28", "2026-11-29", "2026-11-30", "2026-12-01", "2026-12-02", "2026-12-03", "2026-12-04", "2026-12-05"];

function person(active, dfn, name, project, values) {
  return [active, dfn, name, "DAFNE", "İNŞAAT", "TR", "", "", project, "Mavi", "Usta", "11111111111", ...values];
}

function load() {
  const grid = [
    [...STATIC, ...DAYS.map(istanbulMidnight), istanbulMidnight("2026-12-31")],
    person("AKTİF", "DFN-1", "Ali Veli", "X", [2, 3, 4, 1, "", "", "", "", ""]),
    person("AKTİF", "DFN-2", "Ayşe Kaya", "Y", [1, 1, 5, 5, 2, "", "", "", ""]),
    person("PASİF", "DFN-3", "Ali Yıldız", "X", [9, "", "", "", "", "", "", "", ""]),
    person("AKTİF", "DFN-4", "Can Kodlu", "X", ["R.T.", "R.T.", "Ü.İ.", "", "", "", "", "", ""]),
    person("", "", "", "", ["", "", "", "", "", "", "", "", ""]),
  ];
  const sheet = {
    getLastRow: () => grid.length,
    getLastColumn: () => grid[0].length,
    getRange(row, column, rows, columns) {
      const cut = grid.slice(row - 1, row - 1 + rows).map((line) => line.slice(column - 1, column - 1 + columns));
      return {getValues: () => cut, getDisplayValues: () => cut.map((r) => r.map(String))};
    },
  };
  const context = {
    SpreadsheetApp: {openById: () => ({getSheetByName: (name) => (name === "Mesai_Puantaj" ? sheet : null)})},
    Session: {getScriptTimeZone: () => "Europe/Istanbul"},
    Utilities: {formatDate: (date, zone) => new Intl.DateTimeFormat("sv-SE", {timeZone: zone}).format(date)},
    Date: FixedDate,
  };
  loadGasSources(context);
  const params = (extra) => ({
    spreadsheetId: "id", approvedSpreadsheetIds: ["id"], measure: "overtime_hours", ...extra,
  });
  const run = (name, extra) => JSON.parse(JSON.stringify(context[name](params(extra))));
  return {run};
}

test("monthly top person uses Istanbul dates, not UTC header instants", () => {
  const {run} = load();
  const result = run("sheetAttendanceAggregate", {period: "month:2026-11", groupBy: "person", limit: 2});
  // 28-30 Kasım: Ali 2+3+4=9, Ayşe 1+1+5=7, Ali Yıldız 9
  assert.deepEqual(result.periodResolved, {from: "2026-11-01", to: "2026-11-30", dataThroughDate: "2026-12-02", asOfDate: "2026-12-07"});
  assert.equal(result.totals.sum, 9 + 7 + 9);
  assert.equal(result.rows[0].sum, 9);
  assert.equal(result.topTieCount, 2);
  assert.deepEqual(result.rows.map((r) => r.key), ["Ali Veli", "Ali Yıldız"]);
  assert.equal(result.rows[0].dfn, "DFN-1");
  assert.ok(!JSON.stringify(result).includes("11111111111"));
});

test("today after the last filled day warns and counts nothing", () => {
  const {run} = load();
  const result = run("sheetAttendanceAggregate", {period: "today", groupBy: "person"});
  assert.equal(result.totals.sum, 0);
  assert.equal(result.rows.length, 0);
  assert.equal(result.periodResolved.dataThroughDate, "2026-12-02");
  assert.equal(result.warnings.length, 2);
});

test("filters group by static column and day", () => {
  const {run} = load();
  const active = run("sheetAttendanceAggregate", {period: "range:2026-11-28..2026-12-02", filters: {AKTİF: ["aktif"]}, groupBy: "PROJE"});
  // AKTİF, 28 Kas-2 Ara: X = Ali 10 (Can kodlu metin sayılmaz), Y = Ayşe 14
  assert.deepEqual(active.rows.map((r) => [r.key, r.sum]), [["Y", 14], ["X", 10]]);
  const days = run("sheetAttendanceAggregate", {period: "range:2026-11-30..2026-12-01", groupBy: "day"});
  assert.deepEqual(days.rows.map((r) => [r.key, r.sum]), [["2026-11-30", 9], ["2026-12-01", 6]]);
  assert.throws(() => run("sheetAttendanceAggregate", {period: "today", filters: {"T.C.": ["1"]}}), /Filtre başlığı/);
});

test("codes count matching text cells as days", () => {
  const {run} = load();
  const result = run("sheetAttendanceAggregate", {period: "month:2026-11", codes: ["R.T."], groupBy: "person"});
  assert.equal(result.totals.sum, 2);
  assert.equal(result.rows[0].key, "Can Kodlu");
});

test("person lookup is exact, reports ambiguity and never guesses", () => {
  const {run} = load();
  const one = run("sheetAttendancePerson", {person: "dfn-2", period: "range:2026-11-28..2026-12-02"});
  assert.equal(one.status, "ok");
  assert.equal(one.totals.sum, 14);
  assert.equal(one.days.length, 5);
  const many = run("sheetAttendancePerson", {person: "Ali", period: "this_month"});
  assert.equal(many.status, "ambiguous");
  assert.deepEqual(many.candidates.map((c) => c.dfn), ["DFN-1", "DFN-3"]);
  assert.equal(run("sheetAttendancePerson", {person: "Yok Kişi", period: "this_month"}).status, "not_found");
});

test("describe lists filters and codes without person rows", () => {
  const {run} = load();
  const result = run("sheetAttendanceDescribe", {measure: "overtime_hours"});
  const info = result.measures[0];
  assert.equal(info.people, 4);
  assert.equal(info.dataThroughDate, "2026-12-02");
  assert.equal(info.firstDate, "2026-11-28");
  assert.deepEqual(info.filters["AKTİF"], [{value: "AKTİF", count: 3}, {value: "PASİF", count: 1}]);
  assert.ok(!JSON.stringify(result).includes("Ali Veli"));
});

test("invalid period and measure fail clearly", () => {
  const {run} = load();
  assert.throws(() => run("sheetAttendanceAggregate", {period: "geçen yıl"}), /Dönem geçersiz/);
  assert.throws(() => run("sheetAttendanceAggregate", {measure: "x", period: "today"}), /measure geçersiz/);
});
