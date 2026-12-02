# Test dizini notları

Bu rehber `tests/` içindir; üst proje kuralları [../AGENT.md](../AGENT.md)'de.

## Yerleşim

- `api/`: FastAPI uç noktaları ve uçtan uca API akışları.
- `administration/`, `contacts/`, `conversations/`, `mail/`, `monitoring/`, `planning/`, `work/`: ilgili modülün birim/iş akışı testleri.
- `integrations/`: GAS ve diğer adaptör sözleşmeleri.
- `gas_project/tests/`: Apps Script testleri `drive/`, `gmail/`, `sheets/` ve `scheduler/` alanlarına göre; ortak VM yükleyicisi `helpers/` altında.
- Python alt dizinlerinde `__init__.py` bulundur; böylece `unittest discover` paketleri dolaşabilir.

## Kurallar

- Testler `unittest` ve FastAPI `TestClient` kullanır. Teste özgü dosyaları `TemporaryDirectory` altında tut; gerçek `workspace/` SQLite verisini değiştirme.
- Yetkilendirme değişikliğinde admin ve normal IP'yi, ayrıca `X-Forwarded-For` sahteciliğini doğrula.
- Worker testlerinde dış servisleri `AsyncMock`/mock ile sınırla; gerçek Gmail, Anthropic, GAS, deploy veya sunucu başlatma yapma.
- IP hafızası testlerinde sabit hash anahtarı ve geçici SQLite kullan; gerçek kullanıcı IP'sini, mesaj metnini veya kalıcı hafızayı test verisine dahil etme.
- Odaklı Python testleri: bakım `tests.administration.test_maintenance_mode`, geliştirme kuyruğu `tests.planning.test_development_backlog`, admin API `tests.api.test_admin_access`, Sheet keşfi `tests.monitoring.test_sheet_discovery`. Komutları repo kökünden mevcut `venv` Python'ıyla çalıştır.
- Python paketi ve test keşif adları klasör düzeniyle eşleşmelidir; yeni testleri köke düz dosya olarak ekleme.
- GAS testlerini `gas_project/` dizininden `npm test` ile çalıştır.
