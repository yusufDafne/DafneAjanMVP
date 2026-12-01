# Test dizini notları

Bu rehber `tests/` içindir; üst proje kuralları [../AGENT.md](../AGENT.md)'de.

- Testler `unittest` ve FastAPI `TestClient` kullanır. Teste özgü dosyaları `TemporaryDirectory` altında tut; gerçek `workspace/` SQLite verisini değiştirme.
- Yetkilendirme değişikliğinde admin ve normal IP'yi, ayrıca `X-Forwarded-For` sahteciliğini doğrula.
- Worker testlerinde dış servisleri `AsyncMock`/mock ile sınırla; gerçek Gmail, Gemini, GAS, deploy veya sunucu başlatma yapma.
- IP hafızası testlerinde sabit hash anahtarı ve geçici SQLite kullan; gerçek kullanıcı IP'sini, mesaj metnini veya kalıcı hafızayı test verisine dahil etme.
- Odaklı testler: maintenance `test_maintenance_mode.py`, review `test_development_backlog.py`, admin erişimi `test_admin_access.py`, Sheet keşfi `test_sheet_discovery.py`. Testi kaynak repo kökünden mevcut `venv` Python'ıyla çağır.
- GAS davranış testleri `gas_project/src/` altındaki `.test.js` dosyalarındadır.
