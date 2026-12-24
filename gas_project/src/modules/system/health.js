// Ağ geçidinin kendini tanıtması ve e-tablo erişim kontrolü (operatör, 2026-12-23).
// Hiçbiri kullanıcı dosyası içeriği okumaz ya da yazmaz.

const ACCESS_CHECK_MAX_IDS = 50;

// deploy.ps1 her dağıtımda build_info.js'e GAS_BUILD yazar; yerelde ve testte 'dev'.
function gasVersion_() {
  return typeof GAS_BUILD === 'string' && GAS_BUILD ? GAS_BUILD : 'dev';
}

function systemHealth() {
  const result = {
    ok: true,
    time: new Date().toISOString(),
    version: gasVersion_(),
    actionCount: Object.keys(gatewayHandlers_()).length
  };
  const probes = {
    accountDomain: function() {
      const email = String(Session.getEffectiveUser().getEmail() || '');
      return email.indexOf('@') === -1 ? '' : email.split('@')[1].toLowerCase();
    },
    authorization: function() {
      return String(ScriptApp.getAuthorizationInfo(ScriptApp.AuthMode.FULL).getAuthorizationStatus());
    },
    triggers: function() {
      return {used: ScriptApp.getProjectTriggers().length, limit: 20};
    },
    mailQuotaRemaining: function() {
      return MailApp.getRemainingDailyQuota();
    },
    gasLogConfigured: function() {
      return Boolean(PropertiesService.getScriptProperties().getProperty('GAS_LOG_SPREADSHEET_ID'));
    }
  };
  // Ağ geçidi cevap veriyorsa ok=true; izin kapsamı eksik sondalar (ör. userinfo.email,
  // script.send_mail) null döner ve unavailableProbes'ta listelenir.
  Object.keys(probes).forEach(function(key) {
    try {
      result[key] = probes[key]();
    } catch (error) {
      result[key] = null;
      result.unavailableProbes = (result.unavailableProbes || []).concat(key);
    }
  });
  return result;
}

// Toplu erişim kontrolü: dosya açılabiliyor mu, adı ve son değişikliği. Sekme/hücre okunmaz.
// Allowlist istemez: kimlikleri Python kendi kaynak/aday listesinden gönderir (pilot kararı).
function sheetAccessCheck(params) {
  const ids = params.spreadsheetIds;
  if (!Array.isArray(ids) || !ids.length || ids.length > ACCESS_CHECK_MAX_IDS) {
    throw new Error('spreadsheetIds 1-' + ACCESS_CHECK_MAX_IDS + ' kimlik içermeli');
  }
  return ids.map(function(raw) {
    const id = String(raw || '').trim();
    const started = Date.now();
    if (!/^[A-Za-z0-9_-]{20,100}$/.test(id)) {
      return {spreadsheetId: id.slice(0, 100), accessible: false, errorKind: 'invalid_id', durationMs: 0};
    }
    // SpreadsheetApp.openById izinsiz dosyada yakalanamayan hata (HTML hata sayfası) üretiyor
    // (canlı, 2026-12-23); DriveApp hatası yakalanabilir ve içerik açmaz.
    try {
      const file = DriveApp.getFileById(id);
      const item = {
        spreadsheetId: id,
        accessible: true,
        name: String(file.getName()).slice(0, 200),
        isSpreadsheet: file.getMimeType() === 'application/vnd.google-apps.spreadsheet'
      };
      try {
        item.lastUpdated = file.getLastUpdated().toISOString();
      } catch (error) {
        item.lastUpdated = null;
      }
      item.durationMs = Date.now() - started;
      return item;
    } catch (error) {
      const message = String(error && error.message || error);
      return {
        spreadsheetId: id,
        accessible: false,
        errorKind: sheetAccessErrorKind_(message),
        errorMessage: message.slice(0, 160),
        durationMs: Date.now() - started
      };
    }
  });
}

// Google paylaşılmamış dosyada da "bulunamıyor (silinmiş olabilir mi veya erişiminiz mi yok?)" der;
// bu iki durum GAS'tan ayırt edilemez.
function sheetAccessErrorKind_(message) {
  if (/bulunam|not found|silinmi|deleted|illegal|no item|geçersiz|invalid/i.test(message)) return 'not_found_or_no_permission';
  if (/izin|permission|access|erişim/i.test(message)) return 'no_permission';
  return 'other';
}

// Aksiyon kataloğu: alan, salt okuma mı, tek satır açıklama. gatewayHandlers_ ile birebir (test korur).
// var: test VM'i kataloğu global olarak görür.
var GAS_ACTION_CATALOG = {
  'system.ping': ['system', true, 'Canlılık kontrolü'],
  'system.health': ['system', true, 'Sürüm, hesap alanı, yetki, tetikleyici ve kota durumu'],
  'system.capabilities': ['system', true, 'Bu aksiyon kataloğu'],
  'system.logs.read': ['system', true, 'GAS günlüğünü okur (ayrı anahtar)'],
  'drive.search_files': ['drive', true, 'Drive dosya adı araması (yalnızca ad)'],
  'drive.shared_drives.list': ['drive', true, 'Paylaşılan Drive listesi'],
  'drive.inventory.page': ['drive', true, 'Drive envanteri sayfası (metadata)'],
  'sheets.metadata': ['sheets', true, 'Kayıtlı Sheet sekme metadata ve IMPORTRANGE tespiti'],
  'sheets.profile_batch': ['sheets', true, 'Sütun tip/boşluk profili, hücre değeri dönmez'],
  'sheets.inspect_by_id': ['sheets', true, 'Kayıtlı tek Sheet adı ve sekmeleri'],
  'sheets.access_check': ['sheets', true, 'Kimlik listesi için erişim, ad ve son değişiklik'],
  'monitor.spreadsheets.list': ['monitor', true, 'Kapalı (otomatik izleme devre dışı)'],
  'monitor.sheet_scopes.list': ['monitor', true, 'Kapalı (otomatik izleme devre dışı)'],
  'monitor.sheet_scope.get': ['monitor', true, 'Kapalı (otomatik izleme devre dışı)'],
  'sheets.read_range': ['sheets', true, 'Kayıtlı Sheet aralık okuma'],
  'sheets.date_summary': ['sheets', true, 'Tarih sütunu/başlıkları özeti'],
  'sheets.matrix_summary': ['analysis', true, 'Matris sekme özeti (ham hücre yok)'],
  'sheets.long_table_summary': ['analysis', true, 'Uzun tablo özeti (ham hücre yok)'],
  'sheets.attendance.describe': ['attendance', true, 'Puantaj filtre ve kodları'],
  'sheets.attendance.aggregate': ['attendance', true, 'Puantaj/mesai toplamı ve sıralaması'],
  'sheets.attendance.person': ['attendance', true, 'Tek kişinin gün gün puantajı'],
  'sheets.procurement.latest': ['procurement', true, 'En yeni talep/irsaliye/fatura'],
  'sheets.table.describe': ['table', true, 'Sekme başlıkları ve sütun harfleri'],
  'sheets.table.query': ['table', true, 'Filtre, dönem, gruplama, toplam, sıralama'],
  'sheets.table.match': ['table', true, 'İki tablo anahtar eşleşmesi'],
  'sheets.table.balance': ['table', true, 'Çok kaynaklı miktar bakiyesi'],
  'sheets.table.key_overlap': ['table', true, 'İki sütunun değer örtüşme oranı (değer dönmez)'],
  'sheets.formula_ratio': ['sheets', true, 'Sekme başına formül oranı (değer dönmez)'],
  'drive.shared_files.list': ['drive', true, 'Nora ile paylaşılmış e-tablo/doküman metadata'],
  'docs.read_text': ['docs', true, 'Kayıtlı bilgi kaynağı dokümanının düz metni'],
  'projects.registry.read': ['table', true, 'Proje kayıt defteri (ad, durum, SSID)'],
  'sheets.procurement.quality_summary': ['procurement', true, 'Satın alma tarih kalitesi'],
  'sheets.export_csv': ['sheets', true, 'Sınırlı CSV dışa aktarma'],
  'drive.analysis_spreadsheet.create': ['output', false, 'Nora çıktı klasöründe analiz e-tablosu'],
  'drive.analysis_document.create': ['output', false, 'Nora çıktı klasöründe doküman'],
  'gmail.threads.search': ['gmail', true, 'Gmail yazışma araması'],
  'gmail.inbox.search': ['gmail', true, 'Okunmamış gelen kutusu metadata'],
  'gmail.messages.get': ['gmail', true, 'Kuyruktaki iletinin gövdesi ve yazışması'],
  'gmail.email.send': ['gmail', false, 'Yalnızca kurum içi alıcıya e-posta'],
  'gmail.messages.forward': ['gmail', false, 'Dış e-postayı tek iç alıcıya iletir'],
  'scheduler.system_sheets.initialize': ['scheduler', false, 'Nora yönetim sayfalarını kurar'],
  'scheduler.master.disable': ['scheduler', false, 'Ana zamanlayıcı tetikleyicisini kapatır'],
  'scheduler.sheet_alert.create': ['scheduler', false, 'Tek seferlik satır bildirimi kurar'],
  'scheduler.sheet_alert.list': ['scheduler', true, 'Satır bildirimlerini listeler'],
  'scheduler.sheet_alert.cancel': ['scheduler', false, 'Satır bildirimini iptal eder']
};

function systemCapabilities() {
  return Object.keys(gatewayHandlers_()).map(function(action) {
    const entry = GAS_ACTION_CATALOG[action] || ['unknown', false, ''];
    return {action: action, domain: entry[0], readOnly: entry[1], description: entry[2]};
  });
}
