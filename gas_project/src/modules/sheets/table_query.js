// Proje raporları için genel, parametrik, salt-okuma tablo sorguları. SistemDafne MailServisi
// desenlerinden (bekleyen talep, teslimat farkı, kasa kodu eşleşmesi, stok bakiyesi, artımlı satır)
// genelleştirildi; hangi sekme/sütunun okunacağını çağıran (model veya denetim kataloğu) verir.
// Kullanıcı Sheet'ine yazma yok; kaynak ID'si/sekme adı koda girmez; hassas sütunlar çıktıya girmez.
const TABLE_MAX_CELLS = 1000000;
const TABLE_MAX_ROWS_OUT = 50;
const TABLE_MAX_SELECT = 12;
const TABLE_MAX_GROUPS = 100;
const TABLE_MAX_TEXT = 200;
const TABLE_HEADER_SCAN_ROWS = 10;
const TABLE_SENSITIVE_EXACT = ['TC', 'TCNO', 'TEL', 'GSM'];
const TABLE_SENSITIVE_PARTS = ['KIMLIK', 'IBAN', 'SIGORTA', 'MAAS', 'TELEFON', 'PASAPORT'];
const TABLE_TRUE_TEXTS = ['true', 'doğru', 'dogru', 'evet', 'x', '✓', '✔'];
const TABLE_FALSE_TEXTS = ['', 'false', 'yanlış', 'yanlis', 'hayır', 'hayir'];

function tableIsSensitive_(header) {
  const key = normalizeProcurementHeader(header);
  return TABLE_SENSITIVE_EXACT.indexOf(key) !== -1 ||
    TABLE_SENSITIVE_PARTS.some(function(part) { return key.indexOf(part) !== -1; });
}

function tableColumnLetter_(index) {
  let n = index + 1;
  let letters = '';
  while (n > 0) {
    const rest = (n - 1) % 26;
    letters = String.fromCharCode(65 + rest) + letters;
    n = Math.floor((n - 1) / 26);
  }
  return letters;
}

function tableLetterIndex_(ref) {
  const text = String(ref || '').trim().toUpperCase();
  if (!/^[A-Z]{1,3}$/.test(text)) return -1;
  let n = 0;
  for (let i = 0; i < text.length; i++) n = n * 26 + (text.charCodeAt(i) - 64);
  return n - 1;
}

function tableOpenApproved_(spreadsheetId, approvedSpreadsheetIds) {
  const id = String(spreadsheetId || '').trim();
  const approved = Array.isArray(approvedSpreadsheetIds)
    ? approvedSpreadsheetIds.map(function(item) { return String(item || '').trim(); })
    : [];
  if (!id || approved.indexOf(id) === -1) {
    throw new Error('Bu Sheet tam ID allowlist onayında bulunmuyor');
  }
  return SpreadsheetApp.openById(id);
}

const TABLE_ISO_DATE = /^\d{4}-\d{2}-\d{2}$/;

function tableText_(value, timeZone) {
  if (value instanceof Date) {
    return isNaN(value.getTime()) ? '' : Utilities.formatDate(value, timeZone, 'yyyy-MM-dd');
  }
  if (value === null || typeof value === 'undefined') return '';
  return String(value).trim();
}

function tableFold_(value) {
  return String(value || '').toLocaleLowerCase('tr');
}

function tableNumber_(value) {
  if (typeof value === 'number') return isFinite(value) ? value : null;
  const text = String(value === null || typeof value === 'undefined' ? '' : value).trim();
  if (!/^-?\d+([.,]\d+)?$/.test(text)) return null;
  return Number(text.replace(',', '.'));
}

function tableIsTrue_(value) {
  return value === true || TABLE_TRUE_TEXTS.indexOf(tableFold_(tableText_(value, 'UTC'))) !== -1;
}

// MailServisi semantiği: işaretsiz = false ya da boş; 'ONAY'/'RED' gibi metinler işaretsiz sayılmaz.
function tableIsFalse_(value) {
  return value === false || TABLE_FALSE_TEXTS.indexOf(tableFold_(tableText_(value, 'UTC'))) !== -1;
}

function tableCompare_(left, right) {
  const a = tableNumber_(left);
  const b = tableNumber_(right);
  if (a !== null && b !== null) return a === b ? 0 : (a < b ? -1 : 1);
  const x = tableFold_(left);
  const y = tableFold_(right);
  return x === y ? 0 : (x < y ? -1 : 1);
}

// Sekmeyi okur, başlık satırını bulur (verilmezse ilk 10 satırda istenen başlıklarla en çok
// eşleşen satır; PlanlananIzin tekniği) ve sütun referanslarını (başlık adı ya da A1 harfi) çözer.
function tableLoad_(spreadsheet, spec, refs) {
  const sheetName = String(spec.sheetName || '').trim();
  // MailServisi aynı sekmeyi 'Data_cash' ve 'Data_Cash' diye okuyor; çözücü harf ve boşluk farkını tolere eder.
  const sheet = sheetResolveTab_(spreadsheet, spec.sheetName);
  if (!sheet) throw new Error('İzinli Spreadsheet içinde sekme bulunamadı: ' + sheetName);
  const lastRow = sheet.getLastRow();
  const lastColumn = sheet.getLastColumn();
  if (lastRow * lastColumn > TABLE_MAX_CELLS) {
    throw new Error('Tablo ' + TABLE_MAX_CELLS + ' hücre sınırını aşıyor (' + lastRow + 'x' + lastColumn + ')');
  }
  const values = lastRow && lastColumn ? sheet.getRange(1, 1, lastRow, lastColumn).getValues() : [];
  const timeZone = Session.getScriptTimeZone();
  const named = (refs || []).filter(function(ref) { return ref && tableLetterIndex_(ref) === -1; });
  let headerRow = Number(spec.headerRow || 0);
  if (!headerRow) {
    let best = {row: 1, score: -1};
    for (let r = 0; r < Math.min(TABLE_HEADER_SCAN_ROWS, values.length); r++) {
      const keys = values[r].map(normalizeProcurementHeader);
      const score = named.length
        ? named.filter(function(ref) { return keys.indexOf(normalizeProcurementHeader(ref)) !== -1; }).length
        : keys.filter(Boolean).length;
      if (score > best.score) best = {row: r + 1, score: score};
    }
    headerRow = best.row;
  }
  if (!Number.isInteger(headerRow) || headerRow < 1 || (values.length && headerRow > values.length)) {
    throw new Error('Başlık satırı geçersiz');
  }
  const headers = values.length ? values[headerRow - 1].map(function(h) { return tableText_(h, timeZone); }) : [];
  const keys = headers.map(normalizeProcurementHeader);
  const index = {};
  const missing = [];
  (refs || []).forEach(function(ref) {
    if (!ref || Object.prototype.hasOwnProperty.call(index, ref)) return;
    let i = keys.indexOf(normalizeProcurementHeader(ref));
    if (i === -1) i = tableLetterIndex_(ref);
    if (i === -1 || i >= Math.max(lastColumn, 1)) missing.push(ref);
    else index[ref] = i;
  });
  if (missing.length) {
    throw new Error(
      'Sütun bulunamadı: ' + missing.join(', ') + '. Mevcut başlıklar: ' +
      headers.filter(Boolean).slice(0, 40).join(' | ')
    );
  }
  const rows = [];
  let lastDataRow = headerRow;
  for (let r = headerRow; r < values.length; r++) {
    const line = values[r];
    if (line.some(function(cell) { return cell !== '' && cell !== null; })) lastDataRow = r + 1;
    rows.push({n: r + 1, v: line});
  }
  return {
    sheet: sheet,
    sheetName: sheetName,
    gid: sheet.getSheetId ? sheet.getSheetId() : 0,
    spreadsheetId: spreadsheet.getId ? spreadsheet.getId() : '',
    headers: headers,
    headerRow: headerRow,
    index: index,
    rows: rows.filter(function(row) { return row.n <= lastDataRow; }),
    lastDataRow: lastDataRow,
    timeZone: timeZone
  };
}

function tableFilterRefs_(filters) {
  const refs = [];
  (filters || []).forEach(function(f) {
    if (f && f.column) refs.push(String(f.column));
    if (f && f.other) refs.push(String(f.other));
  });
  return refs;
}

function tableValidateFilters_(filters) {
  if (filters === undefined || filters === null) return [];
  if (!Array.isArray(filters) || filters.length > 20) throw new Error('filters en çok 20 öğeli dizi olmalı');
  const ops = ['eq', 'ne', 'in', 'contains', 'empty', 'notEmpty', 'isTrue', 'isFalse', 'gt', 'lt', 'between',
    'eqColumn', 'neColumn', 'gtColumn', 'ltColumn'];
  filters.forEach(function(f) {
    if (!f || !f.column || ops.indexOf(String(f.op)) === -1) {
      throw new Error('Filtre geçersiz; op: ' + ops.join(', '));
    }
    if (/Column$/.test(f.op) && !f.other) throw new Error(f.op + ' için other sütunu gerekli');
  });
  return filters;
}

function tableRowMatches_(table, row, filters) {
  return filters.every(function(f) {
    const raw = row.v[table.index[f.column]];
    const text = tableText_(raw, table.timeZone);
    const op = String(f.op);
    if (op === 'empty') return text === '';
    if (op === 'notEmpty') return text !== '';
    if (op === 'isTrue') return tableIsTrue_(raw);
    if (op === 'isFalse') return tableIsFalse_(raw);
    if (op === 'eq') return tableCompare_(text, tableText_(f.value, table.timeZone)) === 0;
    if (op === 'ne') return tableCompare_(text, tableText_(f.value, table.timeZone)) !== 0;
    if (op === 'in') {
      return (f.values || []).some(function(v) { return tableCompare_(text, tableText_(v, table.timeZone)) === 0; });
    }
    if (op === 'contains') return tableFold_(text).indexOf(tableFold_(f.value)) !== -1;
    // Sınır ISO tarihse yalnızca tarih hücreleri kıyaslanır; "bekleniyor" gibi metin tarih sayılmaz.
    const bound = op === 'between' ? f.from : f.value;
    if (TABLE_ISO_DATE.test(String(bound)) && !TABLE_ISO_DATE.test(text)) return false;
    if (op === 'gt') return text !== '' && tableCompare_(text, f.value) > 0;
    if (op === 'lt') return text !== '' && tableCompare_(text, f.value) < 0;
    if (op === 'between') return text !== '' && tableCompare_(text, f.from) >= 0 && tableCompare_(text, f.to) <= 0;
    // Sütun-sütun karşılaştırma: FazlaTeslimatlar gibi sayısal alanlarda boş = 0.
    const other = row.v[table.index[f.other]];
    const a = tableNumber_(raw);
    const b = tableNumber_(other);
    const cmp = a !== null || b !== null
      ? ((a || 0) === (b || 0) ? 0 : ((a || 0) < (b || 0) ? -1 : 1))
      : tableCompare_(text, tableText_(other, table.timeZone));
    if (op === 'eqColumn') return cmp === 0;
    if (op === 'neColumn') return cmp !== 0;
    if (op === 'gtColumn') return cmp > 0;
    return cmp < 0;
  });
}

function tableLink_(table, rowNumber, columnIndex) {
  return 'https://docs.google.com/spreadsheets/d/' + table.spreadsheetId + '/edit#gid=' + table.gid +
    '&range=' + tableColumnLetter_(columnIndex || 0) + rowNumber;
}

function tableClip_(value, timeZone) {
  const text = tableText_(value, timeZone);
  return typeof value === 'number' ? value : text.slice(0, TABLE_MAX_TEXT);
}

function tableLimit_(value, fallback) {
  const n = Number(value || fallback);
  if (!Number.isInteger(n) || n < 1) throw new Error('limit pozitif tam sayı olmalı');
  return Math.min(n, TABLE_MAX_ROWS_OUT);
}

// Seçilen satırlar: period/sinceRow/filtre uygulanmış veri satırları.
function tableSelectRows_(table, params, filters) {
  let period = null;
  if (params.period) {
    if (!params.dateColumn) throw new Error('period için dateColumn gerekli');
    const todayIso = Utilities.formatDate(new Date(), table.timeZone, 'yyyy-MM-dd');
    period = attendanceResolvePeriod_(params.period, todayIso);
  }
  const sinceRow = Number(params.sinceRow || 0);
  return table.rows.filter(function(row) {
    if (sinceRow && row.n <= sinceRow) return false;
    if (period) {
      const cell = row.v[table.index[params.dateColumn]];
      if (!(cell instanceof Date)) return false;
      const iso = tableText_(cell, table.timeZone);
      if (iso < period.from || iso > period.to) return false;
    }
    return tableRowMatches_(table, row, filters);
  });
}

function sheetTableDescribe(params) {
  const spreadsheet = tableOpenApproved_(params.spreadsheetId, params.approvedSpreadsheetIds);
  if (!params.sheetName) {
    return {
      tabs: spreadsheet.getSheets().map(function(sheet) {
        return {name: sheet.getName(), rows: sheet.getLastRow(), columns: sheet.getLastColumn()};
      })
    };
  }
  const table = tableLoad_(spreadsheet, params, params.expectColumns || []);
  const result = {
    sheetName: table.sheetName,
    headerRow: table.headerRow,
    lastDataRow: table.lastDataRow,
    dataRows: table.rows.length,
    gid: table.gid,
    columns: table.headers.map(function(name, i) {
      return {letter: tableColumnLetter_(i), name: name.slice(0, 100), sensitive: tableIsSensitive_(name)};
    }).filter(function(column) { return column.name; })
  };
  const importedFrom = sheetImportedFrom_(spreadsheet, sheetResolveTab_(spreadsheet, table.sheetName));
  if (importedFrom) result.importedFrom = importedFrom;
  return result;
}

function sheetTableQuery(params) {
  const spreadsheet = tableOpenApproved_(params.spreadsheetId, params.approvedSpreadsheetIds);
  const filters = tableValidateFilters_(params.filters);
  const groupBy = params.groupBy || [];
  const aggregates = params.aggregates || [];
  const select = params.select || [];
  if (!Array.isArray(groupBy) || groupBy.length > 3) throw new Error('groupBy en çok 3 sütun');
  if (!Array.isArray(aggregates) || aggregates.length > 6) throw new Error('aggregates en çok 6 öğe');
  if (!Array.isArray(select) || select.length > TABLE_MAX_SELECT) {
    throw new Error('select en çok ' + TABLE_MAX_SELECT + ' sütun');
  }
  aggregates.forEach(function(a) {
    if (!a || !a.column || ['sum', 'min', 'max', 'avg', 'count'].indexOf(String(a.fn)) === -1) {
      throw new Error('aggregate geçersiz; fn: sum|min|max|avg|count');
    }
  });
  const refs = tableFilterRefs_(filters).concat(groupBy, select,
    aggregates.map(function(a) { return a.column; }), params.dateColumn ? [params.dateColumn] : [],
    // Sıralama sütunu select'te olmak zorunda değil (model sıralamayı bırakıp kesik listeden "en son" okuyordu).
    !groupBy.length && params.sort && params.sort.by ? [String(params.sort.by)] : []);
  const table = tableLoad_(spreadsheet, params, refs);
  const matched = tableSelectRows_(table, params, filters);
  const limit = tableLimit_(params.limit, 20);

  function aggregate(rows) {
    const out = {count: rows.length};
    aggregates.forEach(function(a) {
      const nums = rows.map(function(row) { return tableNumber_(row.v[table.index[a.column]]); })
        .filter(function(n) { return n !== null; });
      const alias = a.fn + ':' + a.column;
      if (a.fn === 'count') out[alias] = nums.length;
      else if (!nums.length) out[alias] = null;
      else if (a.fn === 'sum') out[alias] = nums.reduce(function(s, n) { return s + n; }, 0);
      else if (a.fn === 'min') out[alias] = Math.min.apply(null, nums);
      else if (a.fn === 'max') out[alias] = Math.max.apply(null, nums);
      else out[alias] = nums.reduce(function(s, n) { return s + n; }, 0) / nums.length;
    });
    return out;
  }

  const result = {
    sheetName: table.sheetName,
    headerRow: table.headerRow,
    lastDataRow: table.lastDataRow,
    scannedRows: table.rows.length,
    matchedRows: matched.length,
    totals: aggregate(matched),
    truncated: false
  };
  const sortBy = params.sort && params.sort.by ? String(params.sort.by) : '';
  const ascending = params.sort && params.sort.dir === 'asc';

  if (groupBy.length) {
    groupBy.forEach(function(ref) {
      if (tableIsSensitive_(table.headers[table.index[ref]])) throw new Error('Hassas sütunla gruplama yapılamaz: ' + ref);
    });
    const buckets = {};
    matched.forEach(function(row) {
      const key = groupBy.map(function(ref) { return tableText_(row.v[table.index[ref]], table.timeZone); });
      const id = JSON.stringify(key);
      (buckets[id] = buckets[id] || {key: key, rows: []}).rows.push(row);
    });
    const metric = sortBy || 'count';
    const groups = Object.keys(buckets).map(function(id) {
      const bucket = buckets[id];
      return Object.assign({key: bucket.key.map(function(k) { return k.slice(0, TABLE_MAX_TEXT); })}, aggregate(bucket.rows));
    }).sort(function(a, b) {
      const x = Number(a[metric] || 0);
      const y = Number(b[metric] || 0);
      if (x !== y) return ascending ? x - y : y - x;
      return tableCompare_(a.key.join('|'), b.key.join('|'));
    });
    result.groupBy = groupBy;
    result.groupCount = groups.length;
    result.groups = groups.slice(0, Math.min(TABLE_MAX_GROUPS, Number(params.limit || TABLE_MAX_GROUPS)));
    result.truncated = groups.length > result.groups.length;
    return result;
  }

  const columns = (select.length ? select.map(function(ref) { return table.index[ref]; })
    : table.headers.map(function(_h, i) { return i; }).filter(function(i) { return table.headers[i]; }))
    .filter(function(i) { return !tableIsSensitive_(table.headers[i]); })
    .slice(0, TABLE_MAX_SELECT);
  let rows = matched;
  if (sortBy) {
    if (!Object.prototype.hasOwnProperty.call(table.index, sortBy)) throw new Error('sort.by select/filtre sütunlarından biri olmalı');
    rows = rows.slice().sort(function(a, b) {
      const cmp = tableCompare_(tableText_(a.v[table.index[sortBy]], table.timeZone), tableText_(b.v[table.index[sortBy]], table.timeZone));
      return ascending ? cmp : -cmp;
    });
  }
  if (params.distinct) {
    const seen = {};
    rows = rows.filter(function(row) {
      const id = JSON.stringify(columns.map(function(i) { return tableText_(row.v[i], table.timeZone); }));
      if (seen[id]) return false;
      seen[id] = true;
      return true;
    });
    result.distinctRows = rows.length;
  }
  result.columns = columns.map(function(i) { return table.headers[i].slice(0, 100); });
  result.rows = rows.slice(0, limit).map(function(row) {
    const item = {row: row.n, values: columns.map(function(i) { return tableClip_(row.v[i], table.timeZone); })};
    if (params.includeLinks) item.link = tableLink_(table, row.n, columns[0]);
    return item;
  });
  result.truncated = rows.length > result.rows.length;
  if (result.truncated && !sortBy) {
    result.hint = 'Sonuç kesildi ve sıralanmadı: satırlar sayfa sırasındadır, en son ya da en büyük değildir. ' +
      '"En son" için sort.by kullan.';
  }
  return result;
}

function tableSide_(spec, approved) {
  if (!spec || typeof spec !== 'object') throw new Error('left/right nesnesi gerekli');
  const keyColumns = spec.keyColumns || [];
  if (!Array.isArray(keyColumns) || !keyColumns.length || keyColumns.length > 4) {
    throw new Error('keyColumns 1-4 sütun olmalı');
  }
  const filters = tableValidateFilters_(spec.filters);
  const amountRefs = spec.amountColumn ? [spec.amountColumn] : [];
  const table = tableLoad_(tableOpenApproved_(spec.spreadsheetId, approved), spec,
    keyColumns.concat(tableFilterRefs_(filters), amountRefs));
  keyColumns.forEach(function(ref) {
    if (tableIsSensitive_(table.headers[table.index[ref]])) throw new Error('Hassas sütun anahtar olamaz: ' + ref);
  });
  const fold = spec.caseInsensitive !== false;
  const keys = {};
  tableSelectRows_(table, spec, filters).forEach(function(row) {
    const parts = keyColumns.map(function(ref) { return tableText_(row.v[table.index[ref]], table.timeZone); });
    if (parts.every(function(p) { return p === ''; })) return;
    const id = JSON.stringify(fold ? parts.map(tableFold_) : parts);
    if (!keys[id]) keys[id] = {key: parts, row: row.n, count: 0, sum: 0};
    keys[id].count++;
    // Kök 04 mutabakat: bölünmüş işlem tek anahtarda toplanır; işaret farkı (gider/gelir) için mutlak değer.
    if (spec.amountColumn) keys[id].sum += Math.abs(tableNumber_(row.v[table.index[spec.amountColumn]]) || 0);
  });
  return {table: table, keyColumns: keyColumns, keys: keys};
}

// HataliKasaKoduMail genellemesi: iki tablo arasında anahtar (örn. firma|kod) eşleşmesi.
function sheetTableMatch(params) {
  const mode = String(params.mode || 'left_only');
  if (['left_only', 'right_only', 'both', 'sum_diff'].indexOf(mode) === -1) {
    throw new Error('mode: left_only|right_only|both|sum_diff');
  }
  const left = tableSide_(params.left, params.approvedSpreadsheetIds);
  const right = tableSide_(params.right, params.approvedSpreadsheetIds);
  const limit = tableLimit_(params.limit, 30);
  if (mode === 'sum_diff') return tableSumDiff_(left, right, params, limit);
  const base = mode === 'right_only' ? right : left;
  const other = mode === 'right_only' ? left : right;
  const ids = Object.keys(base.keys).filter(function(id) {
    const found = Object.prototype.hasOwnProperty.call(other.keys, id);
    return mode === 'both' ? found : !found;
  });
  const linkColumn = base.table.index[base.keyColumns[base.keyColumns.length - 1]];
  return {
    mode: mode,
    leftKeys: Object.keys(left.keys).length,
    rightKeys: Object.keys(right.keys).length,
    count: ids.length,
    keyColumns: base.keyColumns,
    items: ids.slice(0, limit).map(function(id) {
      const item = base.keys[id];
      return {
        key: item.key.map(function(k) { return k.slice(0, TABLE_MAX_TEXT); }),
        row: item.row,
        occurrences: item.count,
        link: tableLink_(base.table, item.row, linkColumn)
      };
    }),
    truncated: ids.length > limit
  };
}

// Kök 04: iki taraf da aynı anahtarda varsa |tutar| toplamlarını karşılaştırır (sumTolerance üstü fark).
function tableSumDiff_(left, right, params, limit) {
  if (!params.left.amountColumn || !params.right.amountColumn) throw new Error('sum_diff için iki tarafta amountColumn gerekli');
  const tolerance = Math.max(0, Number(params.sumTolerance || 0.01));
  const items = [];
  Object.keys(left.keys).forEach(function(id) {
    if (!Object.prototype.hasOwnProperty.call(right.keys, id)) return;
    const a = left.keys[id];
    const b = right.keys[id];
    const diff = Math.round((a.sum - b.sum) * 100) / 100;
    if (Math.abs(diff) <= tolerance) return;
    items.push({
      key: a.key.map(function(k) { return k.slice(0, TABLE_MAX_TEXT); }),
      leftSum: Math.round(a.sum * 100) / 100,
      rightSum: Math.round(b.sum * 100) / 100,
      diff: diff,
      leftRows: a.count,
      rightRows: b.count,
      link: tableLink_(left.table, a.row, left.table.index[left.keyColumns[left.keyColumns.length - 1]])
    });
  });
  items.sort(function(x, y) { return Math.abs(y.diff) - Math.abs(x.diff); });
  return {
    mode: 'sum_diff',
    leftKeys: Object.keys(left.keys).length,
    rightKeys: Object.keys(right.keys).length,
    sumTolerance: tolerance,
    count: items.length,
    keyColumns: left.keyColumns,
    items: items.slice(0, limit),
    truncated: items.length > limit
  };
}

// HataliStokCikis/StokHesapLib genellemesi: birden çok kaynaktan işaretli miktar toplamı (bakiye).
function sheetTableBalance(params) {
  const sources = params.sources || [];
  if (!Array.isArray(sources) || !sources.length || sources.length > 4) throw new Error('sources 1-4 kaynak olmalı');
  const threshold = Number(params.threshold || 0);
  const direction = String(params.direction || 'below');
  if (['below', 'above'].indexOf(direction) === -1) throw new Error('direction: below|above');
  const onlyKeys = Array.isArray(params.keys) && params.keys.length
    ? params.keys.map(function(k) { return tableFold_(String(k).trim()); }) : null;
  const balances = {};
  sources.forEach(function(source) {
    const filters = tableValidateFilters_(source.filters);
    const rules = source.signRules || [];
    if (!Array.isArray(rules) || rules.length > 6) throw new Error('signRules en çok 6 kural');
    const refs = [source.keyColumn, source.qtyColumn].concat(tableFilterRefs_(filters),
      rules.map(function(rule) { return rule.column; }));
    const table = tableLoad_(tableOpenApproved_(source.spreadsheetId, params.approvedSpreadsheetIds), source, refs);
    const defaultSign = Number(source.sign || 1);
    tableSelectRows_(table, source, filters).forEach(function(row) {
      const key = tableText_(row.v[table.index[source.keyColumn]], table.timeZone);
      const qty = tableNumber_(row.v[table.index[source.qtyColumn]]);
      if (!key || !qty) return;
      if (onlyKeys && onlyKeys.indexOf(tableFold_(key)) === -1) return;
      const signs = rules.length
        ? rules.filter(function(rule) {
          return tableCompare_(tableText_(row.v[table.index[rule.column]], table.timeZone), String(rule.equals)) === 0;
        }).map(function(rule) { return Number(rule.sign); })
        : [defaultSign];
      const id = tableFold_(key);
      const item = balances[id] = balances[id] || {key: key.slice(0, TABLE_MAX_TEXT), net: 0, positive: 0, negative: 0};
      signs.forEach(function(sign) {
        const amount = sign * qty;
        item.net += amount;
        if (amount > 0) item.positive += amount; else item.negative += amount;
      });
    });
  });
  // shortcut: ±1e-4 tolerans kayan nokta gürültüsü içindir (HataliStokCikis EPSILON); birim farkı varsa eşik parametreyle verilir.
  const items = Object.keys(balances).map(function(id) { return balances[id]; }).filter(function(item) {
    return direction === 'below' ? item.net < threshold - 0.0001 : item.net > threshold + 0.0001;
  }).sort(function(a, b) { return direction === 'below' ? a.net - b.net : b.net - a.net; });
  const limit = tableLimit_(params.limit, 30);
  return {
    keysEvaluated: Object.keys(balances).length,
    direction: direction,
    threshold: threshold,
    count: items.length,
    items: items.slice(0, limit),
    truncated: items.length > limit
  };
}

// Projects kayıt defteri: proje adı, durum ve adı SSID ile biten sütunlar (diğer alanlar dönmez).
function projectsRegistryRead(params) {
  const spreadsheet = tableOpenApproved_(params.spreadsheetId, params.approvedSpreadsheetIds);
  const table = tableLoad_(spreadsheet, {sheetName: params.sheetName || 'Projects', headerRow: params.headerRow},
    ['projectName']);
  const canonical = {PROJECTNAME: 'projectName', STATUS: 'status'};
  const keep = table.headers.map(function(header, i) {
    return {header: canonical[normalizeProcurementHeader(header)] || header, i: i};
  }).filter(function(c) {
    return c.header === 'projectName' || c.header === 'status' || /SSID$/i.test(c.header);
  });
  const projects = table.rows.map(function(row) {
    const item = {};
    keep.forEach(function(c) { item[c.header] = tableText_(row.v[c.i], table.timeZone); });
    return item;
  }).filter(function(item) { return item.projectName; });
  return {columns: keep.map(function(c) { return c.header; }), projects: projects.slice(0, 200)};
}
