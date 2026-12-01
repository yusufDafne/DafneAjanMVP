# Apps Script dağıtım notları

Bu rehber `gas_project/` içindir; üst güvenlik ve veri kuralları [../AGENT.md](../AGENT.md)'dedir.

- `.clasp.json`, tüm iç içe `.js` kaynakları içeren tek `src/` kökü ve `deploy.ps1` aynı Apps Script projesi/dağıtım akışının parçalarıdır. Tek script ID, manifest ve global scope'u; mevcut Web App deployment ID'sini sabit tut.
- Değişiklik öncesi `src/appsscript.json`, `CAPABILITIES_GAS.md`, `CONSTITUTION.md` ve ilgili `src/` dosyasını oku; kapsamın dışındaki GAS araçlarına erişim ekleme.
- Var olan Drive dosyalarını değiştirme. Yalnızca kayıtlı içerik allowlist'indeki tam Spreadsheet ID'ler `sheet_inspect_by_id`, metadata ve okuma araçlarıyla açılabilir. Diğer dosyalar için Drive adı araması serbesttir ancak sonuç yalnızca dosya adlarını içerebilir; ID, metadata, sekme veya içerik döndürme. Yeni analiz çıktılarını yalnızca sabit Nora çıktı klasöründe oluştur; paylaşım için açık kullanıcı isteği ve sunucu tarafında kişi defteri doğrulaması zorunludur. E-posta gönderimi mevcut izin ve operatör onayı akışında kalır.
- Genel Sheet metadata'sı stabil tab `sheetId`, gerçek kullanılan satır/sütun sayısı ve Drive `modifiedAt` bilgisini taşır. `sheet_export_csv` isteği `maxCells`/`maxCharacters` sınırı verirse değerleri GAS tarafında, hücreleri okumadan önce doğrula ve aşımda açık hata üret. Kaynak kimliği veya dosya adı koda eklenmez.
- `clasp push`, yeni deployment veya mevcut deployment güncellemesi gerçek dış etki yaratır; kullanıcı açıkça onaylamadıkça çalıştırma.
- Bu cihazdaki clasp oturumu yaklaşık 24 saatte bir yenilenmelidir. Kimlik doğrulama nedeniyle clasp işlemi başarısız olursa, operatörden `clasp login` çalıştırıp tarayıcıda ilgili Google hesabına yeniden giriş yapmasını iste; sonra işlemi tekrar dene. Kalıcı bir kimlik doğrulama çözümü henüz yoktur ve ayrıca planlanacaktır.
- GAS kaynak testleri Node tabanlıdır; `npm test` ile aynı global scope altında çalıştır. Python sunucusunu başlatma.
- GAS testlerini `tests/drive/`, `tests/gmail/`, `tests/sheets/` ve `tests/scheduler/` altında modüle göre tut; ortak kaynak yükleyicisi `tests/helpers/` dizininde kalır.
