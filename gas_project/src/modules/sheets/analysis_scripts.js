// Salt-okuma analiz betikleri: ham hücre döndürmez; yalnızca sayı, aralık, toplam ve kısa kod
// sıklığı döner. Kullanıcı Sheet'ine yazma yok. Python tarafı sonucu hafızaya "ölçülmüş gerçek"
// olarak yazar (server/.../monitoring/analysis_scripts.py); sürümü değiştirirsen orada da yükselt.
const ANALYSIS_MAX_CELLS = 1000000;
const ANALYSIS_MAX_COLUMNS = 100;
const ANALYSIS_MIN_SERIES = 7;
const ANALYSIS_MAX_DISTINCT = 1000;
const ANALYSIS_CODE_LENGTH = 20;
const ANALYSIS_MATRIX_CODE_LENGTH = 8;
const ANALYSIS_MIN_CODE_COUNT = 3;

function analysisOpenTab_(params) {
  const spreadsheet = assertApprovedSpreadsheet(
    params.spreadsheetId,
    params.approvedSpreadsheetIds
  );
  const sheet = sheetResolveTab_(spreadsheet, params.sheetName);
  if (!sheet) throw new Error('İzinli Spreadsheet içinde sekme bulunamadı');
  const sheetName = String(params.sheetName || '').trim();
  const headerRow = Number(params.headerRow || 1);
  const dataStartRow = Number(params.dataStartRow || headerRow + 1);
  if (
    !Number.isInteger(headerRow) ||
    headerRow < 1 ||
    !Number.isInteger(dataStartRow) ||
    dataStartRow <= headerRow
  ) {
    throw new Error('Başlık veya veri başlangıç satırı geçersiz');
  }
  const lastRow = sheet.getLastRow();
  return {
    sheet: sheet,
    sheetName: sheetName,
    headerRow: headerRow,
    dataStartRow: dataStartRow,
    lastColumn: sheet.getLastColumn(),
    rowCount: Math.max(0, lastRow - dataStartRow + 1),
    timeZone: Session.getScriptTimeZone()
  };
}

function analysisAssertCells_(rows, columns) {
  if (rows * columns > ANALYSIS_MAX_CELLS) {
    throw new Error('Analiz ' + ANALYSIS_MAX_CELLS + ' hücre sınırını aşıyor');
  }
}

function analysisKind_(value, timeZone) {
  if (value === '' || value === null || typeof value === 'undefined') return 'empty';
  if (value instanceof Date) return isNaN(value.getTime()) ? 'error' : 'date';
  if (typeof value === 'number') return isFinite(value) ? 'number' : 'error';
  if (typeof value === 'boolean') return 'boolean';
  const text = String(value).trim();
  if (!text) return 'empty';
  if (/^#(?:REF!|VALUE!|DIV\/0!|N\/A|NAME\?|NUM!|NULL!)/i.test(text)) return 'error';
  return 'text';
}

// Başlık hücresini ISO tarihe çevirir; küçük sayılar (1, 2, ...) tarih sayılmaz.
function analysisHeaderDate_(value, timeZone) {
  if (typeof value === 'number' && value < 36526) return '';
  return procurementDateToIso(value, timeZone);
}

function analysisTopCodes_(counts, maxLength) {
  return Object.keys(counts)
    .filter(function(code) {
      return code.length <= maxLength && counts[code] >= ANALYSIS_MIN_CODE_COUNT;
    })
    .sort(function(a, b) { return counts[b] - counts[a] || (a < b ? -1 : 1); })
    .slice(0, 10)
    .map(function(code) { return { value: code, count: counts[code] }; });
}

function analysisCountCode_(counts, value) {
  const code = String(value).trim();
  if (code in counts) counts[code]++;
  else if (Object.keys(counts).length < ANALYSIS_MAX_DISTINCT) counts[code] = 1;
}

// Tarih başlıklı matris (örn. puantaj/mesai): statik sütunlar + ardışık tarih sütunları.
// Tarih başlangıç sütunu verilmezse başlıklardaki en uzun ardışık tarih dizisinden bulunur.
function sheetMatrixSummary(params) {
  const tab = analysisOpenTab_(params);
  const recentLimit = Math.min(Math.max(Number(params.recentDays || 14), 1), 62);
  const headers = tab.lastColumn
    ? tab.sheet.getRange(tab.headerRow, 1, 1, tab.lastColumn).getValues()[0]
    : [];
  const headerDates = headers.map(function(value) {
    return analysisHeaderDate_(value, tab.timeZone);
  });

  let startColumn = 0;
  let endColumn = 0;
  if (params.dateHeaderStartColumn !== undefined) {
    startColumn = Number(params.dateHeaderStartColumn);
    if (!Number.isInteger(startColumn) || startColumn < 1 || startColumn > tab.lastColumn) {
      throw new Error('Tarih başlığı başlangıç kolonu geçersiz');
    }
    for (let i = startColumn - 1; i < headerDates.length; i++) {
      if (headerDates[i]) endColumn = i + 1;
    }
  } else {
    let runStart = -1;
    let bestLength = 0;
    for (let i = 0; i <= headerDates.length; i++) {
      if (i < headerDates.length && headerDates[i]) {
        if (runStart < 0) runStart = i;
        continue;
      }
      if (runStart >= 0 && i - runStart > bestLength) {
        startColumn = runStart + 1;
        endColumn = i;
        bestLength = i - runStart;
      }
      runStart = -1;
    }
  }
  if (!endColumn || endColumn - startColumn + 1 < ANALYSIS_MIN_SERIES) {
    throw new Error('Başlıklarda ardışık tarih sütunları bulunamadı');
  }

  const width = endColumn - startColumn + 1;
  analysisAssertCells_(tab.rowCount, width + startColumn - 1);
  const values = tab.rowCount
    ? tab.sheet.getRange(tab.dataStartRow, startColumn, tab.rowCount, width).getValues()
    : [];
  const staticColumns = startColumn - 1;
  const staticValues = tab.rowCount && staticColumns
    ? tab.sheet.getRange(tab.dataStartRow, 1, tab.rowCount, staticColumns).getValues()
    : [];
  const employeeRows = staticValues.filter(function(row) {
    return row.some(function(value) { return analysisKind_(value, tab.timeZone) !== 'empty'; });
  }).length;

  const days = [];
  for (let offset = 0; offset < width; offset++) {
    days.push({ date: headerDates[startColumn - 1 + offset], column: startColumn + offset, filled: 0, sum: 0, numbers: 0 });
  }
  const kinds = { number: 0, text: 0, date: 0, boolean: 0, error: 0 };
  const codes = {};
  let numberSum = 0;
  let numberMin = null;
  let numberMax = null;
  values.forEach(function(row) {
    row.forEach(function(value, offset) {
      const kind = analysisKind_(value, tab.timeZone);
      if (kind === 'empty') return;
      kinds[kind]++;
      days[offset].filled++;
      if (kind === 'number') {
        days[offset].sum += value;
        days[offset].numbers++;
        numberSum += value;
        numberMin = numberMin === null ? value : Math.min(numberMin, value);
        numberMax = numberMax === null ? value : Math.max(numberMax, value);
      } else if (kind === 'text') {
        analysisCountCode_(codes, value);
      }
    });
  });

  const byDate = days
    .filter(function(day) { return day.date; })
    .sort(function(a, b) { return a.date < b.date ? -1 : a.date > b.date ? 1 : 0; });
  const filledDays = byDate.filter(function(day) { return day.filled > 0; });
  const lastFilled = filledDays.length ? filledDays[filledDays.length - 1] : null;
  const upToLast = lastFilled
    ? byDate.filter(function(day) { return day.date <= lastFilled.date; })
    : [];
  const gaps = upToLast.filter(function(day) { return day.filled === 0; });
  const months = {};
  byDate.forEach(function(day) {
    const month = day.date.slice(0, 7);
    const entry = months[month] || (months[month] = { month: month, days: 0, activeDays: 0, filledCells: 0 });
    entry.days++;
    if (day.filled > 0) entry.activeDays++;
    entry.filledCells += day.filled;
  });

  return {
    script: 'matrix_summary',
    sheetName: tab.sheetName,
    asOfDate: Utilities.formatDate(new Date(), tab.timeZone, 'yyyy-MM-dd'),
    layout: {
      headerRow: tab.headerRow,
      dataStartRow: tab.dataStartRow,
      staticColumns: staticColumns,
      dateStartColumn: startColumn,
      dateEndColumn: endColumn,
      dateCount: byDate.length,
      firstDate: byDate[0].date,
      lastDate: byDate[byDate.length - 1].date
    },
    rowsScanned: tab.rowCount,
    employeeRows: employeeRows,
    filledCells: kinds.number + kinds.text + kinds.date + kinds.boolean + kinds.error,
    valueKinds: kinds,
    numbers: numberMin === null ? null : { sum: numberSum, min: numberMin, max: numberMax },
    topCodes: analysisTopCodes_(codes, ANALYSIS_MATRIX_CODE_LENGTH),
    lastFilledDate: lastFilled ? lastFilled.date : null,
    emptyDaysBeforeLastFilled: gaps.length,
    firstEmptyDays: gaps.slice(0, 20).map(function(day) { return day.date; }),
    recentDays: upToLast.slice(-recentLimit).map(function(day) {
      return { date: day.date, filled: day.filled, numberSum: day.sum };
    }),
    monthly: Object.keys(months).sort().slice(-48).map(function(key) { return months[key]; })
  };
}

// Uzun (satır tablosu) sekme: sütun başına dolu/boş, tür, aralık ve düşük çeşitlilikli kod sıklığı.
// dateColumn (1 tabanlı) verilirse aylık satır sayısı; valueColumn (1 tabanlı) verilirse aylık toplam.
function sheetLongTableSummary(params) {
  const tab = analysisOpenTab_(params);
  const columnCount = Math.min(tab.lastColumn, ANALYSIS_MAX_COLUMNS);
  analysisAssertCells_(tab.rowCount, columnCount);
  const headers = columnCount
    ? tab.sheet.getRange(tab.headerRow, 1, 1, columnCount).getDisplayValues()[0]
    : [];
  const values = tab.rowCount && columnCount
    ? tab.sheet.getRange(tab.dataStartRow, 1, tab.rowCount, columnCount).getValues()
    : [];

  const dateColumn = params.dateColumn === undefined ? 0 : Number(params.dateColumn);
  const valueColumn = params.valueColumn === undefined ? 0 : Number(params.valueColumn);
  [dateColumn, valueColumn].forEach(function(column) {
    if (!Number.isInteger(column) || column < 0 || column > columnCount) {
      throw new Error('Tarih veya değer kolonu geçersiz');
    }
  });

  const stats = headers.map(function(header, index) {
    return {
      index: index + 1,
      header: String(header || '').slice(0, 200),
      empty: 0,
      kinds: { number: 0, text: 0, date: 0, boolean: 0, error: 0 },
      counts: {},
      distinctCapped: false,
      min: null,
      max: null,
      sum: 0,
      minDate: '',
      maxDate: ''
    };
  });
  const monthly = {};
  values.forEach(function(row) {
    let rowMonth = '';
    row.forEach(function(value, index) {
      const stat = stats[index];
      const kind = analysisKind_(value, tab.timeZone);
      if (kind === 'empty') {
        stat.empty++;
        return;
      }
      stat.kinds[kind]++;
      if (kind === 'number') {
        stat.sum += value;
        stat.min = stat.min === null ? value : Math.min(stat.min, value);
        stat.max = stat.max === null ? value : Math.max(stat.max, value);
      }
      const date = kind === 'date' || kind === 'text'
        ? procurementDateToIso(value, tab.timeZone)
        : '';
      if (date) {
        if (!stat.minDate || date < stat.minDate) stat.minDate = date;
        if (date > stat.maxDate) stat.maxDate = date;
        if (index + 1 === dateColumn) rowMonth = date.slice(0, 7);
      }
      if (kind === 'text' || kind === 'boolean') {
        const code = String(value).trim();
        if (code in stat.counts) stat.counts[code]++;
        else if (Object.keys(stat.counts).length < ANALYSIS_MAX_DISTINCT) stat.counts[code] = 1;
        else stat.distinctCapped = true;
      }
    });
    if (dateColumn && rowMonth) {
      const entry = monthly[rowMonth] || (monthly[rowMonth] = { month: rowMonth, rows: 0, valueSum: 0 });
      entry.rows++;
      if (valueColumn && typeof row[valueColumn - 1] === 'number') entry.valueSum += row[valueColumn - 1];
    }
  });

  return {
    script: 'long_table_summary',
    sheetName: tab.sheetName,
    asOfDate: Utilities.formatDate(new Date(), tab.timeZone, 'yyyy-MM-dd'),
    rowsScanned: tab.rowCount,
    columnsScanned: columnCount,
    columnsTruncated: tab.lastColumn > columnCount,
    columns: stats.map(function(stat) {
      const distinct = Object.keys(stat.counts).length;
      const lowCardinality = distinct > 0 && distinct <= 20 && !stat.distinctCapped;
      return {
        index: stat.index,
        header: stat.header,
        empty: stat.empty,
        kinds: stat.kinds,
        distinct: distinct,
        distinctCapped: stat.distinctCapped,
        numbers: stat.min === null ? null : { sum: stat.sum, min: stat.min, max: stat.max },
        dates: stat.minDate ? { min: stat.minDate, max: stat.maxDate } : null,
        topValues: lowCardinality ? analysisTopCodes_(stat.counts, ANALYSIS_CODE_LENGTH) : []
      };
    }),
    monthly: Object.keys(monthly).sort().slice(-48).map(function(key) { return monthly[key]; })
  };
}
