# Kurumsal Ajan MVP — çalışma rehberi

Bu rehber yalnızca `kurumsal-ajan-mvp/` içindeki işler içindir. Kod ile belge çelişirse çalışan kod ve testler doğrudur; bu rehberi düzelt. Önce bu özeti ve ilgili alt dizindeki `AGENT.md` dosyasını oku; yalnızca görev için gerekli kaynakları aç.

## TL;DR

- FastAPI, yerel SQLite ve Apps Script geçidi üzerinden kurumsal ajan sunulur. Çalıştırma, kurulum ve veri izinlerinin güncel özeti [README.md](README.md)'dedir.
- Uygulamanın tek etkin SQLite veritabanı `settings.database_path`'tir; varsayılan `workspace/nora.sqlite3`, `NORA_DATABASE_PATH` ile değiştirilebilir. Modüller için ayrı SQLite dosyaları oluşturma.
- `workspace/agentic_reviews/` geliştirme fikirlerinin tek kayıt kaynağıdır: her fikir `YYYY-MM-DD-NN-review.md` adıyla saklanır; sıra numarası gün içinde kümülatiftir ve durum/değerlendirme aynı dosyada tutulur. Fikir kayıtları SQLite'ta tutulmaz. `workspace/agentic_plans/` insan incelemesi bekleyen plan önerilerini; proje kökündeki `AgentPlans/` Sheet keşfinin bulgularını tutar. Uygulanan Sheet planları `UygulananPlanlar.md` geçmişine taşınır. Admin paneli Markdown fikirlerini ve planları `/api/v1/review-plan-feed` üzerinden gösterir. Hiçbir plan uygulama izni değildir. `workspace/escalations/` GAS köprüsü tarafından ticket yazmak, admin API tarafından okumak için kullanılır; boş görünseler bile bu dizinleri kaldırma.
- Yönetici cihazı `192.168.1.54`'tür. Yetki sunucuda kaynak IP ile doğrulanır; `X-Forwarded-For` kimlik kanıtı değildir.
- Sohbet, `spreadsheet_sources` kayıt defterindeki dinamik tam ID kaynaklarını okuyabilir. İzin kaldırılırsa kayıt ve SQLite erişim geçmişi güncellenir; önceki kaynağa istek gönderilmez. Diğer Drive dosyalarında yalnızca ad araması yapılabilir.
- Ajanın tekrar kullanılabilir analiz playbook'ları SQLite'ta sürümlü yetenek kayıtlarıdır. Ajan yeni yöntem önerebilir; öneri yönetici etkinleştirene kadar aktif değildir. Kaynak kodu veya keyfi kod ajan tarafından çalışma anında değiştirilmez/çalıştırılmaz.
- Kullanıcının açıkça istediği e-postalar yalnızca kişi defterinde doğrulanmış `@dafneconstruction.com` alıcılarına doğrudan gönderilebilir; token veya ikinci onay istenmez. Kurum dışı alıcılara otomatik gönderim yoktur, belirsiz thread'ler incelemede kalır. Mevcut kullanıcı dosyalarına yazma ve dağıtım için operatör onayı gerekir; kullanıcı açıkça isterse yalnızca yeni sınırlı analiz çıktıları oluşturulabilir.
- Gece worker'ı fikirleri değerlendirir, rapor/plan yazar ve bildirim gönderebilir; kaynak kodu harici modele vermez, kod veya komut çalıştırmaz, commit/push/deploy yapmaz.
- Arka plan işleri (kuyruk, gece incelemesi, keşif, fikir üretimi) yalnızca Gemini kullanır, Claude'a düşmez; Claude yalnızca e-posta/sohbettedir. Merkezi kayıt `agent_runs` + `ai_exchanges` + `api_response_logs` tablolarındadır; tam içerik kaydı geçici operatör kararıdır, redaksiyon/retention henüz yok (bkz. `server/AGENT.md`).
- Aşamalı geliştirme: aşama 0-3 (teşhis, merkezi kayıt, keşif oturumu, bilgi notları) tamam; sıradaki aşama 4 (chat/mail'de `knowledge_notes` sorgusu), sonra aşama 5 (migration temizliği, MVP denemesi). Açık inceleme bulguları `docs/ponytail_review_2026-12-04.md`'de, henüz uygulanmadı.
- `workspace/` yerel çalışma verisi içerir. Veritabanlarını, logları, kimlik bilgilerini veya kullanıcı içeriğini commit etme.
- Eski modül-özel veritabanları 2026-11-30'da ana DB'ye uzlaştırıldı ve kaldırıldı. İzinli kaynaklarla eşleşmeyen eski izleme metadata'sı taşınmadı; erişim kaydı olmayan dosyaların izleme durumunu yeniden etkinleştirme.

## Görev → önce bak

### Gece kaynak keşfi

- `AgentPlans/` gece keşfinin ayrı mini plan dosyaları için görünür çıktı dizinidir. Bekleyen/uygulanmamış planları commit etme. `AgentPlans/` içindeki herhangi bir plan (gece keşfi veya yönetici talebi) başarıyla uygulanıp doğrulandığında, ayrıca hatırlatma beklemeden, tam içeriğini veya özetini `AgentPlans/UygulananPlanlar.md` geçmiş dosyasına rapor et ve bağımsız plan dosyasını sil; kısmen uygulanan ya da yönetici adımı bekleyen planın dosyasını silme; birleşik geçmiş normal dokümantasyon gibi commit edilebilir.
- Keşif worker'ı yerel saate göre 19:00–07:00 arasında, ayrıca admin bakım modu açıkken (zamanlayıcı aralıkları ve günlük sınırlar: `server/AGENT.md` "Discovery session schedule"), yalnızca SQLite `spreadsheet_sources` allowlist'indeki kaynakları tarar. Kaynak başına değişiklik zamanı ve kullanılan aralık karşılaştırılır; değişmemiş dosya CSV olarak yeniden indirilmez.
- Tarama sıklığı 30 dakika–48 saat aralığında uyarlanır; gecelik 20 kaynak, çevrim başına 3 kaynak, 10 AI isteği ve 50.000 tahmini token üst sınırı vardır.
- Snapshot'lar ham hücre değerlerini değil satır hash'lerini ve aggregate sayımları saklar. Claude'a ham satırlar gönderilmez; şema başlıkları güvenilmeyen girdi sayılır. Özel rapor yalnızca katalogdaki kolon önkoşulları doğrulanınca çağrılır.
- Gece worker'ı öneri ve bildirim üretebilir ancak kaynak kodu değiştirmez, kod/komut çalıştırmaz veya commit/push/deploy yapmaz. Admin bakım modundaki self-patch yalnızca onaylı SQLite davranış/playbook kayıtlarıdır; kaynak kodu otomatik değiştirme yetkisi değildir.

| İş | Önce bak | Kritik sınır |
|---|---|---|
| API, admin erişimi, sohbet | `server/src/nora/api/` | IP denetimini ve kamu/admin yanıt farkını koru |
| Model, araçlar, posta, profil, Drive çıktıları | `server/src/nora/modules/conversations/`, `server/src/nora/adapters/` | İçerik ve kimlik bilgisini loglara/harici çağrılara taşımama; çıktıyı yalnızca kullanıcı isterse oluştur |
| Gece değerlendirmesi ve rapor | `server/src/nora/modules/planning/` | Rapor/plan uygulama yetkisi değildir |
| Bakım modu | `server/src/nora/modules/administration/maintenance_mode.py`, `tests/administration/test_maintenance_mode.py` | Yönetim uçları admin-only; kamu durumu yalnızca mesaj ve etkinlik |
| Arayüz | `server/src/nora/web/static/index.html` | Güvenilmeyen metni `textContent` ile göster; admin paneli sunucuda kaldırılır |
| Apps Script | `gas_project/AGENT.md`, sonra `gas_project/src/` | Kullanıcı Sheet'lerine yazma yok (yalnızca okuma); stabil Web App deployment'ı; dağıtım izni için bkz. "GAS projesi ve ajan optimizasyonu" |
| İç analiz/iş planlama yöntemi | `directives/INTERNAL_ANALYSIS.md` | Ham düşünce zinciri değil; özet, kanıt, varsayım, güven ve maliyet kaydı |
| Veri/kişi/posta kuralları | `directives/` | İlgili yönergeyi oku; alıcı ve veri kapsamını genişletme |
| Testler | `tests/AGENT.md` | Yerel sunucuyu başlatmadan `TestClient` ve geçici DB kullan |

## Kullanıcı kararları ve tekrarlayan tuzaklar

- Kullanıcı, geliştirme fikirlerinin `workspace/agentic_reviews/` altında tekil ve numaralı Markdown dosyaları olarak saklanmasını; dosyanın fikir ve durum için tek kaynak olmasını istedi. Büyük işler için sınırlı planlar `workspace/agentic_plans/` altındadır; denetimsiz kaynak değişikliği ve yayına çıkış yoktur.
- Nora yalnızca açık kullanıcı talebiyle yeni analiz Sheet/Docs dosyalarını sabit çıktı klasöründe oluşturabilir. Var olan Drive dosyalarına yazamaz; paylaşım varsayılan kapalıdır ve yalnızca doğrulanmış kurum içi kişiye açık istekle verilir (Sheet düzenleyici, Docs görüntüleyici).
- Admin panelinde Sheet kaydı için tam Spreadsheet ID, açıklama ve isteğe bağlı dosya sahibi bilgisi alınır. GAS bu tek ID'yi açarak dosya adını ve sekme metadata'sını alır; içerik kaydetme sırasında okunmaz. Doğrulanan kaynak, bütün sohbet kullanıcıları için salt-okunur allowlist'e girer. Kayıt kaldırıldığında erişim geçmişi `revoked` kabul edilir. Tüm Drive veya paylaşılan dosyaların keşfi devre dışıdır.
- Kaynak birimi ve kişi defterindeki unvan/birim/çalışma alanları dosya sahibinden bağımsızdır; analiz bildirimlerinin yönlendirmesi iş birimi ve doğrulanmış temas kaydına dayanır. Geçici kişi kayıtları `isTemporary` ile işaretlenip admin panelinden kaldırılabilir.
- Bakım kalıcı manuel kip veya zaman aralığı olabilir. Normal kullanıcı bakımdaysa `503` ve bakım mesajı alır; admin sohbeti açık kalır. Bakım, Python sürecini kapatmak değildir.
- Yerel sunucunun `7000` portundaki mevcut örneğini kullanıcı açıkça istemeden başlatma, durdurma veya yeniden başlatma. Testleri ayrı süreçle ve geçici kaynaklarla yürüt. İstisna: 2026-12-04'te operatör canlı test için yerel API/worker başlatmayı ve GAS dağıtımını onayladı; ayrıntı ve yöntem `server/AGENT.md` ve `gas_project/AGENT.md` içinde. Bakım/keşif modunu test sonunda eski haline getir; operatör uzun keşif oturumu için açık bırakmışsa kapatma.
- 2026-12-04'te operatör aşama 0-3 commit'ini istedi (`e82165b`, mesaj İngilizce yazıldı; kural Türkçe, sonraki commit'leri Türkçe yaz). Commit mesajlarını Türkçe, kısa ve oturumdaki geliştirmeleri özetleyecek biçimde yaz. Repo post-commit hook'u upstream varsa push dener. Kullanıcı açıkça istemedikçe commit/push çalıştırma; inceleme için değişiklikleri çalışma ağacında bırak. GAS dağıtımı bu kuralın istisnasıdır (aşağıdaki bölüm).
- Geçici API anahtarı, kaynak kodu üçüncü taraf AI servisine göndermek veya otonom kod çalıştırmak için izin sayılmaz.
- Yeni kişisel bilgi, e-posta gövdesi, sır veya ham hata ayrıntısını rapor/telemetriye ekleme.

## GAS projesi ve ajan optimizasyonu (operatör kararı, 2026-12-04)

- `gas_project/` ajanın kendi optimizasyon alanıdır. Operatör `gas_project/deploy.ps1`'i geliştirme (agentic) oturumlarına bağladı: bu oturumlarda GAS kodunu geliştirebilir, test edebilir (`npm test`) ve `deploy.ps1` ile mevcut deployment'ı ayrıca onay istemeden güncelleyebilirsin. clasp oturumu/hesap kullanımı için `gas_project/AGENT.md`'ye bak. Yeni deployment oluşturma, script ID veya deployment ID değiştirme, script property ayarlama bu iznin dışındadır.
- Değişmeyen sınır: GAS **kullanıcıların Sheet/Drive dosyalarına asla yazmaz**, yalnızca okur; yazma yalnızca Nora'nın kendi oluşturduğu çıktı/yönetim/log dosyalarında olabilir. Dağıtım izni bu kuralı gevşetmez; yazma yolu açan veya kullanıcı dosyası ID'si alan araç eklenmez.
- Hedef yön: ham veriyi çekmek yerine GAS içinde analiz betiği çalıştırıp küçük, ham hücre içermeyen sonuç almak (toplam, sayı, aralık, son dolu sütun vb.); sonuçlar `knowledge_notes` hafızasına ölçülmüş gerçek olarak yazılır. Doğrulanmış betik kataloğu (önkoşul, parametre ve çıktı şeması); yeni betik geçici değil kalıcı modüldür (`gas_project/src/modules/`, test + dağıtım) ve `dynamic/` klasörü yoktur. İleride ajanın kendisi ihtiyacına göre betik yazıp yerleştirecek, dağıtacak ve kullanacak; bunun için daha güçlü bir model (Claude Sonnet/Opus) entegre edilmesi planlı. **Bugünkü arka plan modeli (Gemini) bu yeteneği kullanmaz:** gece worker'ı ve çalışma zamanı ajanı kod yazmaz, dağıtmaz; yetkiyi o entegrasyon ve operatör kararıyla ayrıca aç.
- Uygulandı: salt-okuma analiz betikleri `matrix_summary` ve `long_table_summary` (GAS `analysis_scripts.js`); keşiften sonra `knowledge_analysis` işi profile göre uygun sekmede çalıştırır, sonucu `analysis:*` sistem notu olarak hafızaya yazar ve sohbet kaynak aramasında `measuredFacts` olarak sunulur. - GAS yetenekleri geliştirme fikirlerine dahildir: `build_idea_discovery_context` `gasCapabilities` (katalog betik adları, ne ölçtükleri, uygun/güncel analizli/bekleyen/betiği olmayan büyük sekme sayıları) ve `gas:large_tab_without_script` sinyalini ekler (bekleyen analiz yalnızca kapsam sayısıdır, sinyal değildir); yalnızca sayı ve katalog metni gider, kaynak adı/kimliği ve kaynak kodu harici modele verilmez.

## Tablo şekilleri: puantaj ve mesai matrisi

- Puantaj ve mesai matris biçimindedir: başlık satırı 1; A–L personel özlük (statik) alanları, **M sütunundan itibaren tarih sütunları**. Mesai matrisi puantajla aynı sütun düzenine sahiptir. Şu an yaklaşık 500 tarih sütunu var, proje yarı yolda olduğu için yaklaşık 1.000'e büyümesi beklenir (günler sağa eklenir); matris satırı yaklaşık 350 personeldir. Ham puantaj ise uzun tablodur (yaklaşık 35 bin satır × 10–15 sütun) ve hem dikey hem yatay büyüyebilir.
- Bu düzen sabit koda gömülmemelidir: ajan statik/tarih sütun sınırını başlıklardan (tarih deseni) kendisi keşfedip zamanla güncellemeli, okuma aralığını (satır/sütun şeridi) tablonun şekline ve büyüme yönüne göre hafızasından seçmelidir. Profil artık sekme adına bakmadan çalışır: tek hücre bütçesiyle (satır×sütun ≤ 250.000) satır bloğu × sütun şeridi planlanır (2.000 sütuna kadar), başlığı tarih olan ardışık sütunlar (≥7) tek `tarih sütunları` serisine indirgenir (ilk/son tarih, gün sayısı, son dolu gün); statik/tarih sınırı her keşifte yeniden bulunur. GAS `matrixLayout` (yalnızca `IdariKadro`/`Mesai_Puantaj`, 12 sütun) adla bağlı metadata'dır; profil kullanmaz ama sohbet ajanı tarih sütunu aralığı için kullanır (`agent_engine`, kayıt defteri araması), bu yüzden silme. Artımlı okuma: yalnızca satır eklenen, tarih serisi olmayan uzun tablolarda eklenen satırlar okunup kayıtlı profile eklenir (son tam okumadan 7 gün sonra veya admin "tam yenile" ile baştan okunur). Matris sekmeleri her zaman tam okunur: günler mevcut satırlara yazılarak dolduğu için artımlı okuma bunu kaçırır, zaten 1–2 çağrıdır. Büyüme yönü (`growth`: rows/columns/both, eklenen sayılar) profile ve sekme bağlam metnine yazılır. Hücre bütçesi (250.000) çağrı güvenliğidir, veri sınırı değil; yoğun ham veriyi okumak yerine GAS içinde çalışan analiz fonksiyonlarıyla ihtiyaca yönelik sorgula. Ölçüm: çağrı süresi büyük ölçüde sabit (`openById` ≈ 4–5 sn), satır sayısına zayıf bağlı; 2.500 satır × 18 sütun ≈ 11 sn.

## Bu rehberi güncelle

- Erişim, veri izinleri, posta/yayın politikası veya worker davranışı değişince ilgili kuralı ve alt rehberi eşleştir.
- Yeni modül eklenince görev tablosunu ve sahip dizindeki rehberi güncelle; `workspace/` içine rehber koyma, runtime verisiyle karıştırma.
- Doğrulanmamış davranışı gerçek gibi yazma. Çözülen sorunları silmek yerine karar/öğrenim olarak kısa biçimde koru.
