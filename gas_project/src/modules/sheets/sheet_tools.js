function assertApprovedSpreadsheet(spreadsheetId, approvedSpreadsheetIds) {
  const requestedId = String(spreadsheetId || '').trim();
  if (
    requestedId &&
    Array.isArray(approvedSpreadsheetIds) &&
    approvedSpreadsheetIds.length === 1 &&
    String(approvedSpreadsheetIds[0] || '').trim() === requestedId
  ) {
    return SpreadsheetApp.openById(requestedId);
  }

  throw new Error('Bu Sheet tam ID allowlist onayında bulunmuyor');
}

// Tek sekme adı çözücüsü: tam ad → kırpılmış ad → büyük/küçük harf duyarsız tek eşleşme.
// Operatör sekmelerinde sondaki boşluk ("29.08.2026 ") ve harf farkı ("Data_cash") var.
function sheetResolveTab_(spreadsheet, name) {
  const raw = String(name === null || typeof name === 'undefined' ? '' : name);
  if (!raw.trim()) return null;
  const sheet = spreadsheet.getSheetByName(raw) || spreadsheet.getSheetByName(raw.trim());
  if (sheet || typeof spreadsheet.getSheets !== 'function') return sheet || null;
  const key = raw.trim().toLocaleLowerCase('tr');
  const matches = spreadsheet.getSheets().filter(function(item) {
    return String(item.getName()).trim().toLocaleLowerCase('tr') === key;
  });
  return matches.length === 1 ? matches[0] : null;
}

function sheetGetMetadata(params) {
  const sheet = assertApprovedSpreadsheet(
    params.spreadsheetId,
    params.approvedSpreadsheetIds
  );
  return getSheetTabMetadata_(sheet);
}

// Ölçüm (2026-12-04): çağrı başına ≈3 sn sabit gecikme, hücre başına ≪1 ms.
// Python tarafındaki PROFILE_BATCH_MAX_ROWS / PROFILE_BATCH_MAX_CELLS ile aynı kalmalı.
const PROFILE_BATCH_MAX_ROWS = 5000;
const PROFILE_BATCH_MAX_COLUMNS = 2000;
const PROFILE_BATCH_MAX_CELLS = 250000;

function sheetProfileBatch(params) {
  const startedAt = Date.now();
  const spreadsheet = assertApprovedSpreadsheet(
    params.spreadsheetId,
    params.approvedSpreadsheetIds
  );
  const sheet = sheetResolveTab_(spreadsheet, params.sheetName);
  if (!sheet) throw new Error('İzinli Spreadsheet içinde sekme bulunamadı');
  const sheetName = String(params.sheetName || '').trim();

  const dataRows = sheet.getLastRow();
  const dataColumns = sheet.getLastColumn();
  // startColumn/columnCount yoksa eski davranış: ilk 100 sütun.
  const startRow = Number(params.startRow);
  const requestedRows = Number(params.rowCount);
  const startColumn = params.startColumn === undefined ? 1 : Number(params.startColumn);
  const requestedColumns = params.columnCount === undefined
    ? Math.max(1, Math.min(dataColumns - startColumn + 1, 100))
    : Number(params.columnCount);
  if (
    !Number.isInteger(startRow) ||
    startRow < 2 ||
    !Number.isInteger(requestedRows) ||
    requestedRows < 1 ||
    requestedRows > PROFILE_BATCH_MAX_ROWS ||
    !Number.isInteger(startColumn) ||
    startColumn < 1 ||
    !Number.isInteger(requestedColumns) ||
    requestedColumns < 1 ||
    requestedColumns > PROFILE_BATCH_MAX_COLUMNS ||
    requestedRows * requestedColumns > PROFILE_BATCH_MAX_CELLS
  ) {
    throw new Error('Profil aralığı geçersiz');
  }

  const columnCount = Math.max(0, Math.min(requestedColumns, dataColumns - startColumn + 1));
  const openMs = Date.now() - startedAt;
  const rowCount = Math.min(requestedRows, Math.max(0, dataRows - startRow + 1));
  const headers = columnCount
    ? sheet.getRange(1, startColumn, 1, columnCount).getDisplayValues()[0]
    : [];
  const profiles = headers.map(function(header, index) {
    return {
      index: startColumn + index,
      header: String(header || '').slice(0, 200),
      emptyCount: 0,
      errorCount: 0,
      typeCounts: {
        text: 0,
        number: 0,
        date: 0,
        boolean: 0,
        error: 0
      }
    };
  });
  if (!rowCount || !columnCount) {
    return {
      sheetName: sheetName,
      startRow: startRow,
      startColumn: startColumn,
      columnCount: columnCount,
      rowCount: 0,
      blankRows: 0,
      dataColumns: dataColumns,
      columnsTruncated: dataColumns > startColumn + columnCount - 1,
      columns: profiles,
      timingMs: { open: openMs, total: Date.now() - startedAt }
    };
  }

  const readStartedAt = Date.now();
  const values = sheet.getRange(startRow, startColumn, rowCount, columnCount).getValues();
  const readMs = Date.now() - readStartedAt;
  let blankRows = 0;
  values.forEach(function(row) {
    let hasValue = false;
    row.forEach(function(value, index) {
      const profile = profiles[index];
      if (value === '' || value === null || typeof value === 'undefined') {
        profile.emptyCount++;
        return;
      }
      hasValue = true;
      if (
        typeof value === 'string' &&
        /^#(?:REF!|VALUE!|DIV\/0!|N\/A|NAME\?|NUM!|NULL!)/i.test(value.trim())
      ) {
        profile.errorCount++;
        profile.typeCounts.error++;
      } else if (value instanceof Date && !isNaN(value.getTime())) {
        profile.typeCounts.date++;
      } else if (typeof value === 'number' && isFinite(value)) {
        profile.typeCounts.number++;
      } else if (typeof value === 'boolean') {
        profile.typeCounts.boolean++;
      } else {
        profile.typeCounts.text++;
      }
    });
    if (!hasValue) blankRows++;
  });

  return {
    sheetName: sheetName,
    startRow: startRow,
    startColumn: startColumn,
    columnCount: columnCount,
    rowCount: rowCount,
    blankRows: blankRows,
    dataColumns: dataColumns,
    columnsTruncated: dataColumns > startColumn + columnCount - 1,
    columns: profiles,
    timingMs: { open: openMs, read: readMs, total: Date.now() - startedAt }
  };
}

function sheetInspectById(params) {
  const spreadsheet = assertApprovedSpreadsheet(
    params.spreadsheetId,
    params.approvedSpreadsheetIds
  );
  return {
    spreadsheetId: spreadsheet.getId(),
    spreadsheetName: spreadsheet.getName(),
    tabs: getSheetTabMetadata_(spreadsheet)
  };
}

function getSheetTabMetadata_(sheet) {
  const modifiedAt = DriveApp.getFileById(sheet.getId())
    .getLastUpdated()
    .toISOString();
  return sheet.getSheets().map(function(item) {
    const dataRows = item.getLastRow();
    const dataColumns = item.getLastColumn();
    const matrixLayout = getAttendanceMatrixLayout_(
      item.getName(),
      dataRows,
      dataColumns
    );
    const headerLimit = matrixLayout ? 12 : 100;
    const headerCount = Math.min(dataColumns, headerLimit);
    const headers = dataRows && headerCount
      ? item.getRange(1, 1, 1, headerCount)
        .getDisplayValues()[0]
        .map(function(value) {
          return String(value || '').slice(0, 200);
        })
      : [];
    const metadata = {
      name: item.getName(),
      sheetId: String(item.getSheetId()),
      isHidden: item.isSheetHidden(),
      rows: item.getMaxRows(),
      columns: item.getMaxColumns(),
      dataRows: dataRows,
      dataColumns: dataColumns,
      headers: headers,
      headersTruncated: dataColumns > headerCount,
      modifiedAt: modifiedAt
    };
    if (matrixLayout) metadata.matrixLayout = matrixLayout;
    const importedFrom = sheetImportedFrom_(sheet, item);
    if (importedFrom) metadata.importedFrom = importedFrom;
    return metadata;
  });
}

// IMPORTRANGE ile başka dosyadan çekilen sekmeyi bildirir (operatör, 2026-12-22). Formül metni ve
// hücre değeri dönmez; yalnızca formülün hücresi, kaynak dosya kimliği, aralık ve sarmalayan filtre.
const IMPORT_SCAN_ROWS = 10;
const IMPORT_SCAN_COLUMNS = 26;
const IMPORT_WRAPPERS = ['QUERY', 'FILTER', 'UNIQUE', 'SORTN', 'ARRAY_CONSTRAIN', 'CHOOSECOLS', 'CHOOSEROWS'];

// shortcut: yalnızca ilk 10×26 hücredeki ilk IMPORTRANGE okunur; {A;B} birleşimi ya da başka sekme
// üzerinden dolaylı içe aktarma görünmez, operatör bunları kullanırsa tarama genişletilmeli.
function sheetImportedFrom_(spreadsheet, sheet) {
  const rows = Math.min(sheet.getLastRow(), IMPORT_SCAN_ROWS);
  const columns = Math.min(sheet.getLastColumn(), IMPORT_SCAN_COLUMNS);
  if (!rows || !columns) return null;
  let formulas;
  try {
    formulas = sheet.getRange(1, 1, rows, columns).getFormulas();
  } catch (error) {
    return null; // tespit en iyi çabadır; metadata'yı asla bozmaz
  }
  for (let r = 0; r < formulas.length; r++) {
    for (let c = 0; c < formulas[r].length; c++) {
      const formula = String(formulas[r][c] || '');
      const match = /IMPORTRANGE\s*\(\s*([^,;]+?)\s*[,;]\s*([^)]+?)\s*\)/i.exec(formula);
      if (!match) continue;
      const outer = formula.slice(0, match.index).toUpperCase();
      const wrappers = IMPORT_WRAPPERS.filter(function(name) {
        return new RegExp('\\b' + name + '\\s*\\(').test(outer);
      });
      const source = sheetImportArg_(spreadsheet, sheet, match[1]);
      const id = /\/d\/([A-Za-z0-9_-]{20,})/.exec(source) || /^([A-Za-z0-9_-]{20,})$/.exec(source);
      const rawRange = sheetImportArg_(spreadsheet, sheet, match[2]);
      const range = /^[^!]{1,100}(?:![A-Za-z0-9$:]{1,30})?$/.test(rawRange) ? rawRange : '';
      return {
        cell: tableColumnLetter_(c) + (r + 1),
        sourceId: id ? id[1] : '',
        range: range,
        filtered: wrappers.length > 0,
        wrappers: wrappers,
        scope: sheetImportScope_(c, range)
      };
    }
  }
  return null;
}

// whole_tab: formül A sütunundan en az 2 sütun çeker (sekme kopyadır); partial: yalnızca bazı
// sütun/hücreler içe aktarılır (ör. IdariKadro'da kişi listesi), geri kalanı elle girilir.
function sheetImportScope_(columnIndex, range) {
  if (!range) return 'unknown';
  if (range.indexOf('!') === -1) return columnIndex === 0 ? 'whole_tab' : 'partial';
  const columns = range.split('!').pop().replace(/[$\d]/g, '').split(':');
  const start = tableLetterIndex_(columns[0]);
  const end = tableLetterIndex_(columns[1] || columns[0]);
  if (start < 0 || end < 0) return 'unknown';
  return columnIndex === 0 && end - start + 1 >= 2 ? 'whole_tab' : 'partial';
}

// IMPORTRANGE argümanı: "metin" ya da hücre başvurusu (ör. sources!B2); birleştirme ifadesi çözülmez.
function sheetImportArg_(spreadsheet, sheet, text) {
  const arg = String(text || '').trim();
  const quoted = /^"([^"]*)"$/.exec(arg);
  if (quoted) return quoted[1].trim();
  try {
    if (/^(?:'[^']+'|[^\s!'"(),;&]+)!\$?[A-Z]{1,3}\$?\d+$/i.test(arg)) {
      return String(spreadsheet.getRange(arg).getDisplayValue()).trim();
    }
    if (/^\$?[A-Z]{1,3}\$?\d+$/i.test(arg)) {
      return String(sheet.getRange(arg).getDisplayValue()).trim();
    }
  } catch (error) {
    return '';
  }
  return '';
}

function getAttendanceMatrixLayout_(sheetName, dataRows, dataColumns) {
  if (sheetName !== 'IdariKadro' && sheetName !== 'Mesai_Puantaj') {
    return null;
  }
  const dateHeaderStartColumn = dataColumns >= 13 ? 13 : null;
  return {
    kind: 'attendance_matrix',
    headerRow: 1,
    dataStartRow: 2,
    dateHeaderStartColumn: dateHeaderStartColumn,
    dateHeaderStartColumnLetter: dateHeaderStartColumn ? 'M' : null,
    employeeDataRows: Math.max(0, dataRows - 1),
    headersContainOnlyStaticColumns: true
  };
}

function monitorListSpreadsheets() {
  return [];
}

function monitorGetSheetScopes(params) {
  throw new Error('Drive için otomatik içerik izleme etkin değil');
}

function monitorSheetScope(params) {
  throw new Error('Drive için otomatik içerik izleme etkin değil');
}

function sheetReadRange(params) {
  const sheet = assertApprovedSpreadsheet(
    params.spreadsheetId,
    params.approvedSpreadsheetIds
  );
  const tab = sheetResolveTab_(sheet, params.sheetName);
  if (!tab) throw new Error('İzinli Spreadsheet içinde sekme bulunamadı');
  const range = tab.getRange(params.rangeA1);
  return range.getValues();
}

function sheetGetDateSummary(params) {
  const spreadsheet = assertApprovedSpreadsheet(
    params.spreadsheetId,
    params.approvedSpreadsheetIds
  );
  const sheet = sheetResolveTab_(spreadsheet, params.sheetName);
  if (!sheet) throw new Error('İzinli Spreadsheet içinde sekme bulunamadı');
  const sheetName = String(params.sheetName || '').trim();

  const mode = String(params.mode || '');
  if (mode !== 'column_values' && mode !== 'date_headers') {
    throw new Error('Tarih özeti modu column_values veya date_headers olmalıdır');
  }
  const headerRow = Number(params.headerRow || 1);
  const dataStartRow = Number(params.dataStartRow || headerRow + 1);
  const lastRow = sheet.getLastRow();
  const lastColumn = sheet.getLastColumn();
  if (
    !Number.isInteger(headerRow) ||
    headerRow < 1 ||
    !Number.isInteger(dataStartRow) ||
    dataStartRow <= headerRow
  ) {
    throw new Error('Başlık veya veri başlangıç satırı geçersiz');
  }

  const timeZone = Session.getScriptTimeZone();
  const today = Utilities.formatDate(new Date(), timeZone, 'yyyy-MM-dd');
  if (mode === 'column_values') {
    const columnIndex = Number(params.columnIndex);
    if (
      !Number.isInteger(columnIndex) ||
      columnIndex < 1 ||
      columnIndex > lastColumn
    ) {
      throw new Error('Tarih kolonu geçersiz veya sekme dışında');
    }
    const rowCount = Math.max(0, lastRow - dataStartRow + 1);
    if (rowCount > 100000) {
      throw new Error('Tarih kolonu 100000 satır sınırını aşıyor');
    }
    const values = rowCount
      ? sheet.getRange(dataStartRow, columnIndex, rowCount, 1).getValues()
      : [];
    let latestDate = '';
    let latestDateRowCount = 0;
    let validDateCount = 0;
    let invalidDateCount = 0;
    values.forEach(function(row) {
      const value = row[0];
      if (value === '' || value === null || typeof value === 'undefined') return;
      const date = procurementDateToIso(value, timeZone);
      if (!date) {
        invalidDateCount++;
        return;
      }
      validDateCount++;
      if (date > latestDate) {
        latestDate = date;
        latestDateRowCount = 1;
      } else if (date === latestDate) {
        latestDateRowCount++;
      }
    });
    return {
      sheetName: sheetName,
      mode: mode,
      asOfDate: today,
      dataStartRow: dataStartRow,
      rowsScanned: rowCount,
      columnIndex: columnIndex,
      validDateCount: validDateCount,
      invalidDateCount: invalidDateCount,
      latestDate: latestDate || null,
      latestDateRowCount: latestDateRowCount
    };
  }

  const dateHeaderStartColumn = Number(params.dateHeaderStartColumn || 1);
  if (
    !Number.isInteger(dateHeaderStartColumn) ||
    dateHeaderStartColumn < 1 ||
    dateHeaderStartColumn > lastColumn
  ) {
    throw new Error('Tarih başlığı başlangıç kolonu geçersiz');
  }
  const headers = sheet
    .getRange(headerRow, dateHeaderStartColumn, 1, lastColumn - dateHeaderStartColumn + 1)
    .getValues()[0];
  const dateColumns = [];
  let lastDateHeaderColumn = null;
  headers.forEach(function(value, offset) {
    const date = procurementDateToIso(value, timeZone);
    if (date) {
      lastDateHeaderColumn = dateHeaderStartColumn + offset;
      dateColumns.push({
        columnIndex: lastDateHeaderColumn,
        date: date
      });
    }
  });
  const rowCount = Math.max(0, lastRow - dataStartRow + 1);
  const columnCount = lastDateHeaderColumn
    ? lastDateHeaderColumn - dateHeaderStartColumn + 1
    : 0;
  if (rowCount * columnCount > 1000000) {
    throw new Error('Tarih başlığı taraması 1000000 hücre sınırını aşıyor');
  }
  const values = rowCount && dateColumns.length
    ? sheet.getRange(
        dataStartRow,
        dateHeaderStartColumn,
        rowCount,
        columnCount
      ).getValues()
    : [];
  let latestDateHeader = '';
  let latestDate = '';
  let latestDateColumn = null;
  let latestDateCellCount = 0;
  let futureDateHeaderCount = 0;
  dateColumns.forEach(function(dateColumn) {
    if (dateColumn.date > latestDateHeader) latestDateHeader = dateColumn.date;
    if (dateColumn.date > today) futureDateHeaderCount++;
    let nonEmptyCount = 0;
    const offset = dateColumn.columnIndex - dateHeaderStartColumn;
    values.forEach(function(row) {
      const value = row[offset];
      if (
        value !== '' &&
        value !== null &&
        typeof value !== 'undefined'
      ) {
        nonEmptyCount++;
      }
    });
    if (nonEmptyCount && dateColumn.date > latestDate) {
      latestDate = dateColumn.date;
      latestDateColumn = dateColumn.columnIndex;
      latestDateCellCount = nonEmptyCount;
    } else if (nonEmptyCount && dateColumn.date === latestDate) {
      latestDateCellCount += nonEmptyCount;
    }
  });
  return {
    sheetName: sheetName,
    mode: mode,
    asOfDate: today,
    headerRow: headerRow,
    dataStartRow: dataStartRow,
    rowsScanned: rowCount,
    dateColumnCount: dateColumns.length,
    futureDateHeaderCount: futureDateHeaderCount,
    latestDateHeader: latestDateHeader || null,
    latestPopulatedDate: latestDate || null,
    latestPopulatedColumnIndex: latestDateColumn,
    nonEmptyCellsOnLatestPopulatedDate: latestDateCellCount
  };
}

function procurementGetLatest(params) {
  const spreadsheet = assertApprovedSpreadsheet(
    params.spreadsheetId,
    params.approvedSpreadsheetIds
  );
  const sheet = sheetResolveTab_(spreadsheet, params.sheetName || 'Data_Proc');
  if (!sheet) {
    throw new Error('İzinli satın alma Sheet içinde istenen sekme bulunamadı');
  }

  const values = sheet.getDataRange().getValues();
  if (values.length < 2) {
    throw new Error('Satın alma sekmesi içinde kayıt bulunamadı');
  }

  const headers = values[0].map(normalizeProcurementHeader);
  const expectedHeaders = {
    requestNo: 'TALEP NO',
    item: 'ENVANTER',
    unit: 'BİRİM',
    description: 'AÇIKLAMA',
    quantity: 'TALEP MİKTARI',
    status: 'TALEP DURUMU',
    supplier: 'TEDARİK EDİLEN FİRMA',
    unitPrice: 'BİRİM FİYAT',
    currency: 'PARA BİRİMİ',
    amountExcludingVat: 'TUTAR (KDV HARİÇ)',
    amountIncludingVat: 'TUTAR (KDV DAHİL)',
    receivedQuantity: 'TESLİM ALINAN MİKTAR',
    remainingQuantity: 'KALAN MİKTAR'
  };
  const columns = {};
  const missingHeaders = [];
  Object.keys(expectedHeaders).forEach(function(key) {
    columns[key] = headers.indexOf(normalizeProcurementHeader(expectedHeaders[key]));
    if (columns[key] === -1) missingHeaders.push(expectedHeaders[key]);
  });
  if (missingHeaders.length) {
    throw new Error('Data_Proc başlıkları eksik: ' + missingHeaders.join(', '));
  }

  const dateTypes = [
    { key: 'request', header: 'TALEP TARİHİ', recordField: 'requestDate' },
    { key: 'delivery', header: 'İRSALİYE TARİHİ', recordField: 'deliveryNoteDate' },
    { key: 'invoice', header: 'FATURA TARİHİ', recordField: 'invoiceDate' }
  ];
  dateTypes.forEach(function(dateType) {
    dateType.column = headers.indexOf(normalizeProcurementHeader(dateType.header));
  });
  if (dateTypes.every(function(dateType) { return dateType.column === -1; })) {
    throw new Error('Satın alma sekmesi içinde desteklenen tarih kolonu bulunamadı');
  }

  const timeZone = Session.getScriptTimeZone();
  const today = Utilities.formatDate(new Date(), timeZone, 'yyyy-MM-dd');
  const latestByDateType = {};
  dateTypes.forEach(function(dateType) {
    latestByDateType[dateType.key] = latestProcurementDateGroup(
      values,
      columns,
      dateType,
      dateTypes,
      today,
      timeZone
    );
  });

  return {
    sourceSheet: String(params.sheetName || 'Data_Proc').trim(),
    asOfDate: today,
    latestByDateType: latestByDateType
  };
}

function latestProcurementDateGroup(values, columns, dateType, dateTypes, today, timeZone) {
  if (dateType.column === -1) {
    return {
      column: dateType.header,
      available: false,
      latest: null,
      latestNotFuture: null,
      futureDateRecordCount: 0,
      invalidDateCount: 0
    };
  }

  let latestDate = '';
  let latestRows = [];
  let latestNotFutureDate = '';
  let latestNotFutureRows = [];
  let futureDateRecordCount = 0;
  let invalidDateCount = 0;
  for (let index = 1; index < values.length; index++) {
    const row = values[index];
    const requestNo = row[columns.requestNo];
    if (requestNo === null || String(requestNo).trim() === '') continue;

    const rawDate = row[dateType.column];
    if (
      rawDate === null ||
      typeof rawDate === 'undefined' ||
      (typeof rawDate === 'string' && rawDate.trim() === '')
    ) {
      continue;
    }
    const date = procurementDateToIso(rawDate, timeZone);
    if (!date) {
      invalidDateCount++;
      continue;
    }
    const entry = {
      date: date,
      record: buildProcurementRecord(row, index + 1, columns, dateTypes, timeZone)
    };
    if (date > today) futureDateRecordCount++;

    if (date > latestDate) {
      latestDate = date;
      latestRows = [entry];
    } else if (date === latestDate) {
      latestRows.push(entry);
    }

    if (date <= today && date > latestNotFutureDate) {
      latestNotFutureDate = date;
      latestNotFutureRows = [entry];
    } else if (date === latestNotFutureDate) {
      latestNotFutureRows.push(entry);
    }
  }

  return {
    column: dateType.header,
    available: true,
    latest: latestDate
      ? {
          date: latestDate,
          isFutureDate: latestDate > today,
          records: latestRows.map(function(entry) { return entry.record; })
        }
      : null,
    latestNotFuture: latestNotFutureDate
      ? {
          date: latestNotFutureDate,
          records: latestNotFutureRows.map(function(entry) { return entry.record; })
        }
      : null,
    futureDateRecordCount: futureDateRecordCount,
    invalidDateCount: invalidDateCount
  };
}

function procurementQualitySummary(params) {
  const latest = procurementGetLatest(params);
  const latestByDateType = {};
  Object.keys(latest.latestByDateType).forEach(function(key) {
    const group = latest.latestByDateType[key];
    latestByDateType[key] = {
      column: group.column,
      available: group.available,
      futureDateRecordCount: group.futureDateRecordCount,
      invalidDateCount: group.invalidDateCount
    };
  });
  return {
    sourceSheet: latest.sourceSheet,
    asOfDate: latest.asOfDate,
    latestByDateType: latestByDateType
  };
}

function buildProcurementRecord(row, sheetRow, columns, dateTypes, timeZone) {
  const result = {
    sheetRow: sheetRow,
    requestNo: row[columns.requestNo],
    item: row[columns.item],
    unit: row[columns.unit],
    description: row[columns.description],
    quantity: row[columns.quantity],
    status: row[columns.status],
    supplier: row[columns.supplier],
    unitPrice: row[columns.unitPrice],
    currency: row[columns.currency],
    amountExcludingVat: row[columns.amountExcludingVat],
    amountIncludingVat: row[columns.amountIncludingVat],
    receivedQuantity: row[columns.receivedQuantity],
    remainingQuantity: row[columns.remainingQuantity]
  };
  dateTypes.forEach(function(dateType) {
    result[dateType.recordField] = dateType.column === -1
      ? null
      : procurementDateToIso(row[dateType.column], timeZone) || null;
  });
  return result;
}

function normalizeProcurementHeader(value) {
  return String(value || '')
    .normalize('NFD')
    .replace(/[\u0300-\u036f]/g, '')
    .toUpperCase()
    .replace(/[^A-Z0-9]/g, '');
}

function procurementDateToIso(value, timeZone) {
  if (value instanceof Date && !isNaN(value.getTime())) {
    return Utilities.formatDate(value, timeZone, 'yyyy-MM-dd');
  }

  if (typeof value === 'number' && isFinite(value)) {
    if (value < 1 || value > 2958465) return '';
    const date = new Date(Date.UTC(1899, 11, 30) + Math.floor(value) * 86400000);
    if (isNaN(date.getTime())) return '';
    return Utilities.formatDate(date, 'UTC', 'yyyy-MM-dd');
  }

  const text = String(value || '').trim();
  if (!text) return '';
  const isoMatch = text.match(/^(\d{4})-(\d{1,2})-(\d{1,2})/);
  const localizedMatch = text.match(/^(\d{1,2})[./-](\d{1,2})[./-](\d{4})$/);
  const match = isoMatch || localizedMatch;
  if (match) {
    const year = Number(isoMatch ? match[1] : match[3]);
    const month = Number(match[2]);
    const day = Number(isoMatch ? match[3] : match[1]);
    const date = new Date(Date.UTC(year, month - 1, day));
    if (
      date.getUTCFullYear() !== year ||
      date.getUTCMonth() !== month - 1 ||
      date.getUTCDate() !== day
    ) {
      return '';
    }
    return Utilities.formatDate(date, 'UTC', 'yyyy-MM-dd');
  }
  return '';
}

function sheetExportCsv(params) {
  const spreadsheet = assertApprovedSpreadsheet(
    params.spreadsheetId,
    params.approvedSpreadsheetIds
  );
  const sheet = sheetResolveTab_(spreadsheet, params.sheetName);
  if (!sheet) {
    throw new Error('İstenen sekme bulunamadı');
  }
  const hasMaxCells = params.maxCells !== undefined;
  const hasMaxCharacters = params.maxCharacters !== undefined;
  const maxCells = hasMaxCells ? Number(params.maxCells) : Infinity;
  const maxCharacters = hasMaxCharacters
    ? Number(params.maxCharacters)
    : Infinity;
  if (
    (hasMaxCells &&
      (!Number.isSafeInteger(maxCells) || maxCells < 1 || maxCells > 100000)) ||
    (hasMaxCharacters &&
      (!Number.isSafeInteger(maxCharacters) ||
        maxCharacters < 1 ||
        maxCharacters > 5000000))
  ) {
    throw new Error('CSV dışa aktarma sınırları geçersiz');
  }
  const lastRow = sheet.getLastRow();
  const lastColumn = sheet.getLastColumn();
  if (lastRow * lastColumn > maxCells) {
    throw new Error('Sekme hücre sınırını aşıyor');
  }
  const range = sheet.getDataRange();
  const rows = range.getValues();
  let characterCount = 0;
  const csvRows = rows.map(function(row) {
    const cells = row.map(function(value) {
      const text = value === null ? '' : String(value);
      const cell = '"' + text.replace(/"/g, '""').replace(/\r?\n/g, ' ') + '"';
      characterCount += cell.length + 1;
      if (characterCount > maxCharacters) {
        throw new Error('CSV karakter sınırını aşıyor');
      }
      return cell;
    }).join(',');
    characterCount += 1;
    if (characterCount > maxCharacters) {
      throw new Error('CSV karakter sınırını aşıyor');
    }
    return cells;
  });
  return csvRows.join('\n');
}

