// Kök 02: iki kayıtlı tablonun sütunları arasında değer örtüşmesi; hiçbir hücre değeri dönmez,
// yalnızca oranlar ve ayrık değer sayıları. Kök 03: sekme başına formül oranı (değer dönmez).
const OVERLAP_DEFAULT_ROWS = 3000;
const OVERLAP_MAX_ROWS = 20000;
const FORMULA_SAMPLE_ROWS = 300;
const FORMULA_MAX_TABS = 40;
const KEY_FOLD_MAP = {'İ': 'I', 'I': 'I', 'Ş': 'S', 'Ğ': 'G', 'Ü': 'U', 'Ö': 'O', 'Ç': 'C', 'Â': 'A', 'Î': 'I', 'Û': 'U'};

// Normalize: trim, Türkçe büyük harf ve katlama, boşluk sıkıştırma; tarih ISO gün.
function overlapNormalize_(value, timeZone) {
  const text = tableText_(value, timeZone);
  if (!text) return '';
  return text.toLocaleUpperCase('tr')
    .replace(/[İIŞĞÜÖÇÂÎÛ]/g, function(ch) { return KEY_FOLD_MAP[ch] || ch; })
    .replace(/\s+/g, ' ')
    .trim();
}

function overlapSide_(spec, approved) {
  if (!spec || typeof spec !== 'object' || !spec.column) throw new Error('left/right {spreadsheetId, sheetName, column} gerekli');
  const table = tableLoad_(tableOpenApproved_(spec.spreadsheetId, approved), spec, [spec.column]);
  const index = table.index[spec.column];
  if (tableIsSensitive_(table.headers[index])) throw new Error('Hassas sütun örtüşme ölçümüne girmez: ' + spec.column);
  const maxRows = Math.max(1, Math.min(Number(spec.lastRows || OVERLAP_DEFAULT_ROWS), OVERLAP_MAX_ROWS));
  const rows = table.rows.slice(-maxRows);
  const values = {};
  let filled = 0;
  rows.forEach(function(row) {
    const key = overlapNormalize_(row.v[index], table.timeZone);
    if (!key) return;
    filled++;
    values[key] = true;
  });
  return {values: values, distinct: Object.keys(values).length, filled: filled, sampledRows: rows.length};
}

function sheetTableKeyOverlap(params) {
  const left = overlapSide_(params.left, params.approvedSpreadsheetIds);
  const right = overlapSide_(params.right, params.approvedSpreadsheetIds);
  let common = 0;
  Object.keys(left.values).forEach(function(key) {
    if (Object.prototype.hasOwnProperty.call(right.values, key)) common++;
  });
  const ratio = function(part, whole) { return whole ? Math.round((part / whole) * 1000) / 1000 : 0; };
  return {
    distinctA: left.distinct,
    distinctB: right.distinct,
    common: common,
    overlapRatioA: ratio(common, left.distinct),
    overlapRatioB: ratio(common, right.distinct),
    filledA: left.filled,
    filledB: right.filled,
    sampledRowsA: left.sampledRows,
    sampledRowsB: right.sampledRows
  };
}

// Sekme türü girdisi: örneklenen bölgede dolu hücre ve formül sayısı. Değer ya da formül metni dönmez.
function sheetFormulaRatio(params) {
  const spreadsheet = tableOpenApproved_(params.spreadsheetId, params.approvedSpreadsheetIds);
  const wanted = Array.isArray(params.sheetNames) && params.sheetNames.length
    ? params.sheetNames.map(function(name) { return sheetResolveTab_(spreadsheet, name); }).filter(Boolean)
    : spreadsheet.getSheets();
  return wanted.slice(0, FORMULA_MAX_TABS).map(function(sheet) {
    const rows = sheet.getLastRow();
    const cols = sheet.getLastColumn();
    const item = {sheetName: String(sheet.getName()), sheetId: sheet.getSheetId(), rows: rows, cols: cols,
      nonEmpty: 0, formulas: 0, ratio: 0, sampledRows: 0};
    if (!rows || !cols) return item;
    const sampled = Math.min(rows, FORMULA_SAMPLE_ROWS);
    const range = sheet.getRange(Math.max(1, rows - sampled + 1), 1, sampled, cols);
    const values = range.getValues();
    const formulas = range.getFormulas();
    for (let r = 0; r < values.length; r++) {
      for (let c = 0; c < values[r].length; c++) {
        if (formulas[r][c]) item.formulas++;
        if (formulas[r][c] || (values[r][c] !== '' && values[r][c] !== null)) item.nonEmpty++;
      }
    }
    item.sampledRows = sampled;
    item.ratio = item.nonEmpty ? Math.round((item.formulas / item.nonEmpty) * 1000) / 1000 : 0;
    return item;
  });
}
