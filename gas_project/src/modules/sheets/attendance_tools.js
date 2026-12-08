// Puantaj/mesai matrisi için deterministik, salt-okuma sorgular. Modele ham satır verilmez: sayıyı
// burada hesaplarız. Kullanıcı Sheet'ine yazma yok. Kişi için yalnızca DFN ve ad-soyad döner;
// T.C., sigorta tarihi vb. statik alanlar sonuca girmez. Sekme adı yalnızca ATTENDANCE_MEASURES'ta.
const ATTENDANCE_MEASURES = {
  overtime_hours: { sheetName: 'Mesai_Puantaj' },
  attendance_days: { sheetName: 'IdariKadro' }
};
const ATTENDANCE_FILTER_HEADERS = ['AKTIF', 'FIRMA', 'GOREV', 'UYRUK', 'PROJE', 'KADRO', 'POZISYON'];
const ATTENDANCE_MAX_LIMIT = 50;
const ATTENDANCE_MAX_LIST = 30;

function attendanceKey_(value) {
  return normalizeProcurementHeader(value);
}

function attendanceIsoAdd_(iso, days) {
  const parts = iso.split('-').map(Number);
  const date = new Date(Date.UTC(parts[0], parts[1] - 1, parts[2] + days));
  return Utilities.formatDate(date, 'UTC', 'yyyy-MM-dd');
}

function attendanceMonthRange_(year, month) {
  const first = Utilities.formatDate(new Date(Date.UTC(year, month - 1, 1)), 'UTC', 'yyyy-MM-dd');
  const last = Utilities.formatDate(new Date(Date.UTC(year, month, 0)), 'UTC', 'yyyy-MM-dd');
  return { from: first, to: last };
}

// period: today | yesterday | this_month | last_month | month:YYYY-MM | last_n_days:N | range:A..B
function attendanceResolvePeriod_(period, todayIso) {
  const text = String(period || '').trim();
  const year = Number(todayIso.slice(0, 4));
  const month = Number(todayIso.slice(5, 7));
  if (text === 'today') return { from: todayIso, to: todayIso };
  if (text === 'yesterday') {
    const day = attendanceIsoAdd_(todayIso, -1);
    return { from: day, to: day };
  }
  if (text === 'this_month') return attendanceMonthRange_(year, month);
  if (text === 'last_month') {
    return month === 1 ? attendanceMonthRange_(year - 1, 12) : attendanceMonthRange_(year, month - 1);
  }
  let match = text.match(/^month:(\d{4})-(\d{2})$/);
  if (match && Number(match[2]) >= 1 && Number(match[2]) <= 12) {
    return attendanceMonthRange_(Number(match[1]), Number(match[2]));
  }
  match = text.match(/^last_n_days:(\d{1,3})$/);
  if (match && Number(match[1]) >= 1) {
    return { from: attendanceIsoAdd_(todayIso, 1 - Number(match[1])), to: todayIso };
  }
  match = text.match(/^range:(\d{4}-\d{2}-\d{2})\.\.(\d{4}-\d{2}-\d{2})$/);
  if (match && match[1] <= match[2]) return { from: match[1], to: match[2] };
  throw new Error('Dönem geçersiz: ' + text);
}

function attendanceMeasure_(params) {
  const measure = ATTENDANCE_MEASURES[String(params.measure || '')];
  if (!measure) throw new Error('measure geçersiz: overtime_hours veya attendance_days');
  return measure;
}

// Sekmeyi açar, başlıktan statik/tarih sütunlarını ve tüm veriyi tek seferde çıkarır.
function attendanceLoad_(params) {
  const measure = attendanceMeasure_(params);
  const tab = analysisOpenTab_(Object.assign({}, params, {
    sheetName: measure.sheetName, headerRow: 1, dataStartRow: 2
  }));
  const headers = tab.lastColumn ? tab.sheet.getRange(1, 1, 1, tab.lastColumn).getValues()[0] : [];
  const dates = headers.map(function(value) { return analysisHeaderDate_(value, tab.timeZone); });
  let start = -1;
  let end = -1;
  let runStart = -1;
  for (let i = 0; i <= dates.length; i++) {
    if (i < dates.length && dates[i]) {
      if (runStart < 0) runStart = i;
      continue;
    }
    if (runStart >= 0 && i - runStart > end - start + 1) {
      start = runStart;
      end = i - 1;
    }
    runStart = -1;
  }
  if (start < 1 || end - start + 1 < ANALYSIS_MIN_SERIES) {
    throw new Error('Başlıklarda ardışık tarih sütunları bulunamadı');
  }
  analysisAssertCells_(tab.rowCount, end + 1);
  const grid = tab.rowCount ? tab.sheet.getRange(2, 1, tab.rowCount, end + 1).getValues() : [];

  const columnOf = {};
  headers.slice(0, start).forEach(function(header, index) {
    const key = attendanceKey_(header);
    if (key && !(key in columnOf)) columnOf[key] = index;
  });
  if (!('ISIMSOYISIM' in columnOf)) throw new Error('İSİM SOYİSİM sütunu bulunamadı');
  const people = [];
  grid.forEach(function(row) {
    const name = String(row[columnOf.ISIMSOYISIM] || '').trim();
    if (!name) return;
    people.push({
      name: name,
      dfn: 'DFN' in columnOf ? String(row[columnOf.DFN] || '').trim() : '',
      row: row
    });
  });
  const today = Utilities.formatDate(new Date(), tab.timeZone, 'yyyy-MM-dd');
  let dataThrough = null;
  for (let c = end; c >= start && !dataThrough; c--) {
    if (people.some(function(p) { return analysisKind_(p.row[c], tab.timeZone) !== 'empty'; })) {
      dataThrough = dates[c];
    }
  }
  return {
    measure: String(params.measure),
    sheetName: measure.sheetName,
    headers: headers,
    columnOf: columnOf,
    dates: dates,
    start: start,
    end: end,
    people: people,
    today: today,
    dataThroughDate: dataThrough,
    timeZone: tab.timeZone
  };
}

function attendanceCodes_(params) {
  return Array.isArray(params.codes)
    ? params.codes.map(function(code) { return String(code).trim(); }).filter(Boolean).slice(0, 10)
    : [];
}

// Kişi satırından [{date, value}] üretir. codes verilirse eşleşen metin hücresi 1 sayılır, aksi halde sayı.
function attendanceDayValues_(data, person, range, codes) {
  const values = [];
  let ignoredText = 0;
  for (let c = data.start; c <= data.end; c++) {
    const date = data.dates[c];
    if (!date || date < range.from || date > range.to) continue;
    const cell = person.row[c];
    if (codes.length) {
      if (typeof cell === 'string' && codes.indexOf(cell.trim()) >= 0) values.push({ date: date, value: 1 });
    } else if (typeof cell === 'number' && isFinite(cell)) {
      values.push({ date: date, value: cell });
    } else if (analysisKind_(cell, data.timeZone) === 'text') {
      ignoredText++;
    }
  }
  return { values: values, ignoredText: ignoredText };
}

function attendanceFilterColumns_(data, filters) {
  const active = [];
  Object.keys(filters || {}).forEach(function(header) {
    const key = attendanceKey_(header);
    if (ATTENDANCE_FILTER_HEADERS.indexOf(key) < 0 || !(key in data.columnOf)) {
      throw new Error('Filtre başlığı geçersiz: ' + header);
    }
    const allowed = [].concat(filters[header]).map(function(item) { return attendanceKey_(item); });
    active.push({ header: header, column: data.columnOf[key], allowed: allowed });
  });
  return active;
}

function attendancePeople_(data, active) {
  return data.people.filter(function(person) {
    return active.every(function(filter) {
      return filter.allowed.indexOf(attendanceKey_(person.row[filter.column])) >= 0;
    });
  });
}

function attendancePeriodInfo_(data, params) {
  const range = attendanceResolvePeriod_(params.period, data.today);
  const warnings = [];
  if (data.dataThroughDate && range.to > data.dataThroughDate) {
    warnings.push('Dönemin sonu son dolu günden (' + data.dataThroughDate + ') sonra; yalnızca dolu günler sayıldı.');
  }
  if (!data.dataThroughDate || range.from > data.dataThroughDate) {
    warnings.push('Bu dönemde dolu gün yok.');
  }
  return { range: range, warnings: warnings };
}

function sheetAttendanceAggregate(params) {
  const data = attendanceLoad_(params);
  const info = attendancePeriodInfo_(data, params);
  const codes = attendanceCodes_(params);
  const active = attendanceFilterColumns_(data, params.filters);
  const people = attendancePeople_(data, active);
  const groupBy = String(params.groupBy || 'none');
  const groupKey = attendanceKey_(groupBy);
  const byColumn = groupKey in data.columnOf && ATTENDANCE_FILTER_HEADERS.indexOf(groupKey) >= 0;
  if (['none', 'person', 'day', 'month'].indexOf(groupBy) < 0 && !byColumn) {
    throw new Error('groupBy geçersiz: ' + groupBy);
  }
  const metric = String(params.metric || 'sum');
  if (['sum', 'cells'].indexOf(metric) < 0) throw new Error('metric geçersiz: sum veya cells');
  const limit = Math.min(Math.max(Number(params.limit || 10), 1), ATTENDANCE_MAX_LIMIT);

  const groups = {};
  const totals = { sum: 0, cells: 0, people: 0 };
  let ignoredText = 0;
  people.forEach(function(person) {
    const result = attendanceDayValues_(data, person, info.range, codes);
    ignoredText += result.ignoredText;
    if (!result.values.length) return;
    totals.people++;
    result.values.forEach(function(item) {
      let key = 'Toplam';
      if (groupBy === 'person') key = person.dfn + '|' + person.name;
      else if (groupBy === 'day') key = item.date;
      else if (groupBy === 'month') key = item.date.slice(0, 7);
      else if (byColumn) key = String(person.row[data.columnOf[groupKey]] || '').trim() || '(boş)';
      const group = groups[key] || (groups[key] = { key: key, sum: 0, cells: 0, dfn: person.dfn, name: person.name });
      group.sum += item.value;
      group.cells++;
      totals.sum += item.value;
      totals.cells++;
    });
  });

  const field = metric === 'cells' ? 'cells' : 'sum';
  // Gün/ay kırılımı order verilmedikçe tarih sırasındadır; diğerleri değere göre azalan.
  const timeOrder = (groupBy === 'day' || groupBy === 'month') && !params.order;
  const direction = String(params.order || 'desc') === 'asc' ? 1 : -1;
  const list = Object.keys(groups).map(function(key) { return groups[key]; });
  list.sort(function(a, b) {
    if (timeOrder) return a.key < b.key ? -1 : 1;
    return direction * (a[field] - b[field]) || (a.key < b.key ? -1 : 1);
  });
  const top = list.length ? list[0][field] : null;
  const rows = list.slice(0, limit).map(function(group) {
    const row = { key: group.key, sum: group.sum, cells: group.cells };
    if (groupBy === 'person') {
      row.key = group.name;
      row.dfn = group.dfn;
    }
    return row;
  });
  return {
    measure: data.measure,
    sheetName: data.sheetName,
    period: params.period,
    periodResolved: { from: info.range.from, to: info.range.to, dataThroughDate: data.dataThroughDate, asOfDate: data.today },
    filtersApplied: params.filters || {},
    codes: codes,
    groupBy: groupBy,
    metric: metric,
    totals: totals,
    groupCount: list.length,
    topTieCount: top === null ? 0 : list.filter(function(group) { return group[field] === top; }).length,
    rows: rows,
    ignoredTextCells: ignoredText,
    warnings: info.warnings
  };
}

function sheetAttendancePerson(params) {
  const data = attendanceLoad_(params);
  const info = attendancePeriodInfo_(data, params);
  const codes = attendanceCodes_(params);
  const query = attendanceKey_(params.person);
  if (!query) throw new Error('person boş');
  let matches = data.people.filter(function(p) {
    return attendanceKey_(p.dfn) === query || attendanceKey_(p.name) === query;
  });
  let matchedBy = 'exact';
  if (!matches.length) {
    matches = data.people.filter(function(p) { return attendanceKey_(p.name).indexOf(query) >= 0; });
    matchedBy = 'contains';
  }
  const base = {
    measure: data.measure,
    sheetName: data.sheetName,
    codes: codes,
    periodResolved: { from: info.range.from, to: info.range.to, dataThroughDate: data.dataThroughDate, asOfDate: data.today },
    warnings: info.warnings
  };
  if (matches.length !== 1) {
    return Object.assign(base, {
      status: matches.length ? 'ambiguous' : 'not_found',
      candidates: matches.slice(0, ATTENDANCE_MAX_LIST).map(function(p) { return { name: p.name, dfn: p.dfn }; })
    });
  }
  const result = attendanceDayValues_(data, matches[0], info.range, codes);
  let sum = 0;
  result.values.forEach(function(item) { sum += item.value; });
  return Object.assign(base, {
    status: 'ok',
    matchedBy: matchedBy,
    person: { name: matches[0].name, dfn: matches[0].dfn },
    totals: { sum: sum, cells: result.values.length },
    days: result.values,
    ignoredTextCells: result.ignoredText
  });
}

function sheetAttendanceDescribe(params) {
  const measures = params.measure ? [String(params.measure)] : Object.keys(ATTENDANCE_MEASURES);
  return {
    measures: measures.map(function(measure) {
      const data = attendanceLoad_(Object.assign({}, params, { measure: measure }));
      const filters = {};
      ATTENDANCE_FILTER_HEADERS.forEach(function(key) {
        if (!(key in data.columnOf)) return;
        const counts = {};
        data.people.forEach(function(p) {
          const value = String(p.row[data.columnOf[key]] || '').trim() || '(boş)';
          counts[value] = (counts[value] || 0) + 1;
        });
        filters[String(data.headers[data.columnOf[key]]).trim()] = Object.keys(counts)
          .sort(function(a, b) { return counts[b] - counts[a] || (a < b ? -1 : 1); })
          .slice(0, ATTENDANCE_MAX_LIST)
          .map(function(value) { return { value: value, count: counts[value] }; });
      });
      const codes = {};
      data.people.forEach(function(p) {
        for (let c = data.start; c <= data.end; c++) {
          if (analysisKind_(p.row[c], data.timeZone) === 'text') analysisCountCode_(codes, p.row[c]);
        }
      });
      return {
        measure: measure,
        sheetName: data.sheetName,
        people: data.people.length,
        firstDate: data.dates[data.start],
        lastDate: data.dates[data.end],
        dataThroughDate: data.dataThroughDate,
        asOfDate: data.today,
        filters: filters,
        codes: analysisTopCodes_(codes, ANALYSIS_CODE_LENGTH)
      };
    })
  };
}
