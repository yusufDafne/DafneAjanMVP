function doPost(e) {
  let requestId = '';
  try {
    const body = JSON.parse(e.postData.contents);
    requestId = String(body.requestId || '');
    if (body.version !== 1 || !/^[A-Za-z0-9_-]{1,128}$/.test(requestId)) {
      return gatewayResponse(requestId, 'error', {
        code: 'invalid_request',
        message: 'A version 1 requestId is required'
      });
    }

    const secret = PropertiesService.getScriptProperties().getProperty('GAS_SECRET_KEY');
    if (!secret || body.secret !== secret) {
      return gatewayResponse(requestId, 'error', {
        code: 'unauthorized',
        message: '401 Unauthorized'
      });
    }
    if (!body.params || typeof body.params !== 'object' || Array.isArray(body.params)) {
      return gatewayResponse(requestId, 'error', {
        code: 'invalid_params',
        message: 'Request params must be an object'
      });
    }

    const handlers = {
      'system.ping': ping,
      'drive.search_files': driveSearchFiles,
      'drive.shared_drives.list': driveListSharedDrives,
      'drive.inventory.page': driveInventoryPage,
      'sheets.metadata': sheetGetMetadata,
      'sheets.profile_batch': sheetProfileBatch,
      'sheets.inspect_by_id': sheetInspectById,
      'monitor.spreadsheets.list': monitorListSpreadsheets,
      'monitor.sheet_scopes.list': monitorGetSheetScopes,
      'monitor.sheet_scope.get': monitorSheetScope,
      'sheets.read_range': sheetReadRange,
      'sheets.date_summary': sheetGetDateSummary,
      'sheets.procurement.latest': procurementGetLatest,
      'sheets.procurement.quality_summary': procurementQualitySummary,
      'sheets.export_csv': sheetExportCsv,
      'drive.analysis_spreadsheet.create': createAnalysisSpreadsheet,
      'drive.analysis_document.create': createAnalysisDocument,
      'gmail.threads.search': gmailSearchThreads,
      'gmail.inbox.search': gmailSearchInbox,
      'gmail.messages.get': gmailGetMessages,
      'gmail.email.send': gmailSendEmail,
      'scheduler.system_sheets.initialize': initSystemSheets,
      'scheduler.master.disable': disableMasterSchedulerTrigger,
      'scheduler.sheet_alert.create': createSheetRowAlert,
      'scheduler.sheet_alert.list': listSheetRowAlerts,
      'scheduler.sheet_alert.cancel': cancelSheetRowAlert
    };

    const handler = handlers[String(body.action || '')];
    if (!handler) {
      return gatewayResponse(requestId, 'error', {
        code: 'unknown_action',
        message: 'Unknown action'
      });
    }

    const data = handler(body.params);
    return gatewayResponse(requestId, 'ok', data);
  } catch (error) {
    return gatewayResponse(requestId, 'error', {
      code: 'action_failed',
      message: error && error.message ? error.message : String(error)
    });
  }
}

function gatewayResponse(requestId, status, value) {
  const response = {
    version: 1,
    requestId: requestId,
    status: status
  };
  if (status === 'ok') {
    response.data = value;
  } else {
    response.error = value;
  }
  return ContentService.createTextOutput(JSON.stringify(response))
    .setMimeType(ContentService.MimeType.JSON);
}

function ping() {
  return { ok: true, time: new Date().toISOString() };
}
