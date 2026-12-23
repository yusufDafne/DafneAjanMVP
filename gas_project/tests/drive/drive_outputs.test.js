const assert = require("node:assert/strict");
const test = require("node:test");
const {loadGasSources} = require("../helpers/load_gas_sources");

function iterator(items) {
  let index = 0;
  return {
    hasNext() {
      return index < items.length;
    },
    next() {
      return items[index++];
    },
  };
}

function createHarness() {
  let nextId = 0;
  const files = new Map();
  const folders = new Map();
  const properties = new Map([["GAS_SECRET_KEY", "test-secret"]]);

  function makeFile(name, type) {
    const file = {
      id: `file-${++nextId}`,
      name,
      type,
      parent: null,
      trashed: false,
      viewers: [],
      editors: [],
      getId() {
        return this.id;
      },
      getUrl() {
        return `https://drive.test/${this.id}`;
      },
      moveTo(folder) {
        this.parent = folder;
        return this;
      },
      addViewer(email) {
        this.viewers.push(email);
      },
      addEditor(email) {
        this.editors.push(email);
      },
      setTrashed(value) {
        this.trashed = value;
      },
    };
    files.set(file.id, file);
    return file;
  }

  const root = {
    id: "root",
    children: [],
    getId() {
      return this.id;
    },
    getFoldersByName(name) {
      return iterator(this.children.filter((folder) => folder.name === name));
    },
    createFolder(name) {
      const folder = {
        id: `folder-${++nextId}`,
        name,
        trashed: false,
        getId() {
          return this.id;
        },
        getName() {
          return this.name;
        },
        getUrl() {
          return `https://drive.test/${this.id}`;
        },
        getParents() {
          return iterator([root]);
        },
        isTrashed() {
          return this.trashed;
        },
        getFoldersByName: root.getFoldersByName,
        createFolder: root.createFolder,
      };
      this.children.push(folder);
      folders.set(folder.id, folder);
      return folder;
    },
  };

  function makeSheet(name) {
    return {
      name,
      values: [],
      frozenRows: 0,
      fontWeight: "",
      setName(nextName) {
        this.name = nextName;
        return this;
      },
      setFrozenRows(rows) {
        this.frozenRows = rows;
      },
      getRange(row, column, rowCount, columnCount) {
        const sheet = this;
        return {
          setValues(values) {
            sheet.values = values;
          },
          setValue(value) {
            sheet.values = [[value]];
          },
          setFontWeight(value) {
            sheet.fontWeight = value;
          },
        };
      },
    };
  }

  const SpreadsheetApp = {
    create(name) {
      const file = makeFile(name, "spreadsheet");
      const sheets = [makeSheet("Sheet1")];
      file.sheets = sheets;
      return {
        getId: () => file.id,
        getUrl: () => file.getUrl(),
        getSheets: () => sheets,
        insertSheet(sheetName) {
          const sheet = makeSheet(sheetName);
          sheets.push(sheet);
          return sheet;
        },
      };
    },
  };

  const DocumentApp = {
    create(name) {
      const file = makeFile(name, "document");
      const body = {
        text: "",
        setText(value) {
          this.text = value;
        },
      };
      file.body = body;
      return {
        getId: () => file.id,
        getUrl: () => file.getUrl(),
        getBody: () => body,
        body,
      };
    },
  };

  const context = {
    DriveApp: {
      getRootFolder: () => root,
      getFolderById: (id) => folders.get(id),
      getFileById: (id) => files.get(id),
    },
    Drive: {
      Files: {
        list() {
          return {files: []};
        },
      },
      Drives: {
        list() {
          return {drives: []};
        },
      },
    },
    GmailApp: {
      search() {
        return [];
      },
    },
    ScriptApp: {
      AuthMode: {FULL: "FULL"},
      requireAllScopes(mode) {
        assert.equal(mode, "FULL");
      },
      getProjectTriggers() {
        return [];
      },
    },
    Session: {getEffectiveUser: () => ({getEmail: () => "nora@dafneconstruction.com"})},
    MailApp: {getRemainingDailyQuota: () => 1500},
    SpreadsheetApp,
    DocumentApp,
    PropertiesService: {
      getScriptProperties: () => ({
        getProperty: (key) => properties.get(key) || null,
        setProperty: (key, value) => properties.set(key, value),
      }),
    },
    ContentService: {
      MimeType: { JSON: "application/json" },
      createTextOutput(text) {
        return {
          text,
          setMimeType() {
            return this;
          },
        };
      },
    },
  };

  loadGasSources(context);
  return { context, files, folders, root };
}

test("analysis spreadsheet is created in the fixed folder and formula text is literal", () => {
  const { context, files, root } = createHarness();
  const result = context.createAnalysisSpreadsheet({
    title: "Procurement summary",
    shareWith: "yusufakcakaya@dafneconstruction.com",
    sheets: [{
      name: "Summary",
      headers: ["Item", "Quantity", "Raw input"],
      rows: [["Steel", 12, "=IMPORTXML(\"https://example.test\")"]],
    }],
  });

  const file = [...files.values()].find((item) => item.type === "spreadsheet");
  assert.equal(result.type, "spreadsheet");
  assert.equal(file.parent.name, "Nora - Kullanıcı Çıktıları");
  assert.deepEqual(JSON.parse(JSON.stringify(file.sheets[0].values)), [
    ["Item", "Quantity", "Raw input"],
    ["Steel", 12, "'=IMPORTXML(\"https://example.test\")"],
  ]);
  assert.equal(file.sheets[0].frozenRows, 1);
  assert.deepEqual(file.editors, ["yusufakcakaya@dafneconstruction.com"]);
  assert.deepEqual(file.viewers, []);
  assert.equal(root.children.length, 1);
});

test("formula reports evaluate only approved same-sheet formulas", () => {
  const { context, files } = createHarness();
  const result = context.createAnalysisSpreadsheet({
    title: "Formula report",
    mode: "formula",
    sheets: [{
      name: "Summary",
      headers: ["Item", "Amount", "Total"],
      rows: [
        ["A", 10, { formula: "=SUM(B2:B2)" }],
        ["B", 25, { formula: "=IF(B3>0,B3,0)" }],
      ],
    }],
  });

  const file = [...files.values()].find((item) => item.type === "spreadsheet");
  assert.equal(result.mode, "formula");
  assert.equal(result.formulaCount, 2);
  assert.deepEqual(JSON.parse(JSON.stringify(file.sheets[0].values)), [
    ["Item", "Amount", "Total"],
    ["A", 10, "=SUM(B2:B2)"],
    ["B", 25, "=IF(B3>0,B3,0)"],
  ]);
});

test("document output is plain text, placed in the output folder, and private by default", () => {
  const { context, files } = createHarness();
  const result = context.createAnalysisDocument({
    title: "Analysis",
    content: "Summary\nEvidence",
  });

  const file = [...files.values()].find((item) => item.type === "document");
  assert.equal(result.access, "owner_only");
  assert.equal(file.parent.name, "Nora - Kullanıcı Çıktıları");
  assert.equal(file.body.text, "Summary\nEvidence");
  assert.deepEqual(file.viewers, []);
});

test("invalid external sharing and oversized sheets are rejected before creating files", () => {
  const { context, files } = createHarness();
  assert.throws(
    () => context.createAnalysisDocument({
      title: "Analysis",
      content: "Text",
      shareWith: "external@example.com",
    }),
    /internal contact/,
  );
  assert.throws(
    () => context.createAnalysisSpreadsheet({
      title: "Analysis",
      sheets: [{
        name: "Summary",
        headers: ["A"],
        rows: Array(1001).fill(["value"]),
      }],
    }),
    /1000 data rows/,
  );
  assert.throws(
    () => context.createAnalysisSpreadsheet({
      title: "Analysis",
      mode: "formula",
      sheets: [{
        name: "Summary",
        headers: ["External data"],
        rows: [[{ formula: '=IMPORTRANGE("https://example.test","A1")' }]],
      }],
    }),
    /unsupported function/,
  );
  assert.equal(files.size, 0);
});

test("authorization probe creates the folder and trashes its temporary files", () => {
  const { context, files, root } = createHarness();
  const result = context.authorizeNoraCapabilities();
  assert.equal(result.authorized, true);
  assert.equal(result.temporaryFilesTrashed, true);
  assert.equal(root.children.length, 1);
  assert.equal([...files.values()].length, 2);
  assert.ok([...files.values()].every((file) => file.trashed));
  assert.deepEqual(
    JSON.parse(JSON.stringify(result.checkedCapabilities)),
    {
      projectOAuthScopes: true,
      driveFilesApi: true,
      sharedDrivesApi: true,
      gmailRead: true,
      triggerAccess: true,
      accountEmail: true,
      mailQuota: true,
      spreadsheets: true,
      documents: true,
    },
  );
});

test("authorization probe requests all manifest scopes before side effects", () => {
  const { context, root } = createHarness();
  let required = false;
  context.ScriptApp.requireAllScopes = () => {
    required = true;
    throw new Error("Missing authorization scope");
  };

  assert.throws(
    () => context.authorizeNoraCapabilities(),
    /Missing authorization scope/,
  );
  assert.equal(required, true);
  assert.equal(root.children.length, 0);
});

test("gateway routes the new document creation action", () => {
  const { context, files } = createHarness();
  [
    "ping",
    "driveSearchFiles",
    "sheetGetMetadata",
    "sheetInspectById",
    "monitorListSpreadsheets",
    "monitorGetSheetScopes",
    "monitorSheetScope",
    "sheetReadRange",
    "procurementGetLatest",
    "procurementQualitySummary",
    "sheetExportCsv",
    "gmailSearchThreads",
    "gmailSearchInbox",
    "gmailGetMessages",
    "gmailSendEmail",
    "initSystemSheets",
    "disableMasterSchedulerTrigger",
  ].forEach((name) => {
    context[name] = () => ({ stub: true });
  });

  const response = context.doPost({
    postData: {
      contents: JSON.stringify({
        version: 1,
        requestId: "document-request",
        secret: "test-secret",
        action: "drive.analysis_document.create",
        params: { title: "Gateway output", content: "Created through gateway" },
      }),
    },
  });
  const payload = JSON.parse(response.text);

  assert.equal(payload.version, 1);
  assert.equal(payload.requestId, "document-request");
  assert.equal(payload.status, "ok");
  assert.equal(payload.body.type, "document");
  assert.equal(payload.error, null);
  assert.equal([...files.values()].filter((file) => file.type === "document").length, 1);

  const sheetResponse = context.doPost({
    postData: {
      contents: JSON.stringify({
        version: 1,
        requestId: "sheet-request",
        secret: "test-secret",
        action: "sheets.inspect_by_id",
        params: {
          spreadsheetId: "shared-sheet-id",
          approvedSpreadsheetIds: ["shared-sheet-id"],
        },
      }),
    },
  });
  assert.equal(JSON.parse(sheetResponse.text).status, "ok");
  assert.deepEqual(JSON.parse(sheetResponse.text).body, {stub: true});
  assert.equal(JSON.parse(sheetResponse.text).error, null);

  const authorizationRoute = context.doPost({
    postData: {
      contents: JSON.stringify({
        version: 1,
        requestId: "authorization-request",
        secret: "test-secret",
        action: "scheduler.authorize_capabilities",
        params: {},
      }),
    },
  });
  const authorizationPayload = JSON.parse(authorizationRoute.text);
  assert.equal(authorizationPayload.status, "error");
  assert.equal(authorizationPayload.error.code, "unknown_action");
  assert.equal(authorizationPayload.error.type, "validation");
  assert.equal(authorizationPayload.body, null);
});

test("gateway rejects unversioned requests with a structured error", () => {
  const {context} = createHarness();
  const response = context.doPost({
    postData: {
      contents: JSON.stringify({
        secret: "test-secret",
        action: "system.ping",
        params: {},
      }),
    },
  });
  const payload = JSON.parse(response.text);

  assert.equal(payload.version, 1);
  assert.equal(payload.status, "error");
  assert.equal(payload.error.code, "invalid_request");
  assert.equal(payload.error.type, "validation");
  assert.equal(payload.body, null);
  assert.equal(payload.error !== null, true);
});

test("gateway wraps handler failures in the standard response envelope", () => {
  const {context} = createHarness();
  context.ping = () => {
    throw new Error("test handler failed");
  };
  const response = context.doPost({
    postData: {
      contents: JSON.stringify({
        version: 1,
        requestId: "failure-request",
        secret: "test-secret",
        action: "system.ping",
        params: {},
      }),
    },
  });
  const payload = JSON.parse(response.text);

  assert.deepEqual(Object.keys(payload).sort(), [
    "body",
    "error",
    "gasVersion",
    "requestId",
    "status",
    "version",
  ]);
  assert.deepEqual(payload, {
    version: 1,
    gasVersion: "dev",
    requestId: "failure-request",
    status: "error",
    body: null,
    error: {
      code: "action_failed",
      type: "execution",
      message: "test handler failed",
    },
  });
});
