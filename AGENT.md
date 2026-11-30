# Kurumsal Ajan MVP — çalışma rehberi

Bu rehber yalnızca `kurumsal-ajan-mvp/` içindeki işler içindir. Kod ile belge çelişirse çalışan kod ve testler doğrudur; bu rehberi düzelt. Önce bu özeti ve ilgili alt dizindeki `AGENT.md` dosyasını oku; yalnızca görev için gerekli kaynakları aç.

## TL;DR

- FastAPI, yerel SQLite ve Apps Script geçidi üzerinden kurumsal ajan sunulur. Çalıştırma, kurulum ve veri izinlerinin güncel özeti [README.md](README.md)'dedir.
- Yönetici cihazı `192.168.1.54`'tür. Yetki sunucuda kaynak IP ile doğrulanır; `X-Forwarded-For` kimlik kanıtı değildir.
- Sohbet yalnızca `spreadsheet_sources` allowlist'indeki iki tam ID'nin içeriğini okuyabilir: Malzeme Talep POG ve Satın Alma POG. Diğer Drive dosyalarında yalnızca ad araması yapılabilir. Kök dosya adına göre okuma istisnası yoktur; erişim tam ID kaydıyla doğrulanır.
- E-posta taslağı otomatik gönderilmez; onay, alıcı ve kurum politikası kontrollerini koru. Mevcut kullanıcı dosyalarına yazma ve dağıtım için operatör onayı gerekir; kullanıcı açıkça isterse yalnızca yeni sınırlı analiz çıktıları oluşturulabilir.
- Gece worker'ı fikirleri değerlendirir, rapor/plan yazar ve bildirim gönderebilir; kaynak kodu harici modele vermez, kod veya komut çalıştırmaz, commit/push/deploy yapmaz.
- `workspace/` yerel çalışma verisi içerir. Veritabanlarını, logları, kimlik bilgilerini veya kullanıcı içeriğini commit etme.

## Görev → önce bak

| İş | Önce bak | Kritik sınır |
|---|---|---|
| API, admin erişimi, sohbet | `server/src/nora/api/` | IP denetimini ve kamu/admin yanıt farkını koru |
| Model, araçlar, posta, profil, Drive çıktıları | `server/src/nora/modules/conversations/`, `server/src/nora/adapters/` | İçerik ve kimlik bilgisini loglara/harici çağrılara taşımama; çıktıyı yalnızca kullanıcı isterse oluştur |
| Gece değerlendirmesi ve rapor | `server/src/nora/modules/planning/` | Rapor/plan uygulama yetkisi değildir |
| Bakım modu | `server/src/nora/modules/administration/maintenance_mode.py`, `tests/test_maintenance_mode.py` | Yönetim uçları admin-only; kamu durumu yalnızca mesaj ve etkinlik |
| Arayüz | `server/src/nora/web/static/index.html` | Güvenilmeyen metni `textContent` ile göster; admin paneli sunucuda kaldırılır |
| Apps Script | `gas_project/AGENT.md`, sonra `gas_project/src/` | Stabil Web App deployment'ı; dağıtım açık onay gerektirir |
| İç analiz/iş planlama yöntemi | `directives/INTERNAL_ANALYSIS.md` | Ham düşünce zinciri değil; özet, kanıt, varsayım, güven ve maliyet kaydı |
| Veri/kişi/posta kuralları | `directives/` | İlgili yönergeyi oku; alıcı ve veri kapsamını genişletme |
| Testler | `tests/AGENT.md` | Yerel sunucuyu başlatmadan `TestClient` ve geçici DB kullan |

## Kullanıcı kararları ve tekrarlayan tuzaklar

- Kullanıcı, geliştirme öneri/raporlarının üst akıl tarafından görülebilmesini; denetimsiz kaynak değişikliği ve yayına çıkış olmamasını istedi. İnceleme paketleri `workspace/agentic_reviews/`, büyük işler için sınırlı planlar `workspace/agentic_plans/` altındadır.
- Nora yalnızca açık kullanıcı talebiyle yeni analiz Sheet/Docs dosyalarını sabit çıktı klasöründe oluşturabilir. Var olan Drive dosyalarına yazamaz; paylaşım varsayılan kapalıdır ve yalnızca doğrulanmış kurum içi kişiye açık istekle verilir (Sheet düzenleyici, Docs görüntüleyici).
- Admin panelinde Sheet kaydı için yalnızca tam Spreadsheet ID ve açıklama istenir. GAS bu tek ID'yi açarak dosya adını ve sekme metadata'sını alır; içerik kaydetme sırasında okunmaz. Doğrulanan kaynak, bütün sohbet kullanıcıları için salt-okunur allowlist'e girer. Tüm Drive veya paylaşılan dosyaların keşfi devre dışıdır ve ayrıca yapılandırılmış/planlanmış bir yetenek olmadan eklenmez.
- Bakım kalıcı manuel kip veya zaman aralığı olabilir. Normal kullanıcı bakımdaysa `503` ve bakım mesajı alır; admin sohbeti açık kalır. Bakım, Python sürecini kapatmak değildir.
- Yerel sunucunun `7000` portundaki mevcut örneğini kullanıcı açıkça istemeden başlatma, durdurma veya yeniden başlatma. Testleri ayrı süreçle ve geçici kaynaklarla yürüt.
- Repo post-commit hook'u upstream varsa push dener. Kullanıcı açıkça istemedikçe commit/push/clasp/deploy çalıştırma; inceleme için değişiklikleri çalışma ağacında bırak.
- Geçici API anahtarı, kaynak kodu üçüncü taraf AI servisine göndermek veya otonom kod çalıştırmak için izin sayılmaz.
- Yeni kişisel bilgi, e-posta gövdesi, sır veya ham hata ayrıntısını rapor/telemetriye ekleme.

## Bu rehberi güncelle

- Erişim, veri izinleri, posta/yayın politikası veya worker davranışı değişince ilgili kuralı ve alt rehberi eşleştir.
- Yeni modül eklenince görev tablosunu ve sahip dizindeki rehberi güncelle; `workspace/` içine rehber koyma, runtime verisiyle karıştırma.
- Doğrulanmamış davranışı gerçek gibi yazma. Çözülen sorunları silmek yerine karar/öğrenim olarak kısa biçimde koru.
