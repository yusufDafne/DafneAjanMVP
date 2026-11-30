# Apps Script dağıtım notları

Bu rehber `gas_project/` içindir; üst güvenlik ve veri kuralları [../AGENT.md](../AGENT.md)'dedir.

- `.clasp.json`, `src/` ve `deploy.ps1` aynı Apps Script projesi/dağıtım akışının parçalarıdır. Script ID doğrulamasını ve mevcut Web App deployment ID'sini sabit tutma davranışını bozma.
- Değişiklik öncesi `src/appsscript.json`, `CAPABILITIES_GAS.md`, `CONSTITUTION.md` ve ilgili `src/` dosyasını oku; kapsamın dışındaki GAS araçlarına erişim ekleme.
- Drive/Sheets erişim kurallarıyla uyuşmayan yeni dosya, sekme veya içerik kapsamı ekleme. E-posta gönderimi yalnızca izin ve operatör onay akışına uygun olmalı.
- `clasp push`, yeni deployment veya mevcut deployment güncellemesi gerçek dış etki yaratır; kullanıcı açıkça onaylamadıkça çalıştırma.
- GAS kaynak testleri Node tabanlıdır; ilgili `.test.js` dosyalarını kullan. Python sunucusunu başlatma.
