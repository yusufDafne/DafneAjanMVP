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

