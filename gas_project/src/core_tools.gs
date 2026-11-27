function driveSearchFiles(params) {
  const query = String(params.query || '').trim();
  const limit = Math.max(1, Math.min(Number(params.limit || 20), 100));
  if (!query) return [];

  const result = [];
  let count = 0;
  const allowedNames = ['KASA_LBY_SHAHAT', 'PROCUREMENT_DATA'];
  const rootId = DriveApp.getRootFolder().getId();

  allowedNames.forEach(function(name) {
    if (count < limit) {
      const matches = DriveApp.getFilesByName(name);
      while (matches.hasNext() && count < limit) {
        const file = matches.next();
        if (isAllowedRootSheet(file, rootId)) {
          result.push({
            name: file.getName(),
            id: file.getId(),
            type: file.getMimeType(),
            updatedAt: file.getLastUpdated().toISOString(),
            url: file.getUrl()
          });
          count++;
        }
      }
    }
  });

  if (count >= limit) return result;

  const terms = ["title contains '" + query.replace(/'/g, "\\'") + "'"];
  terms.push("trashed=false");
  const files = DriveApp.searchFiles(terms.join(' and '));

  while (files.hasNext() && count < limit) {
    const file = files.next();
    if (allowedNames.indexOf(file.getName()) !== -1 && isAllowedRootSheet(file, rootId)) {
      continue;
    }
    result.push({ name: file.getName() });
    count++;
  }
  return result;
}

function isAllowedRootSheet(file, rootId) {
  const allowedNames = ['KASA_LBY_SHAHAT', 'PROCUREMENT_DATA'];
  if (allowedNames.indexOf(file.getName()) === -1) return false;
  if (file.getMimeType() !== 'application/vnd.google-apps.spreadsheet') return false;
  const parents = file.getParents();
  while (parents.hasNext()) {
    if (parents.next().getId() === rootId) return true;
  }
  return false;
}

function assertAllowedRootSheet(spreadsheetId) {
  const allowedNames = ['KASA_LBY_SHAHAT', 'PROCUREMENT_DATA'];
  const rootId = DriveApp.getRootFolder().getId();
  let file;
  try {
    file = DriveApp.getFileById(spreadsheetId);
  } catch (error) {
    throw new Error('Sheet found but access denied');
  }
  if (!isAllowedRootSheet(file, rootId)) {
    throw new Error('Bu Sheet izin verilen ana dizin tablolarından biri değil');
  }
  return SpreadsheetApp.openById(spreadsheetId);
}

function sheetGetMetadata(params) {
  const sheet = assertAllowedRootSheet(params.spreadsheetId);
  return sheet.getSheets().map(function(item) {
    return {
      name: item.getName(),
      rows: item.getMaxRows(),
      columns: item.getMaxColumns()
    };
  });
}

function sheetReadRange(params) {
  const sheet = assertAllowedRootSheet(params.spreadsheetId);
  const range = sheet.getSheetByName(params.sheetName).getRange(params.rangeA1);
  return range.getValues();
}

function procurementGetLatest() {
  const spreadsheet = getAllowedRootSpreadsheetByName('PROCUREMENT_DATA');
  const sheet = spreadsheet.getSheetByName('Data_Proc');
  if (!sheet) {
    throw new Error('PROCUREMENT_DATA içinde Data_Proc kaynak sekmesi bulunamadı');
  }

  const values = sheet.getDataRange().getValues();
  if (values.length < 2) {
    throw new Error('Data_Proc içinde satın alma kaydı bulunamadı');
  }

  const headers = values[0].map(normalizeProcurementHeader);
  const expectedHeaders = {
    requestNo: 'TALEP NO',
    date: 'TALEP TARİHİ',
    item: 'ENVANTER',
    unit: 'BİRİM',
    description: 'AÇIKLAMA',
    quantity: 'TALEP MİKTARI',
    status: 'TALEP DURUMU',
    supplier: 'TEDARİK EDİLEN FİRMA',
    unitPrice: 'BİRİM FİYAT',
    currency: 'PARA BİRİMİ',
    amountExcludingVat: 'TUTAR (KDV HARİÇ)',
    amountIncludingVat: 'TUTAR (KDV DAHİL)'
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

  const timeZone = Session.getScriptTimeZone();
  const today = Utilities.formatDate(new Date(), timeZone, 'yyyy-MM-dd');
  let latestDate = '';
  let latestRows = [];
  for (let index = 1; index < values.length; index++) {
    const row = values[index];
    const requestNo = row[columns.requestNo];
    const date = procurementDateToIso(row[columns.date], timeZone);
    if (!requestNo || !date) continue;

    if (date > latestDate) {
      latestDate = date;
      latestRows = [{ row: row, sheetRow: index + 1 }];
    } else if (date === latestDate) {
      latestRows.push({ row: row, sheetRow: index + 1 });
    }
  }
  if (!latestRows.length) {
    throw new Error('Data_Proc içinde geçerli tarihli satın alma kaydı bulunamadı');
  }

  return {
    sourceSheet: 'Data_Proc',
    orderingField: 'TALEP TARİHİ',
    asOfDate: today,
    latestDate: latestDate,
    isFutureDate: latestDate > today,
    records: latestRows.map(function(entry) {
      const row = entry.row;
      return {
        sheetRow: entry.sheetRow,
        requestNo: row[columns.requestNo],
        date: latestDate,
        item: row[columns.item],
        unit: row[columns.unit],
        description: row[columns.description],
        quantity: row[columns.quantity],
        status: row[columns.status],
        supplier: row[columns.supplier],
        unitPrice: row[columns.unitPrice],
        currency: row[columns.currency],
        amountExcludingVat: row[columns.amountExcludingVat],
        amountIncludingVat: row[columns.amountIncludingVat]
      };
    })
  };
}

function getAllowedRootSpreadsheetByName(name) {
  const rootId = DriveApp.getRootFolder().getId();
  const files = DriveApp.getFilesByName(name);
  let selected = null;
  while (files.hasNext()) {
    const file = files.next();
    if (!isAllowedRootSheet(file, rootId)) continue;
    if (selected) {
      throw new Error('Drive ana dizininde birden fazla ' + name + ' Sheet bulundu');
    }
    selected = file;
  }
  if (!selected) {
    throw new Error('Drive ana dizininde izinli ' + name + ' Sheet bulunamadı');
  }
  return assertAllowedRootSheet(selected.getId());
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
    const date = new Date(Date.UTC(1899, 11, 30) + Math.floor(value) * 86400000);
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
  const sheet = assertAllowedRootSheet(params.spreadsheetId);
  const range = sheet.getSheetByName(params.sheetName).getDataRange();
  const rows = range.getValues();
  return rows.map(function(row) {
    return row.map(function(value) {
      const text = value === null ? '' : String(value);
      return '"' + text.replace(/"/g, '""').replace(/\r?\n/g, ' ') + '"';
    }).join(',');
  }).join('\n');
}

function gmailSearchThreads(params) {
  const query = String(params.query || '');
  const maxResults = Math.max(1, Math.min(Number(params.maxResults || 10), 100));
  const threads = GmailApp.search(query, 0, maxResults);
  return threads.map(function(thread) {
    const messages = thread.getMessages();
    const last = messages[messages.length - 1];
    const snippet = last ? last.getPlainBody().replace(/\s+/g, ' ').trim().slice(0, 500) : '';
    return {
      subject: thread.getFirstMessageSubject(),
      from: last ? last.getFrom() : '',
      date: last ? last.getDate().toISOString() : '',
      snippet: snippet,
      messageCount: messages.length
    };
  });
}

function gmailSendEmail(params) {
  if (params.approved !== true) {
    throw new Error('Operator approval is required');
  }

  const recipients = String(params.to || '').split(',').map(function(address) {
    return address.trim();
  });
  const allowedAddress = /^[A-Z0-9.!#$%&'*+/=?^_`{|}~-]+@dafneconstruction\.com$/i;
  if (!recipients.length || recipients.some(function(address) {
    return !allowedAddress.test(address);
  })) {
    throw new Error('Only @dafneconstruction.com recipients are allowed');
  }

  const subject = String(params.subject || '').trim();
  const body = String(params.body || '');
  if (!subject || subject.length > 255 || /[\r\n]/.test(subject)) {
    throw new Error('Invalid email subject');
  }
  if (!body.trim() || body.length > 50000) {
    throw new Error('Invalid email body');
  }

  GmailApp.sendEmail(recipients.join(', '), subject, body);
  return {
    sent: true,
    to: recipients.join(', '),
    subject: subject
  };
}

