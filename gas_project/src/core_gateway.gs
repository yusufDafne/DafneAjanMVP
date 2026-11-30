function doPost(e) {
  try {
    const body = JSON.parse(e.postData.contents);
    const secret = PropertiesService.getScriptProperties().getProperty('GAS_SECRET_KEY');
    if (!secret || body.secret !== secret) {
      return ContentService.createTextOutput(JSON.stringify({
        status: 'error',
        error: '401 Unauthorized'
      })).setMimeType(ContentService.MimeType.JSON);
    }

    const handlers = {
      ping: ping,
      drive_search_files: driveSearchFiles,
      sheet_get_metadata: sheetGetMetadata,
      monitor_list_spreadsheets: monitorListSpreadsheets,
      monitor_list_file_names: monitorListFileNames,
      monitor_get_sheet_scopes: monitorGetSheetScopes,
      monitor_sheet_scope: monitorSheetScope,
      sheet_read_range: sheetReadRange,
      procurement_get_latest: procurementGetLatest,
      procurement_quality_summary: procurementQualitySummary,
      sheet_export_csv: sheetExportCsv,
      create_analysis_spreadsheet: createAnalysisSpreadsheet,
      create_analysis_document: createAnalysisDocument,
      gmail_search_threads: gmailSearchThreads,
      gmail_search_inbox: gmailSearchInbox,
      gmail_get_messages: gmailGetMessages,
      gmail_send_email: gmailSendEmail,
      init_system_sheets: initSystemSheets,
      disable_master_scheduler: disableMasterSchedulerTrigger
    };

    const handler = handlers[body.action];
    if (!handler) {
      return gatewayResponse('error', 'Unknown action');
    }

    const data = handler(body.params || {});
    return gatewayResponse('ok', data);
  } catch (error) {
    return gatewayResponse('error', error && error.message ? error.message : String(error));
  }
}

function gatewayResponse(status, data) {
  return ContentService.createTextOutput(JSON.stringify({
    status: status,
    data: data
  })).setMimeType(ContentService.MimeType.JSON);
}

function ping() {
  return { ok: true, time: new Date().toISOString() };
}

