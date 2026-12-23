var NORA_OUTPUTS_FOLDER_NAME = 'Nora - Kullanıcı Çıktıları';
var NORA_OUTPUTS_FOLDER_ID_PROPERTY = 'NORA_OUTPUTS_FOLDER_ID';
var MAX_OUTPUT_SHEETS = 5;
var MAX_OUTPUT_COLUMNS = 50;
var MAX_OUTPUT_ROWS = 1000;
var MAX_OUTPUT_CELLS = 50000;
var MAX_OUTPUT_CELL_LENGTH = 5000;
var MAX_OUTPUT_DOCUMENT_LENGTH = 50000;
var SAFE_OUTPUT_FORMULA_FUNCTIONS = [
  'ABS', 'AND', 'AVERAGE', 'AVERAGEIF', 'AVERAGEIFS', 'CEILING', 'CHOOSE',
  'COUNT', 'COUNTA', 'COUNTIF', 'COUNTIFS', 'COUNTUNIQUE', 'DATE', 'DATEDIF',
  'DAY', 'FILTER', 'FLOOR', 'IF', 'IFERROR', 'IFNA', 'IFS', 'INDEX', 'ISBLANK',
  'ISERROR', 'ISEVEN', 'ISNUMBER', 'ISODD', 'ISTEXT', 'LEFT', 'LEN', 'LOWER',
  'MATCH', 'MAX', 'MAXIFS', 'MEDIAN', 'MID', 'MIN', 'MINIFS', 'MOD', 'MONTH',
  'NOT', 'OR', 'POWER', 'PRODUCT', 'QUERY', 'ROUND', 'ROUNDDOWN', 'ROUNDUP',
  'SORT', 'SQRT', 'STDEV', 'SUBTOTAL', 'SUM', 'SUMIF', 'SUMIFS', 'SUMPRODUCT',
  'TEXT', 'TRIM', 'UNIQUE', 'UPPER', 'VALUE', 'VAR', 'VLOOKUP', 'XLOOKUP',
  'YEAR'
];

function createAnalysisSpreadsheet(params) {
  const title = validateOutputTitle_(params.title);
  const mode = validateSpreadsheetMode_(params.mode);
  const shareWith = validateOutputShareTarget_(params.shareWith);
  const tabs = normalizeOutputTabs_(params.sheets, mode);
  const formulaCount = tabs.reduce(function(total, tab) {
    return total + tab.formulaCount;
  }, 0);
  if (mode === 'formula' && formulaCount === 0) {
    throw new Error('Formula mode requires at least one validated formula cell');
  }
  const spreadsheet = SpreadsheetApp.create(title);
  const fileId = spreadsheet.getId();

  try {
    DriveApp.getFileById(fileId).moveTo(getNoraOutputsFolder_());
    const sheets = spreadsheet.getSheets();
    tabs.forEach(function(tab, index) {
      const sheet = index === 0
        ? sheets[0].setName(tab.name)
        : spreadsheet.insertSheet(tab.name);
      const values = [tab.headers].concat(tab.rows);
      sheet.getRange(1, 1, values.length, tab.headers.length)
        .setValues(values);
      sheet.setFrozenRows(1);
      sheet.getRange(1, 1, 1, tab.headers.length).setFontWeight('bold');
    });

    if (shareWith) {
      DriveApp.getFileById(fileId).addEditor(shareWith);
    }

    return {
      type: 'spreadsheet',
      title: title,
      url: spreadsheet.getUrl(),
      mode: mode,
      formulaCount: formulaCount,
      sheetCount: tabs.length,
      rowCount: tabs.reduce(function(total, tab) {
        return total + tab.rows.length;
      }, 0),
      access: shareWith ? 'editor_access_granted' : 'owner_only'
    };
  } catch (error) {
    trashNoraOutputFile_(fileId);
    throw error;
  }
}

function createAnalysisDocument(params) {
  const title = validateOutputTitle_(params.title);
  const shareWith = validateOutputShareTarget_(params.shareWith);
  if (typeof params.content !== 'string' || !params.content.trim()) {
    throw new Error('Document content must be non-empty text');
  }
  if (params.content.length > MAX_OUTPUT_DOCUMENT_LENGTH) {
    throw new Error('Document content exceeds the 50000 character limit');
  }

  const document = DocumentApp.create(title);
  const fileId = document.getId();
  try {
    DriveApp.getFileById(fileId).moveTo(getNoraOutputsFolder_());
    document.getBody().setText(params.content);
    if (shareWith) {
      DriveApp.getFileById(fileId).addViewer(shareWith);
    }
    return {
      type: 'document',
      title: title,
      url: document.getUrl(),
      characterCount: params.content.length,
      access: shareWith ? 'shared_with_requested_contact' : 'owner_only'
    };
  } catch (error) {
    trashNoraOutputFile_(fileId);
    throw error;
  }
}

function authorizeNoraCapabilities() {
  ScriptApp.requireAllScopes(ScriptApp.AuthMode.FULL);
  const driveFilesProbe = Drive.Files.list({
    corpora: 'user',
    pageSize: 1,
    q: 'trashed = false',
    fields: 'files(id)'
  });
  const sharedDrivesProbe = Drive.Drives.list({
    pageSize: 1,
    fields: 'drives(id)'
  });
  const gmailReadProbe = GmailApp.search('in:trash', 0, 1);
  const triggersProbe = ScriptApp.getProjectTriggers();
  // system.health sondaları (2026-12-23): hesap alanı userinfo.email, kota script.send_mail ister.
  const accountEmailProbe = String(Session.getEffectiveUser().getEmail() || '');
  const mailQuotaProbe = MailApp.getRemainingDailyQuota();
  if (
    !driveFilesProbe ||
    !Array.isArray(driveFilesProbe.files) ||
    !sharedDrivesProbe ||
    !Array.isArray(sharedDrivesProbe.drives) ||
    !Array.isArray(gmailReadProbe) ||
    !Array.isArray(triggersProbe) ||
    accountEmailProbe.indexOf('@') === -1 ||
    typeof mailQuotaProbe !== 'number'
  ) {
    throw new Error('A Nora authorization capability probe returned invalid data');
  }

  const folder = getNoraOutputsFolder_();
  const temporaryFileIds = [];
  try {
    const spreadsheet = SpreadsheetApp.create('Nora authorization check');
    temporaryFileIds.push(spreadsheet.getId());
    spreadsheet.getSheets()[0].getRange(1, 1).setValue('temporary');
    DriveApp.getFileById(spreadsheet.getId()).moveTo(folder);

    const document = DocumentApp.create('Nora authorization check');
    temporaryFileIds.push(document.getId());
    document.getBody().setText('temporary');
    DriveApp.getFileById(document.getId()).moveTo(folder);

    return {
      authorized: true,
      outputFolderUrl: folder.getUrl(),
      temporaryFilesTrashed: true,
      checkedCapabilities: {
        projectOAuthScopes: true,
        driveFilesApi: true,
        sharedDrivesApi: true,
        gmailRead: true,
        triggerAccess: true,
        accountEmail: true,
        mailQuota: true,
        spreadsheets: true,
        documents: true
      }
    };
  } finally {
    temporaryFileIds.forEach(trashNoraOutputFile_);
  }
}

function getNoraOutputsFolder_() {
  const properties = PropertiesService.getScriptProperties();
  const storedId = properties.getProperty(NORA_OUTPUTS_FOLDER_ID_PROPERTY);
  if (storedId) {
    const storedFolder = DriveApp.getFolderById(storedId);
    const parents = storedFolder.getParents();
    if (
      storedFolder.isTrashed() ||
      storedFolder.getName() !== NORA_OUTPUTS_FOLDER_NAME ||
      !parents.hasNext() ||
      parents.next().getId() !== DriveApp.getRootFolder().getId() ||
      parents.hasNext()
    ) {
      throw new Error('The configured Nora output folder is unavailable');
    }
    return storedFolder;
  }

  const root = DriveApp.getRootFolder();
  const folders = root.getFoldersByName(NORA_OUTPUTS_FOLDER_NAME);
  if (folders.hasNext()) {
    const folder = folders.next();
    if (folders.hasNext()) {
      throw new Error('Multiple Nora output folders exist in Drive root');
    }
    properties.setProperty(NORA_OUTPUTS_FOLDER_ID_PROPERTY, folder.getId());
    return folder;
  }

  const folder = root.createFolder(NORA_OUTPUTS_FOLDER_NAME);
  properties.setProperty(NORA_OUTPUTS_FOLDER_ID_PROPERTY, folder.getId());
  return folder;
}

function normalizeOutputTabs_(tabs, mode) {
  if (!Array.isArray(tabs) || tabs.length < 1 || tabs.length > MAX_OUTPUT_SHEETS) {
    throw new Error('Provide between 1 and 5 spreadsheet tabs');
  }

  let totalCells = 0;
  const names = new Set();
  return tabs.map(function(tab) {
    if (!tab || typeof tab !== 'object') {
      throw new Error('Spreadsheet tab must be an object');
    }
    const name = String(tab.name || '').trim();
    if (
      !name ||
      name.length > 80 ||
      /[\[\]:*?\/\\]/.test(name) ||
      names.has(name.toLocaleLowerCase())
    ) {
      throw new Error('Spreadsheet tab name is invalid or duplicated');
    }
    names.add(name.toLocaleLowerCase());

    if (
      !Array.isArray(tab.headers) ||
      tab.headers.length < 1 ||
      tab.headers.length > MAX_OUTPUT_COLUMNS ||
      !tab.headers.every(function(header) {
        return typeof header === 'string' && header.trim().length > 0;
      })
    ) {
      throw new Error('Each tab needs between 1 and 50 text headers');
    }
    if (!Array.isArray(tab.rows) || tab.rows.length > MAX_OUTPUT_ROWS) {
      throw new Error('Each tab may contain at most 1000 data rows');
    }

    totalCells += (tab.rows.length + 1) * tab.headers.length;
    if (totalCells > MAX_OUTPUT_CELLS) {
      throw new Error('Spreadsheet exceeds the 50000 cell limit');
    }

    const headers = tab.headers.map(function(header) {
      return normalizeOutputCell_(header, mode);
    });
    let formulaCount = 0;
    const rows = tab.rows.map(function(row) {
      if (!Array.isArray(row) || row.length > headers.length) {
        throw new Error('Spreadsheet rows must not exceed the header width');
      }
      const normalized = row.map(function(value) {
        if (value && typeof value === 'object') formulaCount++;
        return normalizeOutputCell_(value, mode);
      });
      while (normalized.length < headers.length) normalized.push('');
      return normalized;
    });
    return {
      name: name,
      headers: headers,
      rows: rows,
      formulaCount: formulaCount
    };
  });
}

function normalizeOutputCell_(value, mode) {
  if (value === null || value === undefined) return '';
  if (typeof value === 'number') {
    if (!Number.isFinite(value)) throw new Error('Spreadsheet numbers must be finite');
    return value;
  }
  if (typeof value === 'boolean') return value;
  if (typeof value === 'object') {
    const keys = Object.keys(value);
    if (
      mode !== 'formula' ||
      keys.length !== 1 ||
      keys[0] !== 'formula' ||
      typeof value.formula !== 'string'
    ) {
      throw new Error('Formula cells require formula mode and a formula value');
    }
    return validateSafeOutputFormula_(value.formula);
  }
  if (typeof value !== 'string' || value.length > MAX_OUTPUT_CELL_LENGTH) {
    throw new Error('Spreadsheet cells must be text, numbers, or booleans');
  }
  if (/^[=+\-@\t\r\n]/.test(value)) return "'" + value;
  return value;
}

function validateSpreadsheetMode_(value) {
  if (value === undefined || value === null || value === '') return 'static';
  if (value !== 'static' && value !== 'formula') {
    throw new Error('Spreadsheet mode must be static or formula');
  }
  return value;
}

function validateSafeOutputFormula_(formula) {
  if (
    formula.length > 1000 ||
    !formula.startsWith('=') ||
    /[\[\]{}!\\]/.test(formula) ||
    !/^=[A-Za-z0-9_.$,;:+*/%=<>()&"'\-\s]+$/.test(formula)
  ) {
    throw new Error('Formula contains unsupported syntax');
  }

  const withoutStrings = formula.replace(/"(?:[^"]|"")*"/g, '');
  if (withoutStrings.indexOf('"') !== -1) {
    throw new Error('Formula contains an unterminated text literal');
  }
  const withoutReferences = withoutStrings.replace(/\$?[A-Za-z]{1,3}\$?\d+/g, '');
  const identifierPattern = /[A-Za-z_][A-Za-z0-9_.]*/g;
  let match;
  while ((match = identifierPattern.exec(withoutReferences)) !== null) {
    const identifier = match[0];
    const name = identifier.toUpperCase();
    const suffix = withoutReferences.slice(match.index + identifier.length);
    if (
      name !== 'TRUE' &&
      name !== 'FALSE' &&
      (
        SAFE_OUTPUT_FORMULA_FUNCTIONS.indexOf(name) === -1 ||
        !/^\s*\(/.test(suffix)
      )
    ) {
      throw new Error('Formula uses an unsupported function or named range');
    }
  }
  return formula;
}

function validateOutputTitle_(value) {
  if (
    typeof value !== 'string' ||
    !value.trim() ||
    value.trim().length > 120 ||
    /[\r\n\u0000-\u001f]/.test(value)
  ) {
    throw new Error('Output title must be 1-120 characters without line breaks');
  }
  return value.trim();
}

function validateOutputShareTarget_(value) {
  if (value === undefined || value === null || value === '') return '';
  if (
    typeof value !== 'string' ||
    !/^[A-Z0-9.!#$%&'*+/=?^_`{|}~-]+@dafneconstruction\.com$/i.test(value)
  ) {
    throw new Error('Outputs may only be shared with one internal contact');
  }
  return value.trim().toLowerCase();
}

function trashNoraOutputFile_(fileId) {
  if (fileId) DriveApp.getFileById(fileId).setTrashed(true);
}
