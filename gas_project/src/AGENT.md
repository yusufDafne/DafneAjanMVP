# GAS kaynak notları (`gas_project/src/`)

> Son doğrulama: 2026-12-08 · Sınıf: S · Üst rehber: [../AGENT.md](../AGENT.md) (action haritası, reçete, kurallar orada). Bu dosya yalnızca kaynak ağacının yerleşimini ve gizli bağımlılıklarını anlatır.

## TL;DR

- Tüm `.js` dosyaları **tek global scope**'u paylaşır (clasp alt dizinleri `SERVER_JS` yükler); klasörler yalnızca düzendir. Bir fonksiyonu yeniden adlandırmak/silmek başka dosyadaki çağıranı sessizce bozar.
- `appsscript.json` OAuth kapsamı ve anonim Web App erişiminin güvenlik sınırıdır; kapsamı genişletmeden önce gerekçe ve operatör onayı (kapsamlar: `spreadsheets`, `drive`, `documents`, `mail.google.com`, `script.scriptapp`; Advanced Drive v3).
- En kritik kural: Nora kendi oluşturduğu dosyalar dışında kullanıcı Sheet'lerine asla yazmaz; ayrıntı [../AGENT.md](../AGENT.md). Yeni canlı yazma, harici alıcıya posta veya ek veri kaynağı erişimi ekleme. `src/` değişikliği tek başına dağıtım izni değildir.

## Dosya haritası

- `entrypoints/web_app.js` — `doPost` geçidi, secret doğrulama, **handler tablosu** (action → fonksiyon), `GAS_Log` yazımı (`finally`). ⚠️ Python `mcp_bridge.GAS_ACTION_NAMES` ile birebir eşleşmeli; çağrı adı/argüman/yanıt biçimini değiştirirken `server/src/nora/adapters/google_apps_script/mcp_bridge.py` ile birlikte güncelle.
- `modules/sheets/sheet_tools.js` (685 sat.) — metadata, profil şeridi, ID inceleme, okuma, tarih özeti, satın alma, CSV, `monitor_*`. `assertApprovedSpreadsheet` allowlist kapısı; `getAttendanceMatrixLayout_` adla (`IdariKadro`/`Mesai_Puantaj`) bağlı.
- `modules/sheets/analysis_scripts.js` — `sheetMatrixSummary`, `sheetLongTableSummary`. ⚠️ Python `SCRIPT_VERSION` ile eşleşir.
- `modules/sheets/attendance_tools.js` — puantaj describe/aggregate/person. ⚠️ `ATTENDANCE_MEASURES` sekme adlarını tutar; Python `puantaj_tools.py` ve `_puantaj_source_id` buna bağlı.
- `modules/drive/` — `outputs.js` (Nora çıktı klasörü; tek yazma yolu), `search.js`, `inventory.js`.
- `modules/gmail/gmail_tools.js` — thread/inbox/mesaj/gönderim; `KNOWN_AGENT_EMAIL_ADDRESSES`.
- `modules/scheduler/` — `scheduler.js` (yönetim sayfaları, eski master trigger kapatma), `sheet_event_alerts.js` (paylaşılan `onEdit` aboneliği, ≤20 trigger).
- `modules/system/gas_log.js` — `writeGasLog_`, `readGasLogs` (script property `GAS_LOG_SPREADSHEET_ID`).
- `appsscript.json` — saat dilimi `Europe/Istanbul`, V8, kapsamlar, Advanced Drive.

## Testler ve bağımlılık

`tests/helpers/load_gas_sources.js` tüm iç içe `.js` kaynaklarını tek VM bağlamına yükler; `npm test` global scope ve sözleşmeleri doğrular (şu an 1 kırık: R9, kök belgeye bak). Yeni dosya eklenince yükleyicinin onu bulduğunu doğrula.

## Bu dosyayı ne zaman güncelle

Dosya eklenir/silinir veya gizli bağımlılık (⚠️) değişirse. Davranış/kural ayrıntısı üst rehbere yazılır.
