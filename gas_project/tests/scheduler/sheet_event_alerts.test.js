const assert = require("node:assert/strict");
const test = require("node:test");
const {loadGasSources} = require("../helpers/load_gas_sources");

const SPREADSHEET_ID = "abcdefghijklmnopqrstuvwx1234567890";

function createContext(initialRows = [["ID", "Status"], ["old", "Done"]], initialTriggers = []) {
  const properties = new Map();
  const triggers = [...initialTriggers];
  const sentEmails = [];
  let nextTriggerId = 1;
  const rows = initialRows.map((row) => [...row]);

  const sheet = {
    getName: () => "Data",
    getSheetId: () => 10,
    getLastRow() {
      for (let index = rows.length - 1; index >= 0; index--) {
        if (rows[index].some((cell) => String(cell || "").trim())) return index + 1;
      }
      return 0;
    },
    getLastColumn() {
      return Math.max(0, ...rows.map((row) => row.length));
    },
    getRange(row, column, rowCount = 1, columnCount = 1) {
      return {
        getDisplayValues() {
          return Array.from({length: rowCount}, (_, rowOffset) =>
            Array.from({length: columnCount}, (_, columnOffset) =>
              String(rows[row - 1 + rowOffset]?.[column - 1 + columnOffset] || "")
            )
          );
        },
        getDisplayValue() {
          return String(rows[row - 1]?.[column - 1] || "");
        },
      };
    },
  };
  const spreadsheet = {
    getId: () => SPREADSHEET_ID,
    getName: () => "Approved workbook",
    getUrl: () => `https://docs.google.com/spreadsheets/d/${SPREADSHEET_ID}/edit`,
    getSheetByName: (name) => name === "Data" ? sheet : null,
  };

  const services = {
    PropertiesService: {
      getScriptProperties: () => ({
        getProperty: (key) => properties.get(key) || null,
        setProperty: (key, value) => properties.set(key, String(value)),
      }),
    },
    SpreadsheetApp: {
      openById: (id) => {
        assert.equal(id, SPREADSHEET_ID);
        return spreadsheet;
      },
    },
    ScriptApp: {
      EventType: {ON_EDIT: "ON_EDIT"},
      getProjectTriggers: () => triggers,
      newTrigger(handler) {
        const trigger = {
          id: `trigger-${nextTriggerId++}`,
          handler,
          sourceId: null,
          eventType: null,
          getUniqueId() {
            return this.id;
          },
          getHandlerFunction() {
            return this.handler;
          },
          getTriggerSourceId() {
            return this.sourceId;
          },
          getEventType() {
            return this.eventType;
          },
        };
        const builder = {
          forSpreadsheet(source) {
            trigger.sourceId = source.getId();
            return builder;
          },
          onEdit() {
            trigger.eventType = "ON_EDIT";
            return builder;
          },
          create() {
            triggers.push(trigger);
            return trigger;
          },
        };
        return builder;
      },
      deleteTrigger(trigger) {
        const index = triggers.indexOf(trigger);
        if (index >= 0) triggers.splice(index, 1);
      },
    },
    LockService: {
      getScriptLock: () => ({
        tryLock: () => true,
        releaseLock: () => {},
      }),
    },
    GmailApp: {
      sendEmail: (...args) => sentEmails.push(args),
    },
  };
  loadGasSources(services);

  return {
    context: services,
    properties,
    rows,
    sheet,
    spreadsheet,
    triggers,
    sentEmails,
  };
}

function createAlert(context, subscriptionId) {
  return context.createSheetRowAlert({
    spreadsheetId: SPREADSHEET_ID,
    approvedSpreadsheetIds: [SPREADSHEET_ID],
    sheetName: "Data",
    headerRow: 1,
    completionHeader: "Status",
    recipient: "yusufakcakaya@dafneconstruction.com",
    subscriptionId,
  });
}

function editEvent(spreadsheet, sheet, trigger, row) {
  return {
    source: spreadsheet,
    triggerUid: trigger.getUniqueId(),
    range: {
      getSheet: () => sheet,
      getRow: () => row,
      getNumRows: () => 1,
    },
  };
}

test("one spreadsheet trigger is shared and removed after the final subscription", () => {
  const {context, triggers} = createContext();

  const first = createAlert(context, "subscription-1");
  const second = createAlert(context, "subscription-2");

  assert.equal(first.triggerCreated, true);
  assert.equal(second.triggerCreated, false);
  assert.equal(triggers.length, 1);
  assert.equal(context.cancelSheetRowAlert({subscriptionId: "subscription-1"}).cancelled, true);
  assert.equal(triggers.length, 1);
  assert.equal(context.cancelSheetRowAlert({subscriptionId: "subscription-2"}).cancelled, true);
  assert.equal(triggers.length, 0);
});

test("only a completed appended row sends one metadata-only email and cleans up", () => {
  const {context, rows, sheet, spreadsheet, triggers, sentEmails} = createContext();
  createAlert(context, "subscription-once");
  const trigger = triggers[0];

  context.handleSheetRowAlertEdit(editEvent(spreadsheet, sheet, trigger, 2));
  assert.equal(sentEmails.length, 0);
  assert.equal(triggers.length, 1);

  rows.push(["new-record", ""]);
  context.handleSheetRowAlertEdit(editEvent(spreadsheet, sheet, trigger, 3));
  assert.equal(sentEmails.length, 0);
  assert.equal(triggers.length, 1);

  rows[2][1] = "Done";
  context.handleSheetRowAlertEdit(editEvent(spreadsheet, sheet, trigger, 3));
  assert.equal(sentEmails.length, 1);
  assert.match(sentEmails[0][2], /Satır: 3/);
  assert.doesNotMatch(sentEmails[0][2], /new-record/);
  assert.equal(context.listSheetRowAlerts().length, 0);
  assert.equal(triggers.length, 0);

  context.handleSheetRowAlertEdit(editEvent(spreadsheet, sheet, trigger, 3));
  assert.equal(sentEmails.length, 1);
});

test("rejects duplicate completion headers and full trigger quota", () => {
  const duplicateHeaders = createContext([["Status", "Status"], ["", ""]]);
  assert.throws(
    () => createAlert(duplicateHeaders.context, "duplicate-header"),
    /exactly one header/
  );
  assert.equal(duplicateHeaders.triggers.length, 0);

  const existingTriggers = Array.from({length: 20}, (_, index) => ({
    getHandlerFunction: () => `unrelated-${index}`,
    getTriggerSourceId: () => null,
    getEventType: () => "ON_EDIT",
  }));
  const fullQuota = createContext(
    [["ID", "Status"], ["old", "Done"]],
    existingTriggers
  );
  assert.throws(
    () => createAlert(fullQuota.context, "trigger-quota"),
    /trigger quota is full/
  );
  assert.equal(fullQuota.triggers.length, 20);
});
