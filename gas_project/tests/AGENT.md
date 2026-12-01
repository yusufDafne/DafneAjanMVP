# GAS test dizini

Bu rehber `gas_project/tests/` içindir; üst yönergeler `../AGENT.md` dosyasındadır.

- Drive, Gmail, Sheets ve scheduler testlerini ilgili alt dizinde tut.
- Ortak Apps Script global-scope yükleyicisini `helpers/load_gas_sources.js` üzerinden kullan.
- Testler VM/mock tabanlı olmalı; gerçek Drive, Gmail, deploy veya Web App çağrısı yapma.
- `gas_project/` dizininden `npm test` ile tüm testleri çalıştır.
