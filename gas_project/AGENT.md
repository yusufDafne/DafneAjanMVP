# Apps Script dağıtım notları

Bu rehber `gas_project/` içindir; üst güvenlik ve veri kuralları [../AGENT.md](../AGENT.md)'dedir.

- `.clasp.json`, tüm iç içe `.js` kaynakları içeren tek `src/` kökü ve `deploy.ps1` aynı Apps Script projesi/dağıtım akışının parçalarıdır. Tek script ID, manifest ve global scope'u; mevcut Web App deployment ID'sini sabit tut.
- Değişiklik öncesi `src/appsscript.json`, `CAPABILITIES_GAS.md`, `CONSTITUTION.md` ve ilgili `src/` dosyasını oku; kapsamın dışındaki GAS araçlarına erişim ekleme.
- Var olan Drive dosyalarını değiştirme. Adminin gönderdiği tek Spreadsheet ID `sheet_inspect_by_id` ile açılarak erişim, dosya adı ve sekme metadata'sı doğrulanabilir; ID sunucudaki admin kayıt defterine eklenmeden başka bir dosya aranmaz. Drive genelinde veya paylaşılanlar arasında arama/envanter yapma. Yeni analiz çıktılarını yalnızca sabit Nora çıktı klasöründe oluştur; paylaşım için açık kullanıcı isteği ve sunucu tarafında kişi defteri doğrulaması zorunludur. E-posta gönderimi mevcut izin ve operatör onayı akışında kalır.
- `clasp push`, yeni deployment veya mevcut deployment güncellemesi gerçek dış etki yaratır; kullanıcı açıkça onaylamadıkça çalıştırma.
- Bu cihazdaki clasp oturumu yaklaşık 24 saatte bir yenilenmelidir. Kimlik doğrulama nedeniyle clasp işlemi başarısız olursa, operatörden `clasp login` çalıştırıp tarayıcıda ilgili Google hesabına yeniden giriş yapmasını iste; sonra işlemi tekrar dene. Kalıcı bir kimlik doğrulama çözümü henüz yoktur ve ayrıca planlanacaktır.
- GAS kaynak testleri Node tabanlıdır; `npm test` ile aynı global scope altında çalıştır. Python sunucusunu başlatma.
