# Test dizini notları (`tests/`, Python)

> Son doğrulama: 2026-12-08 · `venv\Scripts\python.exe -m pytest tests -q` → **353 geçti, 44 alt test, ~38 sn** · Üst kurallar [../AGENT.md](../AGENT.md). GAS testleri ayrı: [../gas_project/tests/AGENT.md](../gas_project/tests/AGENT.md).

## Çalıştırma

- Repo kökünden mevcut `venv` Python'ıyla: `venv\Scripts\python.exe -m pytest tests -q` (`unittest` de çalışır: `python -m unittest discover -s tests -t .`). Odaklı: `tests.administration.test_maintenance_mode`, `tests.planning.test_development_backlog`, `tests.api.test_admin_access`, `tests.monitoring.test_sheet_discovery`, `tests.work.test_work_queue`.
- `pyproject.toml` ve `requirements.txt` paketi (editable `nora`) kurar; testler `server/src` yolunu bu yoldan görür.
- Çalışan `7000` sunucusunu başlatma/durdurma; testler kendi süreçlerinde `TestClient` ve geçici DB kullanır.

## Yerleşim (modül → test)

- `api/` — uç noktalar ve akışlar (`test_admin_access`, `test_mail_routes`, `test_work_items_api`, `test_puantaj_tools`, `test_procurement_latest`, `test_session_activity`).
- `administration/` (kayıt defteri, bakım, istemci kullanımı, operasyon günlüğü), `contacts/`, `conversations/` (sohbet motoru, AI yönlendirme, Claude router/smoke, e-posta politikası, gelen posta, yetenek deposu, `test_table_briefings` = kullanıcı tablo tanıtımı: store, araçlar, karşılama, dışa aktarma, admin uçları), `mail/`, `monitoring/` (keşif, bağlam indeksi, bilgi notu, kalite, analiz betikleri, sistem izleme, drive envanteri, satır uyarısı), `planning/` (backlog, otonom işler, keşif oturumu, e-posta yetenek planı), `work/` (kuyruk, hatırlatma).
- `integrations/test_gas_contract.py` — GAS action/zarf sözleşmesi (Python istemcisi ↔ GAS tablosu); GAS log aramasını yamayla kapatır, `.env` sırrı gerektirmez.
- Python alt dizinlerinde `__init__.py` bulundur; yeni testi köke düz dosya olarak ekleme (klasör düzeni modül düzeniyle eşleşir).

## Kurallar

- Testler `unittest` stili + FastAPI `TestClient`. Teste özgü dosyalar `TemporaryDirectory` altında; **gerçek `workspace/` SQLite verisine dokunma**.
- Yetkilendirme değişikliğinde admin IP, normal IP ve `X-Forwarded-For` sahteciliğini doğrula.
- Worker/dış servis testlerinde `AsyncMock`/mock kullan; gerçek Gmail, Anthropic, Gemini, GAS, deploy veya sunucu başlatma yok. `tests/conversations/test_claude_api_smoke.py` adına rağmen mock'ludur (`scripts/test_claude_api.py`'yi `Mock` istemciyle sınar, gerçek API çağırmaz); gerçek doğrulama için `scripts/test_claude_api.py`'yi elle çalıştırmak token harcar.
- IP hafızası testlerinde sabit hash anahtarı + geçici SQLite; gerçek IP/mesaj metni/kalıcı hafıza test verisine girmez.
- Yeni arka plan iş türü, araç veya GAS action'ı eklerken ilgili test dizininde en az bir test yaz (reçeteler kök `AGENT.md` "Genişletme rehberi").

## Bilinen eksikler

- `agent_engine.chat()` araç dağıtımı için doğrudan birim testi azdır; davranışı çoğunlukla `conversations/` ve `api/` testleri dolaylı korur (R4 refaktöründe bu kapsamı önce genişlet).
- Ponytail #7: boş yanıt yeniden denemesinin testi yok (`docs/ponytail_review_2026-12-04.md`).
