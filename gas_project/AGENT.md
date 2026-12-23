# gas_project/AGENT.md — Apps Script geçidi (GAS)

> Son doğrulama: 2026-12-08 · Sınıf: M/L · scriptId `1I9oUCngwsWeVL-DhdCfHvWQWfjyljQCMVzGhT05hRriW-HIgAeVxAL-o` (`.clasp.json`, `deploy.ps1` doğrular) · Test: `npm test` 75 geçti (2026-12-22)
> Bu dosya yalnızca `gas_project/` için geçerlidir; veri/güvenlik kuralları ve riskler [../AGENT.md](../AGENT.md)'dedir. Kod doğrudur.

## TL;DR

- **Tek Apps Script projesi, tek Web App deployment, tek global scope**: `src/` altındaki iç içe `.js` dosyaları clasp ile `SERVER_JS` olarak yüklenir; klasörler yalnızca düzendir (güvenlik/izolasyon sağlamaz, fonksiyon adları çakışabilir).
- Giriş noktası `entrypoints/web_app.js` → `doPost` → `handleGatewayPost_`: `{version:1, action, requestId, secret, params}` doğrular, handler tablosundan çağırır; yanıt `{version, requestId, status, body, error}`.
- Web App anonim (`ANYONE_ANONYMOUS`), `executeAs: USER_DEPLOYING`; korunma yalnızca `GAS_SECRET_KEY` (script property). Log okuma ayrı `GAS_LOG_SECRET_KEY` ile.
- **EN KRİTİK KURAL:** Nora kendi oluşturduğu dosyalar (çıktı klasöründeki analiz Sheet/Doc'ları, yönetim ve log Sheet'leri) dışında kullanıcı Sheet/Drive dosyalarına **asla yazmaz** (`setValue(s)`, `appendRow`, `deleteRows`, `insertSheet`, `setName`, `setFormula`, `moveTo`, `setTrashed`, paylaşım vb.). Bu kuralı gevşeten, yazma yolu açan veya kullanıcı dosyası ID'si alan action/araç eklenmez.
- Yazma kodu bugün yalnızca `modules/drive/outputs.js` (Nora çıktı klasörü), `modules/scheduler/` (yönetim sayfaları, trigger) ve `modules/system/gas_log.js`'te bulunur; yeni yazma kodunu başka yere koyma.
- Dağıtmadan önce `npm test` (kırmızıyken deploy etme); dağıtım **mevcut** deployment'ı günceller, yeni deployment/ID/script property izin dışı.

## Görev → bakılacak yer

| İş | Önce bak | Dikkat |
|---|---|---|
| Yeni action ekle | `src/modules/<alan>/…js` + `entrypoints/web_app.js` handler tablosu + Python `mcp_bridge.GAS_ACTION_NAMES` | Aşağıdaki "Yeni action reçetesi" |
| Sheet metadata/profil/okuma | `modules/sheets/sheet_tools.js` | Allowlist: `assertApprovedSpreadsheet`; kaynak ID/dosya adı koda girmez |
| Analiz betiği (özet, ham hücresiz) | `modules/sheets/analysis_scripts.js` | `SCRIPT_VERSION` Python'da yükselt |
| Puantaj/mesai sorgusu | `modules/sheets/attendance_tools.js` | `ATTENDANCE_MEASURES` sekme adını tutar; model sayı hesaplamaz |
| Proje raporu / parametrik tablo sorgusu | `modules/sheets/table_query.js` | Sekme/sütun çağırandan gelir (koda girmez); çok ID'li allowlist `tableOpenApproved_`; hassas sütun engeli `TABLE_SENSITIVE_*` |
| Analiz çıktısı (Sheet/Doc) | `modules/drive/outputs.js` | Yalnızca sabit çıktı klasörü; formül/kapsam sınırları |
| Drive ad araması / envanter | `modules/drive/search.js`, `inventory.js` | Arama yalnızca ad döndürür; envanter yalnızca metadata |
| Gmail | `modules/gmail/gmail_tools.js` | Yalnızca `@dafneconstruction.com`; thread/alıcı doğrulaması |
| Tablo satır uyarısı / trigger | `modules/scheduler/sheet_event_alerts.js`, `scheduler.js` | Tek paylaşılan `onEdit`, 20-trigger kotası, bildirimden sonra temizlik |
| GAS günlüğü | `modules/system/gas_log.js` | R3: yetkisiz çağrı da satır yazıyor |
| Deploy / clasp | `deploy.ps1`, `push.ps1`, aşağıdaki "Dağıtım" | clasp oturumu ~24 saatte düşer |

## Action haritası (Python adı → GAS action → handler → dosya)

`entrypoints/web_app.js` handler tablosu ile `mcp_bridge.GAS_ACTION_NAMES` birebir eşleşmelidir (`tests/integrations/test_gas_contract.py` kısmen korur).

| Alan | Action'lar (handler) | Dosya |
|---|---|---|
| system | `system.ping` (`ping`), `system.health` (`systemHealth`), `system.capabilities` (`systemCapabilities`), `system.logs.read` (`readGasLogs`) | `web_app.js`, `system/health.js`, `system/gas_log.js` |
| drive | `drive.search_files`, `drive.shared_drives.list`, `drive.inventory.page`, `drive.analysis_spreadsheet.create`, `drive.analysis_document.create` | `drive/search.js`, `inventory.js`, `outputs.js` |
| sheets (genel) | `sheets.metadata`, `sheets.profile_batch`, `sheets.inspect_by_id`, `sheets.access_check` (`sheetAccessCheck`, `system/health.js`), `sheets.read_range`, `sheets.date_summary`, `sheets.export_csv` | `sheets/sheet_tools.js` |
| sheets (satın alma) | `sheets.procurement.latest`, `sheets.procurement.quality_summary` | `sheets/sheet_tools.js` |
| sheets (analiz) | `sheets.matrix_summary`, `sheets.long_table_summary` | `sheets/analysis_scripts.js` |
| sheets (puantaj) | `sheets.attendance.describe`, `.aggregate`, `.person` | `sheets/attendance_tools.js` |
| sheets (tablo sorgusu) | `sheets.table.describe` (`sheetTableDescribe`), `.query`, `.match`, `.balance`; `projects.registry.read` (`projectsRegistryRead`) | `sheets/table_query.js` |
| monitor | `monitor.spreadsheets.list`, `monitor.sheet_scopes.list`, `monitor.sheet_scope.get` | `sheets/sheet_tools.js` |
| gmail | `gmail.threads.search`, `gmail.inbox.search`, `gmail.messages.get` (`includeExternalBody`), `gmail.email.send`, `gmail.messages.forward` | `gmail/gmail_tools.js` |
| scheduler | `scheduler.system_sheets.initialize`, `scheduler.master.disable`, `scheduler.sheet_alert.create|list|cancel` | `scheduler/scheduler.js`, `sheet_event_alerts.js` |

## Çalışma kuralları

- `.clasp.json`, tek `src/` kökü ve `deploy.ps1` aynı proje/dağıtım akışıdır: tek script ID, manifest ve global scope; mevcut Web App deployment ID'sini sabit tut.
- Değişiklik öncesi `src/appsscript.json`, `directives/CAPABILITIES_GAS.md`, `directives/CONSTITUTION.md` ve ilgili `src/` dosyasını oku; kapsamın dışındaki GAS araçlarına erişim ekleme. OAuth kapsamlarını genişletmeden önce gerekçe ve operatör onayı (R13).
- Var olan Drive dosyalarını değiştirme. Yalnızca kayıtlı içerik allowlist'indeki tam Spreadsheet ID'ler `sheet_inspect_by_id`, metadata ve okuma araçlarıyla açılır. Diğer dosyalarda Drive **ad** araması serbesttir, sonuç yalnızca ad içerir (ID/metadata/sekme/içerik dönmez). `drive.shared_drives.list` ve `drive.inventory.page` (admin worker keşfi) yalnızca metadata'yı (ad, tür, konum kimliği, değişiklik zamanı) iç SQLite envanterine kaydeder; içerik açmaz ve dosyayı allowlist'e eklemez. Yeni analiz çıktısı yalnızca sabit Nora çıktı klasöründe; paylaşım için açık kullanıcı isteği + sunucuda kişi defteri doğrulaması şart. Gmail gönderimi yalnızca sunucunun doğruladığı alıcı/isteklerle; GAS yalnızca `@dafneconstruction.com`'a izin verir.
- Drive envanteri yalnızca Web App'i deploy eden hesabın görebildiği My Drive/Shared Drive öğelerini kapsar; alan geneli yönetici erişimi varsayma. Envanter için `appsscript.json`'da Advanced Drive API v3 ve ilgili Cloud projesinde Drive API etkin olmalı; ilk kullanımda yeniden yetkilendirme istenebilir.
- Genel Sheet metadata'sı kararlı tab `sheetId`, gerçek kullanılan satır/sütun sayısı ve Drive `modifiedAt` taşır. `IdariKadro` ve `Mesai_Puantaj`'ta `matrixLayout` bulunur: başlık satırı 1, veri 2, ilk 12 sütun statik, tarih sütunları M'den (ada bağlı eski metadata; profil kullanmaz, sohbet ajanı kullanır — silme; bkz. kök "Tablo şekilleri"). `sheet_profile_batch` `startColumn`/`columnCount` ile sütun şeridi okur (en çok 2.000 sütun, satır×sütun ≤ 250.000, ≤5.000 satır); parametresiz çağrı eski davranışı (ilk 100 sütun) korur ve `timingMs` döndürür. Bu iki sekmede generic `headers` yalnızca ilk 12 sütunu döndürür; tarih başlıklarını tek tek metadata'ya ekleme, `sheet_get_date_summary` kullan. Metadata üretirken range-level korumaları tek tek tarama (büyük/korumalı tabloda çok yavaşlar; keşif için gerekmez). `sheet_export_csv` `maxCells`/`maxCharacters` verirse değerleri hücreleri okumadan **önce** doğrula ve aşımda açık hata üret. Kaynak kimliği veya dosya adı koda eklenmez.
- Yanıt zarfı: başarıda `status:"ok"`, sonuç `body`, `error:null`; hatada `status:"error"`, `body:null`, `error:{code,type,message}`. Python istemcisi geçiş için eski `data` alanını da okuyabilir.
- GAS yanıt zarfları Python sunucusunda tam gövde olarak 60 gün saklanır (`api_response_logs`); istek içeriği bu tabloya yazılmaz. Yanıtlar Gmail/Sheet içeriği taşıyabileceğinden tabloyu genel operasyon olaylarıyla veya kullanıcıya açık loglarla birleştirme.
- **Gmail thread geçmişi:** yalnızca kuyruktaki mesajın tam `threadId`'si; Gmail'de önceki mesaj *arama* yapma. En çok 8 önceki ileti, kronolojik, güncel ileti geçmişten hariç, gövde yalnızca iç göndericilere açılır. Geçmiş alma hatası mevcut iletiyi düşürmemeli. Yanıt aynı ileti/thread'e hedeflenir. "Tümünü yanıtla" yalnızca sunucu **ve** GAS orijinal To/Cc ile thread katılımcılarını izinli iç alıcı olarak doğrularsa, Nora'nın adresleri hariç; harici/doğrulanamayan katılımcıya otomatik yanıt gitmez. Manuel onay bayrağı/token yoktur.
- **Analiz betikleri** (`sheets.matrix_summary`/`long_table_summary`): salt okuma, çağrı başına ≤1.000.000 hücre (aşımda değer okunmadan açık hata). Ham hücre döndürme: yalnızca sayı, aralık, toplam ve kısa kod sıklığı (matriste ≤8 karakter; uzun tabloda yalnızca ≤20 çeşitli sütunlarda ≤20 karakter, en az 3 tekrar); kişi adı gibi serbest metin sonuca girmez. Yeni betikte aynı sözleşmeyi koru, Python `SCRIPT_VERSION`'ı (`monitoring/analysis_scripts.py`) yükselt, `tests/sheets/analysis_scripts.test.js` benzeri test yaz. Ölçüm: 400×499 matris ≈12 sn; 30.592×18 uzun tablo ≈46 sn (Python zaman aşımı 180 sn).
- **Puantaj sorguları** (`sheets.attendance.describe|aggregate|person`): salt okuma, deterministik; model yalnızca araç+parametre seçer, metni Python şablonu yazar (`conversations/puantaj_tools.py`). `measure` yalnızca `overtime_hours` (`Mesai_Puantaj`) ve `attendance_days` (`IdariKadro`); sekme adı yalnızca `ATTENDANCE_MEASURES`'ta, spreadsheet ID koda girmez. Dönem (`today`, `month:YYYY-MM`, `range:A..B` …) script saat diliminde (`Europe/Istanbul`) çözülür; sonuçta `periodResolved` ve `dataThroughDate` döner; gelecek tarihli boş sütunlar sayılmaz. **"Kişi adı sonuca girmez" kuralının tek istisnası bu üç action:** ad-soyad ve DFN dönebilir; T.C., sigorta tarihi ve diğer statik alanlar asla; filtre başlıkları `ATTENDANCE_FILTER_HEADERS` ile sınırlı (`AKTIF, FIRMA, GOREV, UYRUK, PROJE, KADRO, POZISYON`). Kişi eşleşmesi belirsizse tahmin edilmez, adaylar döner. Yeni measure: `tests/sheets/attendance_tools.test.js` ve Python `tests/api/test_puantaj_tools.py` güncellenir.
- **Tablo sorguları** (`sheets.table.*`, `projects.registry.read`): salt okuma, SistemDafne MailServisi desenlerinin genellemesi. Başlık satırı verilmezse ilk 10 satırda istenen sütun adlarıyla en çok eşleşen satır seçilir; sütun başlık adı ya da A1 harfi (yalnızca harf kullanılıyorsa `headerRow` ver). Sekme adı büyük/küçük harf duyarsız geri düşer (`Data_cash`/`Data_Cash`). `match`/`balance` birden çok kaynak açar: Python iç içe her `spreadsheetId`'yi kayıt defterinde doğrular ve `approvedSpreadsheetIds` listesini kurar. Sınırlar: ≤1.000.000 hücre/sekme (okumadan önce), ≤50 satır, ≤12 seçili sütun, ≤100 grup, ≤200 karakter. Hassas başlıklar (T.C., KİMLİK, IBAN, SİGORTA, MAAŞ, TELEFON…) çıktıya/gruplamaya/anahtara girmez, filtrede kullanılabilir. `projects.registry.read` yalnızca `projectName`, `status` ve `*SSID` sütunlarını döndürür. Test: `tests/sheets/table_query.test.js`.
- **GAS günlüğü:** `doPost` script property `GAS_LOG_SPREADSHEET_ID` varsa `GAS_Log` sayfasına yalnızca metadata satırı yazar (yoksa no-op; en çok 5000 satır). `system.logs.read` tek action'dır ki `GAS_LOG_SECRET_KEY` (script property; sunucu `.env` ile aynı değer) ile çalışır. İki property'yi Apps Script editöründe operatör ayarlar; ajan script property ayarlayamaz. ⚠️ R3: yetkisiz isteklerde de satır yazılır.

## Yeni action reçetesi

1. `src/modules/<alan>/<x>.js`: salt-okuma (veya yalnızca Nora kendi dosyası), parametre doğrulaması, `assertApprovedSpreadsheet` ile ID allowlist, çıktı boyutu/süre sınırı, açık hata. Fonksiyon adlarında global çakışmayı önle (alan öneki, `_` ile biten yardımcılar).
2. `entrypoints/web_app.js` handler tablosuna action adını ekle.
3. Python `adapters/google_apps_script/mcp_bridge.py` `GAS_ACTION_NAMES`'e ekle; uzun sürüyorsa `GAS_LONG_ACTIONS`.
4. Test: `gas_project/tests/<alan>/<x>.test.js` (VM/mock; `helpers/load_gas_sources.js`) + Python taraf (`tests/integrations/test_gas_contract.py` veya araç testi).
5. Şema/limit değiştiyse Python'daki eşleşen sabiti birlikte güncelle; **önce GAS deploy, sonra Python**.
6. `npm test` → `deploy.ps1`. OAuth kapsamı değiştiyse `clasp run authorizeNoraCapabilities` ve operatör yetkilendirmesi.

## Dağıtım ve clasp

- **Dağıtım izni (operatör, 2026-12-04):** `deploy.ps1` agentic geliştirme oturumlarına bağlıdır; `clasp push` ve mevcut deployment güncellemesi ayrıca onay istemeden yapılabilir (GAS ajanın optimizasyon alanıdır). İleride ajanın kendisi de betik yazıp dağıtacak; bugünkü arka plan modeli yapmaz, çalışma zamanı ajanına yetkiyi operatör ayrıca verir. Yeni deployment, script/deployment ID değişikliği ve script property ayarı izin dışı. Yazma yolu açan hiçbir değişiklik dağıtılmaz. Dağıtım şemayı/limitleri değiştiriyorsa Python sabitlerini birlikte güncelle (önce GAS).
- `deploy.ps1` testi çalıştırmaz: önce elle `npm test`.
- **clasp kimliği (cihaza özgü):** oturum ~24 saatte yenilenmeli. Kimlik hatasıyla clasp başarısız olursa operatörden `clasp login` iste, sonra tekrar dene; kalıcı çözüm yok (planlanacak). **Dizin başına kimlik:** PowerShell'de önce `. "$HOME\.clasp-accounts\clasp-functions.ps1"` (clasp'i `~/.clasp-accounts/map.json`'daki hesapla `--auth` sarar), sonra aynı oturumdan `gas_project\deploy.ps1`. Düz `clasp login` `~/.clasprc.json` yazar, bu kurulum onu kullanmaz.
- Operatör günlük/`GAS_Log` değişikliği için `clasp push`/deploy'u önceden onayladı; geçerli clasp girişi şart.
- Testler Node tabanlıdır: `gas_project/` dizininden `npm test` (aynı global scope). Python sunucusunu başlatma. Testler modüle göre `tests/drive|gmail|sheets|scheduler|system/` altındadır; ortak yükleyici `tests/helpers/`.

## Bilinen sorunlar

- ~~R9~~ kapandı (2026-12-22): testteki sabit "gelecek" başlık tarihi 2026-12-05 geçmişti; 2099'a çekildi. Testte bugüne göre gelecek tarih sabit yazma.
- **R3** `GAS_Log`'a yetkisiz yazma (`docs/ponytail_review_2026-12-04.md` madde 1).
- **R13** geniş OAuth kapsamları + anonim Web App (kabul edilmiş).

## Geliştirme fikirleri (yapılmadı)

- [ ] `writeGasLog_`'u yetki geçtikten sonra çağır (`authorized` bayrağı); `action`/`requestId` 80 karakter.
- [ ] Mimari plandaki `platform/` (authentication/response/validation) yardımcılarını ayır — şu an yok, doğrulama `web_app.js`'te satır içi.
- [ ] Analiz betiği ailesini genişlet (rapor/analiz hedefi için): yeni ölçüler önce `analysis_scripts.js`, sonra katalog.

## Değişiklik günlüğü

- 2026-12-23 — `table_query.js` (@50): `sort.by` artık select/filtrede olmak zorunda değil (sütun otomatik okunur); sıralamasız ve kesilmiş sonuçta `hint` "en son ya da en büyük değildir". Gerileme seti yakaladı: model sort reddedilince kesik listeden en son ödemeyi 2025 sanıyordu. `npm test` 82/82.
- 2026-12-23 — **temel paket (@48–@49)**: `system.health` (sürüm damgası, yetki, tetikleyici; izin kapsamı eksik sondalar `unavailableProbes`), `system.capabilities` (katalog `gatewayHandlers_` ile birebir, test korur), `sheets.access_check` (≤50 kimlik, **DriveApp** ile: `SpreadsheetApp.openById` izinsiz dosyada yakalanamayan HTML hata sayfası üretiyor), yanıt zarfında `gasVersion` (`deploy.ps1` push süresince `build_info.js` yazar). `sheetResolveTab_`: tüm okuma aksiyonları tam ad → kırpılmış → harf duyarsız tek eşleşme. `gmail.messages.forward` (tek iç alıcı, Nora özeti + orijinal + ekler, `sendEmail` ile deterministik); `gmail.messages.get` `includeExternalBody` ile dış gövdeyi yalnızca yönlendirme için döndürür. `monitor.*` bilinçli kapalı anahtar olarak kaldı. `npm test` 81/81.
- 2026-12-22 — `sheet_tools.js` `sheetImportedFrom_`: `sheets.metadata` ve `sheets.table.describe` ilk 10×26 hücrede ilk IMPORTRANGE'i bulup `importedFrom` {cell, sourceId, range, filtered, wrappers} döndürür; `scope` whole_tab (A sütunundan ≥2 sütun) / partial / unknown (salt `getFormulas`; formül metni/hücre değeri dönmez; okuma hatası metadata'yı bozmaz). Argüman hücre başvurusuysa (`sources!B2`) değeri okunup kimlik çıkarılır. R9 düzeltildi. `npm test` 75/75.
- 2026-12-22 — `table_query.js`: `gt`/`lt`/`between` sınırı ISO tarihse yalnızca tarih hücreleri kıyaslanır (metin ileri tarih sayılmaz). @45. `npm test` 73/74 (R9).
- 2026-12-21 — `sheets/table_query.js`: `sheets.table.describe|query|match|balance` + `projects.registry.read` (proje raporları/gece denetimi için parametrik sorgu). `npm test` 72/73 (R9).
- 2026-12-08 — belge kodla senkronlandı: action haritası ve yeni action reçetesi eklendi, İngilizce paragraflar Türkçeleştirildi, `system/gas_log.js` modülü ve kırık test kaydedildi. Koda dokunulmadı.
- 2026-12-04 — dağıtım izni, GAS günlüğü, analiz betikleri, `dynamic/` kaldırıldı.

## Bu dosyayı ne zaman güncelle

Yeni/silinen action, modül dosyası, OAuth kapsamı, limit/sabit (Python ile eşleşen), clasp/deploy akışı veya yazma yolu değişince. Kozmetik değişiklikler etkilemez.
