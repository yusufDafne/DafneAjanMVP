var GAS_LAST_RESULT_ = {status: '', code: ''};

function doPost(e) {
  const started = Date.now();
  const context = {requestId: '', action: ''};
  GAS_LAST_RESULT_ = {status: '', code: ''};
  try {
    return handleGatewayPost_(e, context);
  } finally {
    if (context.action !== 'system.logs.read') {
      writeGasLog_({
        requestId: context.requestId,
        action: context.action,
        status: GAS_LAST_RESULT_.status || 'error',
        errorCode: GAS_LAST_RESULT_.code,
        durationMs: Date.now() - started
      });
    }
  }
}

// Aksiyon tablosu: system.capabilities ve sözleşme testi aynı tabloyu okur.
function gatewayHandlers_() {
  return {
    'system.ping': ping,
    'system.health': systemHealth,
    'system.capabilities': systemCapabilities,
    'system.logs.read': readGasLogs,
    'drive.search_files': driveSearchFiles,
    'drive.shared_drives.list': driveListSharedDrives,
    'drive.inventory.page': driveInventoryPage,
    'sheets.metadata': sheetGetMetadata,
    'sheets.profile_batch': sheetProfileBatch,
    'sheets.inspect_by_id': sheetInspectById,
    'sheets.access_check': sheetAccessCheck,
    'monitor.spreadsheets.list': monitorListSpreadsheets,
    'monitor.sheet_scopes.list': monitorGetSheetScopes,
    'monitor.sheet_scope.get': monitorSheetScope,
    'sheets.read_range': sheetReadRange,
    'sheets.date_summary': sheetGetDateSummary,
    'sheets.matrix_summary': sheetMatrixSummary,
    'sheets.long_table_summary': sheetLongTableSummary,
    'sheets.attendance.describe': sheetAttendanceDescribe,
    'sheets.attendance.aggregate': sheetAttendanceAggregate,
    'sheets.attendance.person': sheetAttendancePerson,
    'sheets.procurement.latest': procurementGetLatest,
    'sheets.table.describe': sheetTableDescribe,
    'sheets.table.query': sheetTableQuery,
    'sheets.table.match': sheetTableMatch,
    'sheets.table.balance': sheetTableBalance,
    'sheets.table.key_overlap': sheetTableKeyOverlap,
    'sheets.formula_ratio': sheetFormulaRatio,
    'drive.shared_files.list': driveSharedFilesList,
    'docs.read_text': docsReadText,
    'projects.registry.read': projectsRegistryRead,
    'sheets.procurement.quality_summary': procurementQualitySummary,
    'sheets.export_csv': sheetExportCsv,
    'drive.analysis_spreadsheet.create': createAnalysisSpreadsheet,
    'drive.analysis_document.create': createAnalysisDocument,
    'gmail.threads.search': gmailSearchThreads,
    'gmail.inbox.search': gmailSearchInbox,
    'gmail.messages.get': gmailGetMessages,
    'gmail.email.send': gmailSendEmail,
    'gmail.messages.forward': gmailForwardMessage,
    'scheduler.system_sheets.initialize': initSystemSheets,
    'scheduler.master.disable': disableMasterSchedulerTrigger,
    'scheduler.sheet_alert.create': createSheetRowAlert,
    'scheduler.sheet_alert.list': listSheetRowAlerts,
    'scheduler.sheet_alert.cancel': cancelSheetRowAlert
  };
}

function handleGatewayPost_(e, context) {
  let requestId = '';
  try {
    const body = JSON.parse(e.postData.contents);
    requestId = String(body.requestId || '');
    context.requestId = requestId;
    context.action = String(body.action || '');
    if (body.version !== 1 || !/^[A-Za-z0-9_-]{1,128}$/.test(requestId)) {
      return gatewayResponse(requestId, null, {
        code: 'invalid_request',
        type: 'validation',
        message: 'A version 1 requestId is required'
      });
    }


    const properties = PropertiesService.getScriptProperties();
    // Log reads accept only the dedicated read-only key, never the main key.
    const secret = context.action === 'system.logs.read'
      ? properties.getProperty('GAS_LOG_SECRET_KEY')
      : properties.getProperty('GAS_SECRET_KEY');
    if (!secret || body.secret !== secret) {
      return gatewayResponse(requestId, null, {
        code: 'unauthorized',
        type: 'authorization',
        message: '401 Unauthorized'
      });
    }
    if (!body.params || typeof body.params !== 'object' || Array.isArray(body.params)) {
      return gatewayResponse(requestId, null, {
        code: 'invalid_params',
        type: 'validation',
        message: 'Request params must be an object'
      });
    }

    const handlers = gatewayHandlers_();

    const handler = handlers[String(body.action || '')];
    if (!handler) {
      return gatewayResponse(requestId, null, {
        code: 'unknown_action',
        type: 'validation',
        message: 'Unknown action'
      });
    }

    const data = handler(body.params);
    return gatewayResponse(requestId, data, null);
  } catch (error) {
    const invalidJson = error instanceof SyntaxError;
    return gatewayResponse(requestId, null, {
      code: invalidJson ? 'invalid_json' : 'action_failed',
      type: invalidJson ? 'validation' : 'execution',
      message: error && error.message ? error.message : String(error)
    });
  }
}

function gatewayResponse(requestId, body, error) {
  const isError = error !== null;
  GAS_LAST_RESULT_ = {
    status: isError ? 'error' : 'ok',
    code: isError && error.code ? String(error.code) : ''
  };
  const response = {
    version: 1,
    gasVersion: gasVersion_(),
    requestId: requestId,
    status: isError ? 'error' : 'ok',
    body: isError ? null : body,
    error: isError ? error : null
  };
  return ContentService.createTextOutput(JSON.stringify(response))
    .setMimeType(ContentService.MimeType.JSON);
}

function ping() {
  return { ok: true, time: new Date().toISOString() };
}
