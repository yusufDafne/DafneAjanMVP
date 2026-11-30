const SHEET_ROW_ALERTS_PROPERTY = 'SHEET_ROW_ALERT_SUBSCRIPTIONS_V1';
const SHEET_ROW_ALERT_HISTORY_PROPERTY = 'SHEET_ROW_ALERT_HISTORY_V1';
const SHEET_ROW_ALERT_HANDLER = 'handleSheetRowAlertEdit';
const MAX_SHEET_ROW_ALERTS = 50;
const MAX_SCRIPT_TRIGGERS = 20;

function createSheetRowAlert(params) {
  const input = validateSheetRowAlertParams_(params);
  const spreadsheet = assertApprovedSpreadsheet(
    input.spreadsheetId,
    input.approvedSpreadsheetIds
  );
  const sheet = spreadsheet.getSheetByName(input.sheetName);
  if (!sheet) {
    throw new Error('The requested sheet tab was not found');
  }

  const columnCount = sheet.getLastColumn();
  if (input.headerRow > sheet.getLastRow() || columnCount < 1) {
    throw new Error('The requested header row is empty');
  }
  const headers = sheet
    .getRange(input.headerRow, 1, 1, columnCount)
    .getDisplayValues()[0]
    .map(function(header) {
      return String(header || '').trim();
    });
  const matchingColumns = [];
  headers.forEach(function(header, index) {
    if (header.toLowerCase() === input.completionHeader.toLowerCase()) {
      matchingColumns.push(index + 1);
    }
  });
  if (matchingColumns.length !== 1) {
    throw new Error('The completion column must match exactly one header');
  }

  const properties = PropertiesService.getScriptProperties();
  const subscriptions = getSheetRowAlertSubscriptions_(properties);
  const existing = subscriptions.find(function(item) {
    return item.subscriptionId === input.subscriptionId;
  });
  if (existing) {
    return {
      subscriptionId: existing.subscriptionId,
      status: existing.status,
      duplicate: true,
      triggerCreated: false
    };
  }
  if (subscriptions.length >= MAX_SHEET_ROW_ALERTS) {
    throw new Error('The active sheet alert limit has been reached');
  }

  const triggers = ScriptApp.getProjectTriggers();
  let trigger = findSheetRowAlertTrigger_(triggers, spreadsheet.getId());
  let triggerCreated = false;
  if (!trigger) {
    if (triggers.length >= MAX_SCRIPT_TRIGGERS) {
      throw new Error('The Apps Script trigger quota is full');
    }
    trigger = ScriptApp.newTrigger(SHEET_ROW_ALERT_HANDLER)
      .forSpreadsheet(spreadsheet)
      .onEdit()
      .create();
    triggerCreated = true;
  }

  const triggerUid = String(trigger.getUniqueId() || '');
  if (!triggerUid) {
    if (triggerCreated) ScriptApp.deleteTrigger(trigger);
    throw new Error('Could not identify the installed sheet edit trigger');
  }
  const subscription = {
    subscriptionId: input.subscriptionId,
    spreadsheetId: spreadsheet.getId(),
    spreadsheetName: spreadsheet.getName(),
    sheetId: String(sheet.getSheetId()),
    sheetName: sheet.getName(),
    headerRow: input.headerRow,
    completionHeader: input.completionHeader,
    completionColumn: matchingColumns[0],
    baselineLastRow: Math.max(sheet.getLastRow(), input.headerRow),
    recipient: input.recipient,
    triggerUid: triggerUid,
    createdAt: new Date().toISOString(),
    status: 'ACTIVE'
  };
  subscriptions.push(subscription);
  try {
    saveSheetRowAlertSubscriptions_(properties, subscriptions);
  } catch (error) {
    if (triggerCreated) ScriptApp.deleteTrigger(trigger);
    throw error;
  }
  appendSheetRowAlertHistory_(properties, {
    subscriptionId: subscription.subscriptionId,
    spreadsheetId: subscription.spreadsheetId,
    sheetId: subscription.sheetId,
    status: 'ACTIVE',
    occurredAt: subscription.createdAt
  });

  return {
    subscriptionId: subscription.subscriptionId,
    status: subscription.status,
    duplicate: false,
    triggerCreated: triggerCreated,
    baselineLastRow: subscription.baselineLastRow
  };
}

function listSheetRowAlerts() {
  return getSheetRowAlertSubscriptions_(PropertiesService.getScriptProperties())
    .map(function(item) {
      return {
        subscriptionId: item.subscriptionId,
        spreadsheetId: item.spreadsheetId,
        sheetName: item.sheetName,
        completionHeader: item.completionHeader,
        status: item.status,
        createdAt: item.createdAt
      };
    });
}

function cancelSheetRowAlert(params) {
  const subscriptionId = String(params && params.subscriptionId || '').trim();
  if (!/^[A-Za-z0-9_-]{1,128}$/.test(subscriptionId)) {
    throw new Error('A valid subscriptionId is required');
  }

  const properties = PropertiesService.getScriptProperties();
  const subscriptions = getSheetRowAlertSubscriptions_(properties);
  const subscription = subscriptions.find(function(item) {
    return item.subscriptionId === subscriptionId;
  });
  if (!subscription) {
    return {subscriptionId: subscriptionId, cancelled: false};
  }

  saveSheetRowAlertSubscriptions_(
    properties,
    subscriptions.filter(function(item) {
      return item.subscriptionId !== subscriptionId;
    })
  );
  appendSheetRowAlertHistory_(properties, {
    subscriptionId: subscription.subscriptionId,
    spreadsheetId: subscription.spreadsheetId,
    sheetId: subscription.sheetId,
    status: 'CANCELLED',
    occurredAt: new Date().toISOString()
  });
  deleteSheetRowAlertTriggerIfUnused_(
    subscription.spreadsheetId,
    subscription.triggerUid
  );
  return {subscriptionId: subscriptionId, cancelled: true};
}

function handleSheetRowAlertEdit(event) {
  if (!event || !event.source || !event.range || !event.triggerUid) return;
  const lock = LockService.getScriptLock();
  if (!lock.tryLock(10000)) return;
  try {
    const properties = PropertiesService.getScriptProperties();
    let subscriptions = getSheetRowAlertSubscriptions_(properties);
    const spreadsheetId = event.source.getId();
    const editedSheet = event.range.getSheet();
    const sheetId = String(editedSheet.getSheetId());
    const triggerUid = String(event.triggerUid);
    const firstEditedRow = event.range.getRow();
    const lastEditedRow = firstEditedRow + event.range.getNumRows() - 1;
    const matching = subscriptions.filter(function(item) {
      return item.status === 'ACTIVE' &&
        item.spreadsheetId === spreadsheetId &&
        item.sheetId === sheetId &&
        item.triggerUid === triggerUid;
    });

    matching.forEach(function(subscription) {
      const firstNewRow = Math.max(
        firstEditedRow,
        subscription.baselineLastRow + 1,
        subscription.headerRow + 1
      );
      for (let row = firstNewRow; row <= lastEditedRow; row++) {
        const completionValue = String(
          editedSheet.getRange(row, subscription.completionColumn).getDisplayValue() || ''
        ).trim();
        if (!completionValue) continue;

        subscription.status = 'SENDING';
        subscription.matchedRow = row;
        subscriptions = replaceSheetRowAlertSubscription_(
          subscriptions,
          subscription
        );
        saveSheetRowAlertSubscriptions_(properties, subscriptions);
        try {
          GmailApp.sendEmail(
            subscription.recipient,
            'Nora: yeni tablo verisi eklendi',
            [
              'İzlediğiniz tabloya yeni bir satır eklendi.',
              'Tablo: ' + subscription.spreadsheetName,
              'Sekme: ' + subscription.sheetName,
              'Satır: ' + row,
              '',
              'Güvenlik nedeniyle satır içeriği bu bildirime eklenmedi.'
            ].join('\n')
          );
        } catch (error) {
          subscription.status = 'NEEDS_REVIEW';
          subscription.lastErrorType = error && error.name
            ? String(error.name).slice(0, 80)
            : 'DeliveryError';
          subscription.updatedAt = new Date().toISOString();
          subscriptions = replaceSheetRowAlertSubscription_(
            subscriptions,
            subscription
          );
          saveSheetRowAlertSubscriptions_(properties, subscriptions);
          appendSheetRowAlertHistory_(properties, {
            subscriptionId: subscription.subscriptionId,
            spreadsheetId: subscription.spreadsheetId,
            sheetId: subscription.sheetId,
            status: 'NEEDS_REVIEW',
            row: row,
            occurredAt: subscription.updatedAt
          });
          deleteSheetRowAlertTriggerIfUnused_(
            subscription.spreadsheetId,
            subscription.triggerUid
          );
          throw error;
        }

        subscriptions = subscriptions.filter(function(item) {
          return item.subscriptionId !== subscription.subscriptionId;
        });
        saveSheetRowAlertSubscriptions_(properties, subscriptions);
        appendSheetRowAlertHistory_(properties, {
          subscriptionId: subscription.subscriptionId,
          spreadsheetId: subscription.spreadsheetId,
          sheetId: subscription.sheetId,
          status: 'SENT',
          row: row,
          occurredAt: new Date().toISOString()
        });
        deleteSheetRowAlertTriggerIfUnused_(
          subscription.spreadsheetId,
          subscription.triggerUid
        );
        break;
      }
    });
  } finally {
    lock.releaseLock();
  }
}

function validateSheetRowAlertParams_(params) {
  const spreadsheetId = String(params && params.spreadsheetId || '').trim();
  const sheetName = String(params && params.sheetName || '').trim();
  const completionHeader = String(params && params.completionHeader || '').trim();
  const recipient = String(params && params.recipient || '').trim();
  const subscriptionId = String(params && params.subscriptionId || '').trim();
  const headerRow = Number(params && params.headerRow);
  if (!/^[A-Za-z0-9_-]{20,128}$/.test(spreadsheetId)) {
    throw new Error('A valid spreadsheetId is required');
  }
  if (!sheetName || sheetName.length > 100) {
    throw new Error('A valid sheetName is required');
  }
  if (!Number.isInteger(headerRow) || headerRow < 1 || headerRow > 100) {
    throw new Error('headerRow must be an integer between 1 and 100');
  }
  if (!completionHeader || completionHeader.length > 100) {
    throw new Error('A valid completionHeader is required');
  }
  if (!/^[A-Za-z0-9._%+-]+@dafneconstruction\.com$/i.test(recipient)) {
    throw new Error('Sheet alerts can only notify a verified internal address');
  }
  if (!/^[A-Za-z0-9_-]{1,128}$/.test(subscriptionId)) {
    throw new Error('A valid subscriptionId is required');
  }
  return {
    spreadsheetId: spreadsheetId,
    approvedSpreadsheetIds: params.approvedSpreadsheetIds,
    sheetName: sheetName,
    headerRow: headerRow,
    completionHeader: completionHeader,
    recipient: recipient,
    subscriptionId: subscriptionId
  };
}

function getSheetRowAlertSubscriptions_(properties) {
  const raw = properties.getProperty(SHEET_ROW_ALERTS_PROPERTY);
  if (!raw) return [];
  const subscriptions = JSON.parse(raw);
  if (!Array.isArray(subscriptions)) {
    throw new Error('Sheet alert registry is invalid');
  }
  return subscriptions;
}

function saveSheetRowAlertSubscriptions_(properties, subscriptions) {
  properties.setProperty(
    SHEET_ROW_ALERTS_PROPERTY,
    JSON.stringify(subscriptions)
  );
}

function appendSheetRowAlertHistory_(properties, event) {
  const raw = properties.getProperty(SHEET_ROW_ALERT_HISTORY_PROPERTY);
  const history = raw ? JSON.parse(raw) : [];
  if (!Array.isArray(history)) {
    throw new Error('Sheet alert history is invalid');
  }
  history.push(event);
  properties.setProperty(
    SHEET_ROW_ALERT_HISTORY_PROPERTY,
    JSON.stringify(history.slice(-100))
  );
}

function replaceSheetRowAlertSubscription_(subscriptions, replacement) {
  return subscriptions.map(function(item) {
    return item.subscriptionId === replacement.subscriptionId
      ? replacement
      : item;
  });
}

function findSheetRowAlertTrigger_(triggers, spreadsheetId) {
  return triggers.find(function(trigger) {
    return trigger.getHandlerFunction() === SHEET_ROW_ALERT_HANDLER &&
      trigger.getTriggerSourceId() === spreadsheetId &&
      trigger.getEventType() === ScriptApp.EventType.ON_EDIT;
  });
}

function deleteSheetRowAlertTriggerIfUnused_(spreadsheetId, triggerUid) {
  const subscriptions = getSheetRowAlertSubscriptions_(
    PropertiesService.getScriptProperties()
  );
  const hasActiveSubscription = subscriptions.some(function(item) {
    return item.spreadsheetId === spreadsheetId && item.status === 'ACTIVE';
  });
  if (hasActiveSubscription) return;

  const trigger = ScriptApp.getProjectTriggers().find(function(item) {
    return item.getHandlerFunction() === SHEET_ROW_ALERT_HANDLER &&
      item.getTriggerSourceId() === spreadsheetId &&
      String(item.getUniqueId()) === String(triggerUid);
  });
  if (trigger) ScriptApp.deleteTrigger(trigger);
}
