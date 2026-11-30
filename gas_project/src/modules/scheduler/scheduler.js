const MANAGEMENT_SHEET_PROPERTY = 'MANAGEMENT_SHEET_ID';
const SCHEDULER_TRIGGER_PROPERTY = 'MASTER_SCHEDULER_INTERVAL_MINUTES';
const MANAGEMENT_SHEET_NAME = 'KURUMSAL_AJAN_YONETIM';
const SCHEDULER_SHEET_NAME = 'AGENT_SCHEDULER';

function initSystemSheets() {
  const properties = PropertiesService.getScriptProperties();
  const storedId = properties.getProperty(MANAGEMENT_SHEET_PROPERTY);
  let spreadsheet;
  let created = false;

  if (storedId) {
    spreadsheet = SpreadsheetApp.openById(storedId);
  } else {
    spreadsheet = SpreadsheetApp.create(MANAGEMENT_SHEET_NAME);
    properties.setProperty(MANAGEMENT_SHEET_PROPERTY, spreadsheet.getId());
    created = true;
  }

  ensureSchedulerSheet_(spreadsheet);
  ensureAuditSheet_(spreadsheet);

  return {
    created: created,
    spreadsheetId: spreadsheet.getId(),
    spreadsheetUrl: spreadsheet.getUrl(),
    schedulerSheet: SCHEDULER_SHEET_NAME,
    triggerEnabled: false
  };
}

function scheduleTask(params) {
  throw new Error('GAS scheduler is retired; use the local persistent scheduler');
}

function disableMasterSchedulerTrigger() {
  const lock = LockService.getScriptLock();
  if (!lock.tryLock(10000)) {
    throw new Error('Could not acquire lock to disable scheduler trigger');
  }
  try {
    const triggers = ScriptApp.getProjectTriggers().filter(function(trigger) {
      return trigger.getHandlerFunction() === 'runMasterScheduler';
    });
    triggers.forEach(function(trigger) {
      ScriptApp.deleteTrigger(trigger);
    });
    PropertiesService.getScriptProperties().setProperty(
      'MASTER_SCHEDULER_DISABLED',
      'true'
    );
    return {
      disabled: true,
      deletedTriggerCount: triggers.length
    };
  } finally {
    lock.releaseLock();
  }
}

function ensureSchedulerSheet_(spreadsheet) {
  const headers = [
    'TarihSaat',
    'GorevTipi',
    'ParametreJSON',
    'Durum',
    'Sonuc',
    'IslemBaslangic'
  ];
  let scheduler = spreadsheet.getSheetByName(SCHEDULER_SHEET_NAME);
  if (!scheduler) {
    const sheets = spreadsheet.getSheets();
    if (
      sheets.length === 1 &&
      sheets[0].getName() === 'Sheet1' &&
      sheets[0].getLastRow() === 0
    ) {
      scheduler = sheets[0];
      scheduler.setName(SCHEDULER_SHEET_NAME);
    } else {
      scheduler = spreadsheet.insertSheet(SCHEDULER_SHEET_NAME);
    }
  }

  if (scheduler.getLastRow() === 0) {
    scheduler.getRange(1, 1, 1, headers.length).setValues([headers]);
    return;
  }

  const existingHeaders = scheduler.getRange(1, 1, 1, headers.length).getValues()[0];
  if (existingHeaders[0] !== headers[0]) {
    throw new Error('AGENT_SCHEDULER has an unexpected header row');
  }
  for (let index = 1; index < headers.length; index++) {
    if (!existingHeaders[index]) {
      scheduler.getRange(1, index + 1).setValue(headers[index]);
    } else if (existingHeaders[index] !== headers[index]) {
      throw new Error('AGENT_SCHEDULER has an unexpected header row');
    }
  }
}

function ensureAuditSheet_(spreadsheet) {
  let audit = spreadsheet.getSheetByName('AGENT_AUDIT_LOG');
  if (!audit) {
    audit = spreadsheet.insertSheet('AGENT_AUDIT_LOG');
  }
  if (audit.getLastRow() === 0) {
    audit.appendRow(['TarihSaat', 'Olay', 'GorevSatiri', 'Durum', 'Detay']);
  }
}

