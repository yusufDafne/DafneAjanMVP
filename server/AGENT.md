# Server çalışma notları

Bu rehber `server/` ve altındaki Python/API bileşenleri içindir; üst kurallar için [../AGENT.md](../AGENT.md)'yi oku.

## Kısa harita

- `main.py`: FastAPI uçları, `192.168.1.54` admin erişimi, app lifespan ve worker kurulumu.
- `agent_engine.py`: sohbet, model yönlendirme, araçlar, e-posta taslakları, sınırlandırılmış Drive çıktıları ve üst akıl bildirimi.
- `autonomous_jobs.py` / `development_backlog.py`: gece değerlendirmesi, SQLite kuyruğu, yerel rapor ve plan çıktısı.
- `maintenance_mode.py`: manuel ve zaman pencereli bakım durumu; kalıcı store `workspace/maintenance_mode.sqlite3`.
- `client_usage.py` ve `request_context.py`: IP başına sohbet sayısı/karakter sayısı ve model çağrılarında istek IP bağlamı; yalnızca özet metrik tutulur. Model router gerçek kullanım verisini son 24 saat saklar.
- `conversation_store.py`: oturum bağlamı 30 gün ve en son 2 turla sınırlıdır. IP mini hafızası ayrıca hashlenmiş IP anahtarıyla 30 gün/altı tur/3.000 karakter bütçesiyle sınırlıdır; yalnızca hatırlama/önceki işlem sorularında kullanılır.
- `system_monitor.py`, `reminders.py`, `reminder_scheduler.py`, `scheduled_mail.py`: bağımsız salt-okunur izleme ve yerel worker akışları. Posta taraması yalnızca üst bilgileri okur; admin elle öne alabilir ve tarama/taslak işleri çakışmadan sırayla çalışır.
- `static/AGENT.md`: tarayıcı arayüzüyle ilgili kurallar.

## Değişiklik kuralları

- Yeni admin verisi/işlemi `Depends(require_admin)` ile korunmalı. Proxy başlığına güvenme; `is_admin_request` transport peer IP'sini kullanır.
- Yönetici erişim ağ bilgisi konuşma bağlamına eklenmemeli; cevap, trace ve taslak e-posta dış yüzeylerine çıkmadan önce gizli erişim ayrıntıları ayıklanmalı. Sheet kaydı yalnızca admin IP'sinden, tek Spreadsheet ID ve açıklamayla yapılır; GAS yalnızca o ID'yi açarak erişimi ve metadata'yı doğrular. Kayıt admin-only kalır ve her araç çağrısında kayıt defterinden doğrulanır; genel Drive/paylaşılan dosya taraması yapılmaz.
- Bakım durumu girişte değil, istek sırasında değerlendirilir; normal sohbet için 503 gövdesi `maintenance` ve `answer` alanlarını taşır. Admin muafiyetini koru.
- Store/test yollarını parametrelenebilir tut; testte gerçek `workspace/` DB'sini veya canlı dış servisi kullanma.
- Kullanım metriklerinde mesaj metni saklama. IP bilgisi ve karakter sayıları hassas operasyon verisidir; yalnızca admin status API'sinde göster.
- Worker hatasını sessizce başarıya çevirmeme. Bildirim başarısızsa logla; gizli hata ayrıntısını kullanıcıya veya e-postaya dökme.
- Gece raporu ve planları inceleme içindir. Harici modele kaynak dosyası, anahtar veya kimlik bilgisi gönderme; otomatik dosya düzenleme/komut çalıştırma ekleme.
- Uygulama süreçlerini kendin başlatıp/sonlandırma; mevcut `7000` sunucusunu kullanıcı açıkça istemedikçe elleme.
- Normal kullanıcı cevaplarını iç dizin, mutlak yol, proje/dosya adı ve sistem dokümantasyonu açığa çıkarma filtresinden geçir. Yönetici yanıtlarında da özel erişim bilgilerini filtrele.

## Doğrulama

- Python davranış değişikliğinde ilgili `tests/test_*.py` dosyasını `venv\Scripts\python.exe -m unittest ...` ile çalıştır.
- Uç nokta erişiminde hem `192.168.1.54` admin'i hem normal bir IP'yi test et; erişim kontrolü değişikliğinde forwarded-header senaryosunu da koru.
- Kaynak ve test çelişirse test amacını incele, beklenen davranışı sessizce değiştirme.
