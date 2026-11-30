function driveSearchFiles(params) {
  const query = String(params.query || '').trim();
  const limit = Math.max(1, Math.min(Number(params.limit || 20), 100));
  if (!query) return [];

  const result = [];
  let count = 0;
  const allowedNames = ['KASA_LBY_SHAHAT', 'PROCUREMENT_DATA'];

  allowedNames.forEach(function(name) {
    if (count < limit) {
      const file = getUniqueAllowedRootSheet(name);
      if (file) {
        result.push({
          name: file.getName(),
          id: file.getId(),
          type: 'application/vnd.google-apps.spreadsheet',
          updatedAt: file.getLastUpdated().toISOString(),
          url: file.getUrl()
        });
        count++;
      }
    }
  });

  if (count >= limit) return result;

  const terms = ["title contains '" + query.replace(/'/g, "\\'") + "'"];
  terms.push("trashed=false");
  const files = DriveApp.searchFiles(terms.join(' and '));

  while (files.hasNext() && count < limit) {
    const file = files.next();
    const name = file.getName();
    if (allowedNames.indexOf(name) !== -1) continue;
    result.push({ name: name });
    count++;
  }
  return result;
}

function findAllowedRootSheets(name) {
  const allowedNames = ['KASA_LBY_SHAHAT', 'PROCUREMENT_DATA'];
  if (allowedNames.indexOf(name) === -1) {
    throw new Error('Sheet name is outside the approved monitoring scope');
  }
  const rootId = DriveApp.getRootFolder().getId();
  const query = "title = '" + name.replace(/'/g, "\\'") +
    "' and '" + rootId + "' in parents and " +
    "mimeType = 'application/vnd.google-apps.spreadsheet' and trashed = false";
  return DriveApp.searchFiles(query);
}

function getUniqueAllowedRootSheet(name) {
  const files = findAllowedRootSheets(name);
  let selected = null;
  while (files.hasNext()) {
    const file = files.next();
    if (file.getName() !== name) continue;
    if (selected) {
      throw new Error('Drive ana dizininde birden fazla ' + name + ' Sheet bulundu');
    }
    selected = file;
  }
  return selected;
}

function assertAllowedRootSheet(spreadsheetId, approvedSpreadsheetIds) {
  const requestedId = String(spreadsheetId || '').trim();
  // The local service sends one ID only after checking its admin registry.
  if (
    requestedId &&
    Array.isArray(approvedSpreadsheetIds) &&
    approvedSpreadsheetIds.length === 1 &&
    String(approvedSpreadsheetIds[0] || '').trim() === requestedId
  ) {
    return SpreadsheetApp.openById(requestedId);
  }

  const allowedNames = ['KASA_LBY_SHAHAT', 'PROCUREMENT_DATA'];
  for (let i = 0; i < allowedNames.length; i++) {
    const file = getUniqueAllowedRootSheet(allowedNames[i]);
    if (file && file.getId() === requestedId) {
      return SpreadsheetApp.openById(file.getId());
    }
  }
  throw new Error('Bu Sheet izin verilen ana dizin tablolarından biri değil');
}

function sheetGetMetadata(params) {
  const sheet = assertAllowedRootSheet(
    params.spreadsheetId,
    params.approvedSpreadsheetIds
  );
  return sheet.getSheets().map(function(item) {
    return {
      name: item.getName(),
      rows: item.getMaxRows(),
      columns: item.getMaxColumns()
    };
  });
}

function monitorListSpreadsheets() {
  const spreadsheets = [];
  ['KASA_LBY_SHAHAT', 'PROCUREMENT_DATA'].forEach(function(name) {
    const file = getUniqueAllowedRootSheet(name);
    if (file) {
      spreadsheets.push({
        spreadsheetId: file.getId(),
        name: file.getName(),
        modifiedAt: file.getLastUpdated().toISOString(),
        approvedRootSource: true
      });
    }
  });
  return spreadsheets;
}

function monitorListFileNames() {
  const files = DriveApp.searchFiles('trashed=false');
  const names = [];
  while (files.hasNext()) {
    names.push(files.next().getName());
  }
  return names;
}

function monitorGetSheetScopes(params) {
  const file = getMonitorSpreadsheetFile_(params.spreadsheetId);
  const spreadsheet = SpreadsheetApp.openById(file.getId());
  return {
    spreadsheetId: file.getId(),
    spreadsheetName: file.getName(),
    modifiedAt: file.getLastUpdated().toISOString(),
    approvedRootSource: true,
    sheets: spreadsheet.getSheets().map(function(sheet) {
      return {
        sheetId: String(sheet.getSheetId()),
        name: sheet.getName(),
        rowCount: sheet.getLastRow(),
        columnCount: sheet.getLastColumn()
      };
    })
  };
}

function monitorSheetScope(params) {
  const file = getMonitorSpreadsheetFile_(params.spreadsheetId);
  const spreadsheet = SpreadsheetApp.openById(file.getId());
  const requestedSheetId = Number(params.sheetId);
  if (!Number.isInteger(requestedSheetId)) {
    throw new Error('Invalid sheetId');
  }
  const sheet = spreadsheet.getSheets().filter(function(item) {
    return item.getSheetId() === requestedSheetId;
  })[0];
  if (!sheet) {
    throw new Error('Sheet scope not found');
  }

  const columnCount = sheet.getLastColumn();
  const result = {
    spreadsheetId: file.getId(),
    spreadsheetName: file.getName(),
    sheetId: String(sheet.getSheetId()),
    sheetName: sheet.getName(),
    rowCount: sheet.getLastRow(),
    columnCount: columnCount,
    modifiedAt: file.getLastUpdated().toISOString()
  };
  if (params.includeHeaders === true) {
    result.headers = columnCount > 0
      ? sheet.getRange(1, 1, 1, columnCount).getDisplayValues()[0]
      : [];
  }
  return result;
}

function getMonitorSpreadsheetFile_(spreadsheetId) {
  if (!spreadsheetId) {
    throw new Error('spreadsheetId is required');
  }
  const allowedNames = ['KASA_LBY_SHAHAT', 'PROCUREMENT_DATA'];
  for (let i = 0; i < allowedNames.length; i++) {
    const file = getUniqueAllowedRootSheet(allowedNames[i]);
    if (file && file.getId() === String(spreadsheetId)) return file;
  }
  throw new Error('Spreadsheet is outside the monitoring scope');
}

function sheetReadRange(params) {
  const sheet = assertAllowedRootSheet(
    params.spreadsheetId,
    params.approvedSpreadsheetIds
  );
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
    throw new Error('Data_Proc içinde desteklenen tarih kolonu bulunamadı');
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
    sourceSheet: 'Data_Proc',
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

function procurementQualitySummary() {
  const latest = procurementGetLatest();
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

function getAllowedRootSpreadsheetByName(name) {
  const selected = getUniqueAllowedRootSheet(name);
  if (!selected) {
    throw new Error('Drive ana dizininde izinli ' + name + ' Sheet bulunamadı');
  }
  return SpreadsheetApp.openById(selected.getId());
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

function gmailSearchInbox(params) {
  const maxResults = Math.max(1, Math.min(Number(params.maxResults || 10), 20));
  const threads = GmailApp.search('is:unread -in:trash', 0, maxResults);
  const messages = [];
  for (let i = 0; i < threads.length && messages.length < maxResults; i++) {
    const threadMessages = threads[i].getMessages();
    for (let j = 0; j < threadMessages.length && messages.length < maxResults; j++) {
      const message = threadMessages[j];
      if (!message.isUnread()) continue;
      messages.push({
        messageId: message.getId(),
        subject: String(message.getSubject() || '').slice(0, 255),
        from: String(message.getFrom() || '').slice(0, 320),
        date: message.getDate().toISOString()
      });
    }
  }
  return messages;
}

function gmailGetMessages(params) {
  const messageIds = params.messageIds;
  if (!Array.isArray(messageIds) || messageIds.length > 3) {
    throw new Error('At most three Gmail message ids are allowed');
  }
  const allowedAddress = /^[A-Z0-9.!#$%&'*+/=?^_`{|}~-]+@dafneconstruction\.com$/i;
  return messageIds.map(function(id) {
    const messageId = String(id || '').trim();
    if (!messageId || messageId.length > 200) {
      throw new Error('Invalid Gmail message id');
    }
    const message = GmailApp.getMessageById(messageId);
    if (!message) {
      throw new Error('Gmail message not found');
    }
    const sender = String(message.getFrom() || '').slice(0, 320);
    const senderEmail = extractEmailAddress_(sender);
    return {
      messageId: messageId,
      from: sender,
      subject: String(message.getSubject() || '').slice(0, 255),
      date: message.getDate().toISOString(),
      body: allowedAddress.test(senderEmail)
        ? String(message.getPlainBody() || '').slice(0, 6000)
        : ''
    };
  });
}

function extractEmailAddress_(value) {
  const match = String(value || '').match(
    /[A-Z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Z0-9.-]+\.[A-Z]{2,}/i
  );
  return match ? match[0].toLowerCase() : '';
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

  const options = {};
  if (params.senderName !== undefined) {
    const senderName = String(params.senderName || '').trim();
    if (!senderName || senderName.length > 80 || /[\r\n]/.test(senderName)) {
      throw new Error('Invalid sender name');
    }
    options.name = senderName;
  }
  if (params.htmlBody !== undefined) {
    const htmlBody = String(params.htmlBody || '');
    if (!htmlBody.trim() || htmlBody.length > 120000) {
      throw new Error('Invalid HTML email body');
    }
    options.htmlBody = htmlBody;
  }
  if (params.inlineImageBase64 !== undefined) {
    const imageBytes = Utilities.base64Decode(String(params.inlineImageBase64));
    options.inlineImages = {
      agentAvatar: Utilities.newBlob(imageBytes, 'image/png', 'agent-avatar.png')
    };
  }

  const replyToMessageId = String(params.replyToMessageId || '').trim();
  if (replyToMessageId) {
    if (replyToMessageId.length > 200 || recipients.length !== 1) {
      throw new Error('Invalid Gmail reply target');
    }
    const message = GmailApp.getMessageById(replyToMessageId);
    if (!message) {
      throw new Error('Gmail message not found');
    }
    const senderEmail = extractEmailAddress_(message.getFrom());
    if (
      !allowedAddress.test(senderEmail) ||
      senderEmail.toLowerCase() !== recipients[0].toLowerCase()
    ) {
      throw new Error('Reply target does not match an allowed internal sender');
    }
    message.reply(body, options);
  } else {
    GmailApp.sendEmail(recipients.join(', '), subject, body, options);
  }
  return {
    sent: true,
    to: recipients.join(', '),
    subject: subject,
    replyToMessageId: replyToMessageId || null
  };
}

