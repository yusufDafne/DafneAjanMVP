// Metadata-only request log for correlating Python operation_events with GAS.
// The log spreadsheet ID lives in the GAS_LOG_SPREADSHEET_ID script property.
var GAS_LOG_SHEET_NAME = 'GAS_Log';
var GAS_LOG_HEADERS = ['loggedAt', 'requestId', 'action', 'status', 'errorCode', 'durationMs'];
var GAS_LOG_MAX_ROWS = 5000;
var GAS_LOG_TRIM_ROWS = 1000;
var GAS_LOG_READ_MAX = 200;

function gasLogSheet_() {
  const id = PropertiesService.getScriptProperties().getProperty('GAS_LOG_SPREADSHEET_ID');
  if (!id) return null;
  const spreadsheet = SpreadsheetApp.openById(id);
  let sheet = spreadsheet.getSheetByName(GAS_LOG_SHEET_NAME);
  if (!sheet) {
    sheet = spreadsheet.insertSheet(GAS_LOG_SHEET_NAME);
    sheet.appendRow(GAS_LOG_HEADERS);
  }
  return sheet;
}

// Never throws: a logging failure must not fail the request.
function writeGasLog_(entry) {
  try {
    const sheet = gasLogSheet_();
    if (!sheet) return;
    sheet.appendRow([
      new Date().toISOString(),
      String(entry.requestId || ''),
      String(entry.action || ''),
      String(entry.status || ''),
      String(entry.errorCode || ''),
      Number(entry.durationMs) || 0
    ]);
    const lastRow = sheet.getLastRow();
    if (lastRow > GAS_LOG_MAX_ROWS) sheet.deleteRows(2, GAS_LOG_TRIM_ROWS);
  } catch (error) {
    console.error('gas log write failed: ' + (error && error.message));
  }
}

function readGasLogs(params) {
  const sheet = gasLogSheet_();
  if (!sheet) throw new Error('GAS log spreadsheet is not configured');
  const limit = Math.max(1, Math.min(Number(params.limit) || 50, GAS_LOG_READ_MAX));
  const since = params.since ? Date.parse(params.since) : null;
  if (params.since && isNaN(since)) throw new Error('since must be an ISO timestamp');
  const rowCount = sheet.getLastRow() - 1;
  if (rowCount < 1) return {entries: []};
  const rows = sheet.getRange(2, 1, rowCount, GAS_LOG_HEADERS.length).getValues();
  const entries = [];
  for (let index = rows.length - 1; index >= 0 && entries.length < limit; index--) {
    const row = rows[index];
    const entry = {
      loggedAt: String(row[0]), requestId: String(row[1]), action: String(row[2]),
      status: String(row[3]), errorCode: String(row[4]), durationMs: Number(row[5])
    };
    if (params.requestId && entry.requestId !== String(params.requestId)) continue;
    if (params.action && entry.action !== String(params.action)) continue;
    if (params.status && entry.status !== String(params.status)) continue;
    if (since !== null && Date.parse(entry.loggedAt) < since) continue;
    entries.push(entry);
  }
  return {entries: entries};
}
