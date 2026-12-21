# GAS test dizini (`gas_project/tests/`)

> Son doğrulama: 2026-12-08 · `npm test` → 64 geçti / **1 kaldı** · Üst rehber [../AGENT.md](../AGENT.md); Python testleri [../../tests/AGENT.md](../../tests/AGENT.md).

- Testleri alt dizinde tut: `drive/`, `gmail/`, `sheets/` (analysis_scripts, attendance_tools, procurement_latest, registered_sheets), `scheduler/`, `system/` (gas_log). Ortak Apps Script global-scope yükleyicisi `helpers/load_gas_sources.js`; yeni kaynak dosyası eklenince yükleyicinin onu aldığını doğrula.
- Testler VM/mock tabanlıdır: gerçek Drive, Gmail, deploy veya Web App çağrısı yapma.
- `gas_project/` dizininden `npm test` ile tümünü çalıştır (Node test runner).
- **Bilinen kırık (R9):** `sheets/registered_sheets.test.js:306` "date-header summary distinguishes a blank future header from latest populated date" (`0 !== 1`, satır 333). Neden araştırılmadı. Kırmızıyken `deploy.ps1` çalıştırma ya da önce düzelt; düzelince bu notu ve kök `AGENT.md` R9'u çiz.
- Yeni action/ölçü eklerken Python karşılığı da test edilir (`tests/integrations/test_gas_contract.py`, `tests/api/test_puantaj_tools.py`).
