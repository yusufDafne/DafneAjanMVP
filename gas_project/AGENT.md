# Apps Script dağıtım notları

Bu rehber `gas_project/` içindir; üst güvenlik ve veri kuralları [../AGENT.md](../AGENT.md)'dedir.

- `.clasp.json`, `src/` ve `deploy.ps1` aynı Apps Script projesi/dağıtım akışının parçalarıdır. Script ID doğrulamasını ve mevcut Web App deployment ID'sini sabit tutma davranışını bozma.
- Değişiklik öncesi `src/appsscript.json`, `CAPABILITIES_GAS.md`, `CONSTITUTION.md` ve ilgili `src/` dosyasını oku; kapsamın dışındaki GAS araçlarına erişim ekleme.
- Var olan Drive dosyalarını değiştirme ve kaynak okuma allowlist'ini genişletme. Yeni analiz çıktılarını yalnızca sabit Nora çıktı klasöründe oluştur; paylaşım için açık kullanıcı isteği ve sunucu tarafında kişi defteri doğrulaması zorunludur. E-posta gönderimi mevcut izin ve operatör onayı akışında kalır.
- `clasp push`, yeni deployment veya mevcut deployment güncellemesi gerçek dış etki yaratır; kullanıcı açıkça onaylamadıkça çalıştırma.
- GAS kaynak testleri Node tabanlıdır; ilgili `.test.js` dosyalarını kullan. Python sunucusunu başlatma.
