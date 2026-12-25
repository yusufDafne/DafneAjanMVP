# Uygulanan Planlar — Geliştirme Geçmişi

Bu dosya tamamlanıp doğrulanmış mini planların içeriklerini geçmiş olarak saklar. Birleştirme tarihi: 2026-12-01.

## 01 — Kalıcı keşif durumu

- **Amaç:** Her kayıtlı Sheet/sekme için son başarılı tarama, sonraki tarama, içerik parmak izi ve durum bilgisini ortak SQLite veritabanında tutmak.
- **Kapsam:** Mevcut `DATABASE_PATH`; kaynak/sekme kimliği; şema sürümü; hata ve güncelleme zamanları.
- **Kabul ölçütü:** Uygulama yeniden başlatıldığında tarama geçmişi korunur; modül başına yeni veritabanı açılmaz.
- **Durum:** Uygulandı

## 02 — Gerçek kullanılan aralık metadata’sı

- **Amaç:** Sekmenin ayrılmış satır/sütun sayısı yerine gerçekten dolu aralığını ve dosya değişim zamanını kullanmak.
- **Kapsam:** Allowlist’teki Sheet metadata’sına `lastRow`, `lastColumn` ve sağlayıcı değişim zamanı eklemek.
- **Kabul ölçütü:** Boş biçimlendirilmiş hücreler tarama boyutunu şişirmez; eski metadata yanıtları uyumluluğunu korur.
- **Durum:** Uygulandı

## 03 — İçerik ve şema parmak izleri

- **Amaç:** Değişmeyen tabloları yapay zekâya yeniden yorumlatmamak.
- **Kapsam:** Sunucu tarafında başlık ve satır hash’leri; ham hücre verisi loglanmaz veya saklanmaz.
- **Kabul ölçütü:** Aynı içerik aynı fingerprint’i üretir; şema değişimi içerik değişiminden ayrılır.
- **Durum:** Uygulandı

## 04 — Artımsal fark analizi

- **Amaç:** Yeni taramayı son başarılı snapshot ile karşılaştırmak.
- **Kapsam:** Eklenen/silinen/değişen satır sayıları, başlık ve boyut değişimleri; güvenilir bir satır anahtarı yoksa kesin satır eşleştirmesi iddia etmemek.
- **Kabul ölçütü:** Değişiklik olmayan tarama AI çağrısı üretmez; değişiklik özeti kanıta dayalıdır.
- **Durum:** Uygulandı

## 05 — Kaynağa göre dinamik tarama sıklığı

- **Amaç:** Sık değişen kaynakları daha sık, kararlı kaynakları daha seyrek taramak.
- **Kapsam:** Kaynak başına alt/üst aralık, son değişiklik zamanı, başarılı ve hatalı taramaya göre aralık güncelleme.
- **Kabul ölçütü:** Aralıklar tanımlı sınırlar içinde kalır; API/GAS hataları sıklığı artırıp istek fırtınası oluşturmaz.
- **Durum:** Uygulandı

## 06 — İzin ve tarama sınırları

- **Amaç:** Arka plan keşfini yalnızca yönetici tarafından kaydedilmiş kaynaklarla sınırlamak.
- **Kapsam:** Her GAS çağrısından hemen önce SQLite izin kontrolü; azami sekme, hücre, süre ve eşzamanlı iş sınırları.
- **Kabul ölçütü:** İzin kaldırılan kaynağa istek gönderilmez; sınır dışı kaynak açık hata ile ertelenir.
- **Durum:** Uygulandı

## 07 — Genel sekme profili

- **Amaç:** Dosya adına veya Spreadsheet ID’ye bağlı olmayan şema özeti üretmek.
- **Kapsam:** Başlıklar, dolu satır/sütun sayısı, boşluk/tekrar özeti ve tarih alanı aralıkları.
- **Kabul ölçütü:** Profil her allowlist Sheet’te çalışır; ham satırlar modele veya loga gönderilmez.
- **Durum:** Uygulandı

## 08 — Özel rapor seçimi

- **Amaç:** Genel profil yeterli değilse uygun ve doğrulanmış rapor aracını seçmek.
- **Kapsam:** Raporun sekme/başlık önkoşulları ve çıktı şeması; kayıtlı kaynak izinleri aynen uygulanır.
- **Kabul ölçütü:** Özel rapor yalnızca gerçek metadata eşleşirse çalışır; yoksa genel analiz kullanılır.
- **Durum:** Uygulandı

## 09 — Gece modeli kota bütçesi

- **Amaç:** Gece keşfinin ücretsiz kota ve sohbet trafiğiyle yarışmasını önlemek.
- **Kapsam:** Model başına mevcut kota yönlendiricisi, gece istek/token üst sınırı ve düşük maliyetli model tercih sırası.
- **Kabul ölçütü:** Kota dolunca iş güvenli biçimde bekler; süresiz fallback veya sonsuz üretim olmaz.
- **Durum:** Uygulandı

## 10 — Gece keşif döngüsü

- **Amaç:** Tanımlı gece penceresinde yalnızca zamanı gelen kayıtlı kaynakları keşfetmek.
- **Kapsam:** Her çevrimde sınırlı sayıda kaynak; sohbet ve diğer worker’lara öncelik.
- **Kabul ölçütü:** Gece penceresi dışında tarama yapılmaz; döngü sonraki zamanını SQLite durumundan hesaplar.
- **Durum:** Uygulandı

## 11 — Kesinti sonrası güvenli devam

- **Amaç:** Yeniden başlatma veya GAS hatasında tamamlanan işi tekrar etmemek ve kaybetmemek.
- **Kapsam:** Tarama lease’i, adım durumu, sınırlı retry/backoff ve tamamlanmış snapshot checkpoint’i.
- **Kabul ölçütü:** Başarısız tarama eski snapshot’ın üzerine yazmaz; worker tekrar başlayınca kaldığı kaynaktan devam eder.
- **Durum:** Uygulandı

## 12 — Doğrulanmış değişiklikleri yorumlama

- **Amaç:** Yalnızca anlamlı değişiklikleri Gemini’ye kısa ve kanıtlı bağlamla yorumlatmak.
- **Kapsam:** Güvenli değişiklik özeti, tarih/kolon kanıtı, varsayım ve güven seviyesi.
- **Kabul ölçütü:** Ham kişi/iş satırı, e-posta, sır ve kaynak kodu prompt’a eklenmez; değişiklik yoksa çağrı yapılmaz.
- **Durum:** Uygulandı

## 13 — Bulgudan mini plan üretimi

- **Amaç:** Doğrulanmış ve uygulanabilir bulguları ayrı mini geliştirme planlarına dönüştürmek.
- **Kapsam:** Problem, kanıt referansı, sınırlı kapsam, beklenen sonuç, kabul kriterleri ve uygulama riski.
- **Kabul ölçütü:** Belirsiz veya spekülatif bulgudan plan çıkarılmaz; hiçbir plan kodu kendisi uygulamaz.
- **Durum:** Uygulandı

## 14 — Plan tekrarını önleme

- **Amaç:** Aynı değişiklik ve çözümlenmemiş bulgu için her gece yeni dosya oluşturmamak.
- **Kapsam:** Normalize edilmiş bulgu fingerprint’i, açık/çözüldü/yeniden açıldı durumları ve plan geçmişi.
- **Kabul ölçütü:** Aynı fingerprint etkin plan varken ikinci plan açmaz; yeni kanıt varsa geçmişi ilişkilendirir.
- **Durum:** Uygulandı

## 15 — Admin bulgu kuyruğu

- **Amaç:** Yeni bulguları önce yerel SQLite kuyruğuna ve admin görünürlüğüne sunmak.
- **Kapsam:** Önem, kaynak, kanıt özeti, zaman ve bildirim durumu.
- **Kabul ölçütü:** Bildirim tekrarı tekilleştirilir; admin kuyruğu mail gönderme izni sayılmaz.
- **Durum:** Uygulandı

## 16 — Doğrulanmış alıcı ve e-posta politikası

- **Amaç:** Bulguların yanlış kişiye veya onaysız biçimde gönderilmesini önlemek.
- **Kapsam:** Mevcut kişi/owner kayıtları, bildirim türü allowlist’i ve mevcut e-posta onay politikası.
- **Kabul ölçütü:** Doğrulanmış alıcı ve izinli otomasyon yoksa yalnızca admin kuyruğunda kalır.
- **Durum:** Uygulandı

## 17 — Admin keşif durumu

- **Amaç:** Worker, tarama sıklığı, kaynak başına son/sonraki tarama ve hataları görünür kılmak.
- **Kapsam:** Admin-only durum API’si; hassas hücre verisi ve sır gösterilmez.
- **Kabul ölçütü:** Durum yalnızca doğrulanmış admin tarafından okunur; worker kapalıysa açıkça gösterilir.
- **Durum:** Uygulandı

## 18 — GAS rapor kabiliyeti kataloğu

- **Amaç:** Genel profiler ve özel raporların hangi veri şemasında kullanılabildiğini kataloglamak.
- **Kapsam:** Rapor adı, zorunlu kolonlar, çıktı şeması, satır sınırı ve read-only davranış.
- **Kabul ölçütü:** Kaynak ID’si veya dosya adı koda hardcode edilmez; canlı dağıtım açık onay olmadan yapılmaz.
- **Durum:** Uygulandı

## 19 — Keşif ve plan testleri

- **Amaç:** İzin, incremental diff, adaptive cadence, retry, quota ve plan tekilleştirmesini regresyona karşı korumak.
- **Kapsam:** Geçici SQLite ve mocked GAS/Gemini; gerçek servis çağrısı yok.
- **Kabul ölçütü:** Tüm yeni davranışlar hedefli testlerle doğrulanır; mevcut tam Python/GAS testleri geçer.
- **Durum:** Uygulandı

## 20 — Operasyon, dokümantasyon ve commit sınırı

- **Amaç:** Gece keşfi, AgentPlans ve yeniden başlatma prosedürünü operatör için açık tutmak.
- **Kapsam:** Rehberler, başlangıç betiği kullanımı ve commit sırasında `AgentPlans/` dosyalarını dışarıda bırakma.
- **Kabul ölçütü:** `AgentPlans/` `.gitignore` ile gizlenmez; plan dosyaları commit edilmez.
- **Durum:** Uygulandı

## 21 — E-posta talep değerlendirmesi

- **Amaç:** Gelen kurum içi e-postanın istenen sonucunu işleme başlamadan belirlemek.
- **Kapsam:** E-posta amacını ve beklenen çıktıyı değerlendir; talep değilse uygun biçimde yanıtla.
- **Kabul ölçütü:** Her işleme normal kullanıcı araçlarıyla yürütülür; yönetici yetkisi verilmez.
- **Durum:** Uygulandı

## 22 — Eksik bilgi için netleştirme

- **Amaç:** Belirsiz taleplerde yanlış varsayımla işlem yapılmasını önlemek.
- **Kapsam:** Sonucu değiştirebilecek eksik bilgi varsa tek, açık netleştirme sorusu gönder.
- **Kabul ölçütü:** Gerekli bilgi eksikken Nora sonucu uydurmaz veya işi tamamlandı göstermez.
- **Durum:** Uygulandı

## 23 — Araç ve izin doğrulaması

- **Amaç:** E-posta talebinin yalnızca mevcut yetenek ve onay sınırlarında yürütülmesini sağlamak.
- **Kapsam:** Normal kullanıcı araçları, kayıtlı kaynak allowlist'i ve mevcut onay kuralları.
- **Kabul ölçütü:** Tamamlanma iddiası araç sonucuyla doğrulanır; bekleyen onay açıkça belirtilir.
- **Durum:** Uygulandı

## 24 — Açık durum geri bildirimi

- **Amaç:** E-posta sahibine talebin sonucunu ve gereken sonraki adımı anlaşılır biçimde bildirmek.
- **Kapsam:** Tamamlanan, bekleyen onay ve kullanıcıdan bilgi gereken durumları ayır.
- **Kabul ölçütü:** Yanıt yalnızca doğrulanmış sonuçları içerir ve eylemin mevcut durumunu açıklar.
- **Durum:** Uygulandı

## 25 — Gizlilik korumalı yetenek planı

- **Amaç:** Nora'nın yetenek veya erişim açığını kullanıcıya dürüstçe bildirip üst-agent incelemesine taşımak.
- **Kapsam:** E-posta gövdesini kopyalamadan gerekçe, sınırlı kapsam ve kabul ölçütleriyle mini plan oluştur.
- **Kabul ölçütü:** Yalnızca başarıyla kaydedilmiş plan bildirilir; planın uygulanmadığı açıkça belirtilir.
- **Durum:** Uygulandı

> Sonraki politika güncellemesi: uygulanmış planların bu birleşik geçmiş dosyasında tutulmasına ve bu dosyanın commit edilmesine izin verilir. Bekleyen/uygulanmamış bağımsız plan dosyaları commit dışı kalır.

## 26 — Tekil İşlem ve Denetim Kaydı

# Tekil İşlem ve Denetim Kaydı

**Tarih:** 2026-12-03

**Karar:** Agentic ve diğer Nora işlemlerinin kalıcı, sorgulanabilir denetim kaydı SQLite `operation_events` tablosunda tutulur. `audit_logs.jsonl` yeni birincil kayıt sistemi değildir; geçiş için kaynak olarak korunur ve SQLite'tan ayrıca üretilen dışa aktarımlar dışında kullanılmaz.

## Gerekçe

- SQLite; mod, iş kimliği, tarih, bileşen, durum, sağlayıcı/model, deneme, süre, hata ve bildirim sonucunu filtreli sorgulama ve tarih bazlı saklama için uygun tutar.
- JSONL dosyaları tekrar oynatma ve merkezi zaman çizelgesi için parçalanmış olay biçimine dönüşebilir; atomik yazma, SQLite kadar kolay saklama, indeksleme ve idempotent aktarım sağlamaz.
- Birden fazla çalışan işlem, JSONL dosyasına yarışmadan yazabilir fakat dosya artar, rotasyon ve silinmiş kayıtların izlenmesi ek işlem gerektirir.
- Prompt, model çıktısı, e-posta gövdesi, API anahtarı ve ham kişisel veri operasyon kaydına dahil edilmemeli. Mevcut `audit_logs.jsonl` içindeki hassas alanlar aktarılmadan önce redakte edilmelidir.

## Karar

1. `operation_events` tekil denetim kaydı kaynağıdır.
2. `audit_logs.jsonl` eski kayıtların geçiş kaynağı olarak korunur; yeni olaylar buraya yazılmaz.
3. Yeni agentic çalışmalarda her olayın:
   - `mode`,
   - `run_id`,
   - `attempt_no`,
   - `component`,
   - `operation`,
   - `status`,
   - `provider`,
   - `model_name`,
   - `duration_ms`,
   - `error_type`/`error_code`,
   - `retry_decision`,
   - `notification_status`,
   - UTC/sistem zamanı,
   - güvenli kaynak kimliği

   alanlarını taşıyan kayıt oluşturulsun.
4. JSONL formatında yalnızca sınırlı dışa aktarma yapılacaksa kayıtlar SQLite'tan üretilsin; dosya ayrı bir gerçek kaynak olmasın.

## Kapsam

- `AgentEngine.audit()` çağrılarının yeni ortak olay kaydıyla uyumlu şekilde kaydedilmesi.
- Operasyon, e-posta, sohbet, hatırlatma, bakım, gece değerlendirmesi ve arka plan işleri için event adı/iş türü sözleşmesi.
- Mevcut `audit_logs.jsonl` kayıtlarının en iyi çabayla ve idempotent biçimde SQLite'a aktarılması.
- Kaynak türü ve kararlı kaynak kimliğiyle tekrar aktarımda çoğaltmayı önleme.
- Ham veya hassas alanların aktarılmaması; yalnızca güvenli metadata ve redakte edilmiş özet.
- Geçmiş gece kayıtlarını `legacy_unknown` modunda ve boş `run_id` ile işaretleme.
- 90 gün saklama hedefi, 200.000 olay tavanı ve gerçek en eski kayıt tarihini görünür tutma.
- Yönetici panelinde mod, iş kimliği, bileşen, işlem, tarih ve durum filtrelerinin ortak kullanılması.
- Tek bildirim sonucu ve bildirim denemelerinin ayrı/güvenli kayıtlarla izlenmesi.

## Geçiş yaklaşımı

1. Ortak şema migrasyonu uygulanır ve AgentEngine audit olayları SQLite'a yazılır.
2. Mevcut JSONL kayıtlarının son 90 güne ait uygun metadata'sı aktarılır; `source_key` ve aktarım işareti tekrar aktarımı önler.
3. E-posta, prompt ve ham kişisel veri taşınmadığı; olay sayısı, zaman ve durumların uyduğu testlerle ve aktarım özetiyle doğrulanır.
4. Aktarım doğrulanana kadar JSONL kaynak dosyası değiştirilmez/silinmez.
5. Yeni kayıtlar JSONL'e yazılmaz; dosya yalnızca eski kaynak kaydı olarak korunur.
6. Gerekli bir JSONL dışa aktarımı SQLite olaylarından üretilir.

## Kabul ölçütleri

- Tüm yeni agentic işler SQLite'ta tek, filtrelenebilir işlem zaman çizelgesinde görünür.
- Aynı işin adımları `run_id` ile ilişkilidir; gece denemeleri `attempt_no` ile ayrılır.
- Aynı JSONL kaydı birden fazla aktarımda çoğalmaz.
- E-posta gövdesi, prompt, model çıktısı, API anahtarı veya ham kişisel veri operasyon kaydına yazılmaz.
- Geçmiş dosyadaki belirsiz mod ve iş kimliği tahmin edilmez; `legacy_unknown` / boş kimlik kullanılır.
- Geçmiş JSONL veya haftalık kayıtlar aktarılmadan silinmez.
- Yönetici paneli mod, iş kimliği, bileşen, tarih ve duruma göre sorgulama yapabilir.
- Gece değerlendirmesi başarısızsa yalnızca hata meta verisi ve tek terminal bildirimi kaydedilir.
- Hedefli testler JSONL aktarımı, redaksiyon, idempotency, saklama ve filtreleri doğrular.

## Uygulanmayanlar

- Bu plan mevcut JSONL dosyasını otomatik silmez.
- Ham sohbet mesajları, e-posta gövdeleri veya model çıktıları SQLite'a taşınmaz.
- Eski çalışma kayıtları geriye dönük değiştirilmez.
- Tarih veya kullanıcı tarafından operatör eylemi olmadan aynı gece başarısız çalışması yeniden başlatılmaz.

**Durum:** Uygulandı ve hedefli Python testleriyle doğrulandı. DB migrasyonu uygulama başlangıcında otomatik çalışır; mevcut yerel DB'de güvenli aktarım da doğrulanmıştır. Legacy JSONL kaynağı silinmedi.

## 27 — Keşif sonrası kalite seansı: not ve açıklama doğrulaması

- **Amaç:** Admin'in elle yazdığı tablo açıklaması, birim bilgisi ve sayfa/tablo notlarının gerçek sayfa adları ve sütun başlıklarıyla tutarlılığını keşiften sonra denetlemek.
- **Kapsam:** Yalnızca metadata (sayfa adı, başlık); ham hücre değeri ve AI çağrısı yok. `monitoring/note_quality.py`, `knowledge_quality` kuyruk işi, `DiscoverySessionScheduler` zinciri, admin hafıza kartı.
- **Uygulama:** Kalite seansı yalnızca son `sheet_template_index` işi `completed` olduktan sonra ve keşif modu (bakım/çalışma saati kuralları) açıkken kuyruğa girer; günlük üst sınır 4. Var olmayan sayfaya bağlı not (`missing_tab`, ad değişmiş olabilir ipucuyla), sayfa/başlıklarda bulunmayan ifade (`unknown_reference`) ve notun son düzenlemesinden sonra başlık yapısı değişen sayfa (`stale_structure`) `quality_finding` notu olarak yazılır. Notlar otomatik değişmez; bulgu admin panelinde ilgili notun yanında gerekçesiyle görünür, "Geçerli" işaretlenen veya not düzenlenince çözülen bulgu aynı metin için yeniden üretilmez. Şüpheli notlar ajanın bağlamında `suspect` gerekçesiyle gelir (sabit ağırlık puanı yok). Kaynak başına `quality_stats` notu ve iş sonucu yeni/çözülen/açık/geçerli sayısı ile AI çağrı/token bütçesini (0/0) taşır. Admin panelinde canlı seans akışı ve "Kalite modu" göstergesi eklendi.
- **Doğrulama:** `tests/monitoring/test_note_quality.py`, `tests/planning/test_discovery_session.py`, `tests/api/test_session_activity.py` geçti.
- **Kabul ölçütü notu:** Çelişki kontrolü yalnızca tırnak içi ifadelere ve "X sütunu" kalıbına bakar; anlamsal çelişki ve "aynı tablo için çelişen iki not" ile "sorgu sonuçsuz kaldı" sinyali ayrı bir AI incelemesi gerektirir ve uygulanmadı.
- **Durum:** Uygulandı

## 28 — GAS istek optimizasyonu (kısmen) ve sütun şeridi / tarih serisi profili

- **Amaç:** Değişmeyen kaynakları atlamak, batch'i ölçüme göre büyütmek ve 100 sütunluk kör noktayı kapatarak geniş puantaj/mesai matrislerini (A–L özlük, M'den tarihler) ve uzun puantaj tablosunu doğru profillemek.
- **Uygulama:** Admin keşfi dosya zamanı + sekme imzası + kayıtlı profil aynıysa kaynağı atlar (`fullRefresh` ile zorlanır; atlanan sayı/neden iş sonucunda). Profil çağrıları tek hücre bütçesinden (250.000) satır bloğu × sütun şeridi olarak planlanır (`_profile_plan`, varsayılan 2.500 satır, 2.000 sütuna kadar). GAS `sheet_profile_batch` `startColumn`/`columnCount` ve `timingMs` taşır. Başlığı tarih olan ardışık ≥7 sütun, sekme adına bakmadan tek `tarih sütunları` serisine indirgenir (ilk/son tarih, gün sayısı, son dolu gün); seri sütunu günlük büyümede uyumsuzluk üretmez. GAS @40 dağıtıldı.
- **Ölçüm:** Çağrı süresi büyük ölçüde sabit (`openById` ≈ 4–5 sn); 500→5.000 satır çağrı süresini yalnızca 1–2 sn artırdı. 30.592 satırlık sekme 62 yerine 13 çağrı. Gerçek 399×499 matris tek çağrıda ≈12 sn'de, tarih serisi 2025-09-01–2026-12-31 (487 gün, son dolu 2026-12-03) olarak profillendi; önceden yalnızca ilk 100 sütun görünüyordu.
- **Doğrulama:** `tests/monitoring/test_sheet_discovery.py`, `tests/monitoring/test_source_context_index.py`, GAS `npm test` (54) geçti.
- **Uygulanmayanlar:** Çok sekmeli tek çağrı, sekme düzeyinde imza, paralellik; artımlı (yalnızca yeni şerit/blok) okuma ve büyüme yönünün hafızaya yazılması; `matrix_summary`/`long_table_summary` betik kataloğu; fikir bağlamına GAS yetenek özeti. Deneme anahtarının iptali operatörde.
- **Durum:** Uygulandı (kapsamdaki profil/okuma yolu)

## 29 — Artımlı profil okuma ve büyüme yönü hafızası

- **Amaç:** Değişen kaynakta tabloyu baştan okumak yerine yalnızca eklenen kısmı okumak; tablonun büyüme yönünü hafızada tutmak.
- **Uygulama:** Sütun sayısı/başlıkları aynı, satır sayısı artmış, tarih serisi olmayan tablolarda yalnızca yeni satırlar şerit/blok planıyla okunur ve kayıtlı profile eklenir (`merge_profile_increment`); yapı uyuşmazsa aynı çalışmada tam okumaya döner. Son tam okumadan 7 gün sonra veya `fullRefresh` ile tam okuma yapılır. Matris (tarih serili) sekmeler her zaman tam okunur; çünkü günler mevcut satırlara yazılarak dolar ve artımlı okuma bunu kaçırır (zaten 1–2 çağrı). Profil `growth` (rows/columns/both, eklenen sayılar) ve `fullProfiledAt` taşır; bağlam metninde "Son büyüme yönü" görünür. İş sonucunda `incrementalTabs`/`fullTabs`.
- **Bilinen sınır:** Mevcut satırların sonradan düzenlenmesi artımlı okumada görülmez; boş/hata sayıları kayıtlı orandan geri çıkarıldığı için küçük yuvarlama sapması olur. Haftalık tam okuma bunu sıfırlar.
- **Doğrulama:** `tests/monitoring/test_sheet_discovery.py` (artımlı sonuç tam okumayla aynı; başlık değişimi, eski tam okuma ve matriste tam okumaya dönüş).
- **Durum:** Uygulandı

## 30 — GAS analiz betikleri: `matrix_summary` ve `long_table_summary`

- **Amaç:** Yoğun tablolarda ham veri çekmek ve AI'a vermek yerine analizi GAS içinde çalıştırıp küçük, ham hücre içermeyen sonucu hafızaya yazmak.
- **Uygulama:** GAS `sheets.matrix_summary` (başlıklardan tarih serisini bulur; satır sayısı, dolu hücre, değer türleri, toplam/min/max, kısa kod sıklığı, son dolu gün, boş günler, son günler ve aylık özet) ve `sheets.long_table_summary` (sütun başına boş/tür/aralık/çeşitlilik, düşük çeşitlilikli sütunlarda kod sıklığı, isteğe bağlı aylık satır/toplam). Salt okuma, çağrı başına 1.000.000 hücre sınırı. Python `analysis_scripts.py` betiği sekme profilinden seçer (tarih serisi → matris, ≥1000 satır → uzun tablo), sonucu `analysis:<betik>:<sekme>` notu yazar, dosya zamanı ve betik sürümü aynıysa atlar; `knowledge_analysis` işi keşif sonrası zincire bağlandı (günlük 4, çalışma başına ≤12 çağrı). Sohbet kaynak araması sonuca `measuredFacts` satırları ekler. Admin panelinde seans akışı etiketi eklendi. GAS @41 dağıtıldı.
- **Ölçüm (gerçek veri):** 400×499 matris ≈12 sn (son dolu gün 2026-12-03, 341 personel satırı, 16 aylık özet, ≈2,8 KB sonuç); 30.592×18 uzun tablo ≈46 sn (≈5,6 KB sonuç).
- **Doğrulama:** GAS `npm test` (58), `tests/monitoring/test_analysis_scripts.py`, `tests/planning/test_discovery_session.py`; tüm Python testleri (338) geçti. Eskiyen iki test (`test_critical_notifications`, `test_agent_identity_email`) güncel davranışa göre düzeltildi.
- **Uygulanmayanlar:** Betik kataloğunun fikir üretimi bağlamına yetenek özeti olarak girmesi; `src/dynamic/` klasörü ve betik taslağı akışı (operatör kararıyla kaldırıldı; yeni betikler kalıcı modül); mesai-puantaj çapraz kontrolü; sohbet aracı olarak doğrudan çağrı (yalnızca hafıza yoluyla).
- **Durum:** Uygulandı

## 31 — Fikir bağlamına GAS yetenek özeti

- **Amaç:** Fikir üreticisinin hangi GAS analiz betiklerinin var olduğunu ve nerede eksik kaldığını bilmesi.
- **Uygulama:** `build_idea_discovery_context` yeni `gasCapabilities` alanı taşır: betik kataloğu (`SCRIPT_CATALOG`: ad ve ne ölçtüğü) ve kapsam sayıları (`capability_coverage`: uygun, güncel analizli, bekleyen sekme ve betiği olmayan büyük sekme sayısı). Betiği olmayan büyük sekme varsa `gas:large_tab_without_script` sinyali `availableDiscoverySignals`'a girer; bekleyen analiz keşiften sonra otomatik çalıştığı için yalnızca kapsam sayısıdır, sinyal değildir. Fikir üretici talimatı yeni/genişletilmiş GAS betik önerisini geçerli sayar, betiği ajanın kendisinin yazıp dağıtacağını önermeyi ve hazır olduğunu iddia etmeyi yasaklar. Kaynak adı, kimliği, hücre ve kaynak kodu gitmez.
- **Doğrulama:** `tests/planning/test_autonomous_jobs.py`, `tests/monitoring/test_analysis_scripts.py`; tüm Python testleri (341) geçti. Gerçek kayıt defterinde sayılar: 10 uygun sekme (hepsi bekliyor), 6 büyük sekmede betik yok.
- **Uygulanmayanlar:** `src/dynamic/` klasörü ve betik taslağı akışı operatör kararıyla kaldırıldı; yeni betikler kalıcı modül olarak `src/modules/` altına yazılır.
- **Durum:** Uygulandı

## 2026-12-21 — Proje raporları ve gece denetimi (SistemDafne MailServisi genellemesi)
- Kaynak: operatör talebi. SistemDafne/MailServisi raporları salt okunarak keşfedildi, kopyalanmadan parametrik GAS primitiflerine (`sheets.table.describe|query|match|balance`, `projects.registry.read`) ve veri olarak saklanan denetim kataloğuna (`report_checks`, 8 tohum) dönüştürüldü.
- Python `modules/reports/`: proje×rol kaynak eşlemesi (tohum + Projects kayıt defteri senkronu; açılamayanlar `AgentPlans/ErisimBekleyenSSID.md`), sohbet araçları `report_*`, `report_audit` gece işi (01:00 sonrası, AI yok) → `knowledge_notes` `audit:*` → yeni/kötüleşen bulgu sabah özeti (Yusuf; denetim başına `notify_contacts` ile kişi defterinden tahmini ilgili).
- Doğrulama: `pytest` 379, `npm test` 72/73 (R9); GAS @44; 7 kaynak kayıtlı, 10 erişim bekliyor; canlı sohbet (bekleyen talep, negatif stok) ve worker üzerinden denetim (9 koşu, 5 anomali, 1 özet 2026-12-22 08:00) doğrulandı.

## 2026-12-22 — Tablolu HTML mail, fikir/plan birleştirme ve somut alt küme

- **Amaç:** Tablosal veri içeren maillerin okunaklı olması; tekrar eden fikir ve plan gürültüsünü birleştirip kök nedenini kapatmak.
- **Uygulama:**
  - `email_templates`: markdown pipe tablosu → responsive HTML tablo (viewport + media query; inline stil yedeği).
  - Denetim özeti tablolu; `send_internal_email` ve `CAPABILITIES_GAS` tablo kuralı.
  - Keşif kanıt kapısı başlık kanıtını tek başına kabul etmez; `layout:<sekme>` yorum notu `measuredFacts`'e girer.
  - Profil kayması gürültü filtresi.
  - Fikir üreticisi: başlık metrikleri çıkarıldı, yakın tekrar reddi, saatte bir üretim; `DevelopmentIdeaStore` `-adet` dosyalarını okur.
  - `future_dated_invoices` denetimi + `{today}`; GAS tarih sınırlı filtre düzeltmesi (@45).
  - `sheet_discovery` `attempts` KeyError düzeltildi.
- **Veri:**
  - 146 fikir dosyası → 26: 5 tema kümesi (029 başlık SKIPPED, 019 profil DONE-kısmen, 006 zaman serisi DONE, 004 büyük sekme OPEN, 003 erişim sıklığı BLOCKED) ve 18 sekme kümesi (9 gerçek değişiklik OPEN, 9 gürültü SKIPPED).
  - 16 keşif planı → `AgentPlans/birlesik-baslik-yapisi-rapor-ekrani.md` (13, DISMISSED) ve `AgentPlans/birlesik-ileri-tarihli-fatura.md` (3, RESOLVED). Kapandıkları için dosyalar kaldırıldı (git geçmişinde); bulguların `plan_path` alanı bu arşive işaret eder.
- **Doğrulama:** `pytest tests` 387; `npm test` 73/74 (R9). Canlı: `future_dated_invoices` Libya 0 / POG 0 (en son fatura 2026-12-17; tarih kıyası doğru).
- **Uygulanmayanlar:** 004 büyük/gizli sekme önceliklendirme kuyruğu; profil uyum skoru ve görselleştirme paneli.
- **Durum:** Uygulandı

## 2026-12-22 — Gece agentic planlarının uygulanması (`workspace/agentic_plans`)

- **Uygulandı:**
  - Yerel hassas veri maskeleme: `conversations/sensitive_mask.py`. Araç sonuçlarında TCKN (sağlama toplamı), IBAN (mod-97) ve TR telefon biçimleri maskelenir; çevrimdışı. Tutar veya geçersiz 11 haneli kod maskelenmez.
  - Satın alma–irsaliye–fatura uyuşmazlığı: `delivered_invoice_no_missing` (canlı: Libya 39, POG 7) ve `invoice_before_delivery` (bilgi; canlı: Libya 55, POG 0) eklendi; `{today-N}` yer tutucusu da geldi.
- **Kısmen karşılandı:** kaynak-sekme yapılandırması (`sheets.table.*` başlık tarama ya da `headerRow`, `layout:` notu) ve profil uyumsuzluk modülü (analiz kapsamı 25/25, gürültü filtresi).
- **Reddedildi:** 3 başlık önerisi/hizalama planı; operatör ilkesi gereği başlık eksikliği hata değildir.
- **Engelli:** İSG düzeltici faaliyet takibi; kayıtlı İSG kaynağı yok.
- **Doğrulama:** `pytest tests` 389.
- **Durum:** Uygulandı


## 2026-12-23 — Ajan ilkeleri planları 01, 02, 05, 06, 07 (`AjanGelistirmeFikirleri.md`)

- **Kaynak:** operatör talebi; fikirler dokümanındaki her madde ayrı teknik plana dönüştürülüp uygulandı. 03 (gölge mod), 04 (bayrak kapalı) ve 08 (kısmen) operatör adımı beklediği için kendi dosyalarında kalır.
- **01 Önce ölç, sonra değiştir:** `conversations/regressions.py` + `regression_runs` tablosu; `scripts/replay_chat_regressions.py` her koşuyu commit, GAS sürümü, prompt hash'i ve yönlendirme ile kaydeder, `--baseline` yeni kırılan / düzelen / %50+ yavaşlayan tablosu verir (çıkış kodu yalnızca yeni kırılmada 1); beklentiye `forbid` ve `maxSeconds` eklendi. Admin "Gerileme seti" kartı (`GET/POST /admin/regressions`) gece adaylarını sete ekler ya da yok sayar; işaretli aday tekrar gösterilmez. Kural kök `AGENT.md` "Süreç ve git"te.
- **02 Gözlemlenebilirlik:** `platform/logging_setup.py` → `workspace/logs/api.log`, `worker.log` (10 MB × 5, tek paylaşılan handler, uvicorn erişim satırları dahil). `chat_turn_signals`'a model, girdi/çıktı/önbellek token, süre ve model çağrısı sayısı (eski tabloya `ALTER TABLE`). Admin "Son sohbet turları" (`GET /admin/turns`, cevap metni yok); gece sohbet sağlığı tablosunda toplam token ve ortanca süre.
- **05 Kullanıcı geri bildirimi:** cevap altında 👍/👎, 👎 sonrası isteğe bağlı not (≤300, maskeli). `POST /chat/feedback` tur oturumla eşleşmezse 404; `chat_feedback` tablosu (turla birlikte 30 gün); 👎 → `user_negative` sinyali → gece sağlık tablosu, karşılanamayan ihtiyaçlar ve not ile gerileme adayı.
- **06 Hafıza hijyeni:** `note_quality` `hint_mismatch` bulgusu (büyük harfli ad başlıkta birebir yoksa ve tek yakın başlık varsa öneri, ör. "ŞİRKET" → "ŞİRKET (Seçimli)"; yakın başlığı olmayan büyük harf bulgu sayılmaz). `hint_texts` notlara `updatedAt` ekler, prompt "çelişen notlarda en yeni esas" der. `reviewAfterDays` (varsayılan 90), vadesi geçen notlar gece bildiriminde (yalnızca not id ve sekme). `tests/reports/test_prompt_hygiene.py` `REPORT_PROMPT`'taki proje/sekme adlarını kayıtlı adlarla karşılaştırır.
- **07 Zarif bozulma ve bütçe:** `mail/mail_budget.py` kalan kotayı saatte bir `system.health`'ten okur; kritik her zaman, cevap/iletim >10, bildirim >20, hatırlatma >30; kota bilinmiyorsa yalnızca kritik/cevap/iletim. Yedi gönderim noktası bağlandı; gelen posta `mail_budget` gerekçesiyle DEFERRED, hatırlatma `retry_or_fail`; günde bir "kota azaldı" uyarısı. `platform/degradation.py` ham hata yerine açık Türkçe mesaj + `degraded:<tür>` sinyali (admin teknik ayrıntıyı da görür). Keşif kaynak sırası vadesi geçmiş AI notu çok olan önce. Gece bildiriminde kalan e-posta kotası.
- **Doğrulama:** `pytest tests` 440. Canlı (yeniden başlatma sonrası): log dosyaları doluyor; tur kaydında model/token/önbellek/süre; gerileme koşuları #1 (eski kod) 4/5, #2 4/5 fark yok, #3 3/5 ("yeni kırılan" IdariKadro beklenti ifadesi eksikliğiydi, düzeltildi); geri bildirim başka oturumda 404, kendi oturumunda 200 + `user_negative`, `/admin/turns` admin olmayana 403.
- **Bekleyen gözlem:** 06 ilk gece bulgu listesi ve yanlış pozitif oranı; 07 kota eşiği canlıda henüz tetiklenmedi.
- **Uygulanmayanlar:** admin not formuna `reviewAfterDays` alanı; `CAPABILITIES_GAS.md` sekme adı taraması; gece özetinde ertelenen e-posta sayısı.
- **Durum:** Uygulandı

## 2026-12-23 — Ajan ilkeleri planları 03 ve 04 (cevap doğrulayıcı, model yükseltme)

- **Kaynak:** `AjanGelistirmeFikirleri.md` #3 ve #4; operatör kararı (2026-12-23): doğrulayıcı gölge haftası atlanıp açık moda alındı, yükseltme modeli `gemini-3.6-flash`.
- **03 Planla, yap, doğrula:** `conversations/answer_check.py`. Riskli turda (dürtme, araç hatası, ≥4 araç, kesik/ipuçlu sonuç; puantaj şablonu hariç) tek kısa JSON çağrısı: soru, cevap ve araç sonuçlarının içeriksiz bayrakları (hücre değeri yok). `NORA_ANSWER_CHECK` varsayılan `on`: karşılamayan cevap bir kez kontrol önekiyle düzeltilir (model araç çağırabilir); bu turda başka dürtme yapıldıysa cevaba "⚠️ Bu cevap soruyu tam karşılamıyor olabilir" eklenir. `shadow` yalnızca `answer_mismatch_shadow` yazar, `off` kapatır. Sinyal `answer_mismatch` sohbet sağlığına ve gerileme adaylarına girer. Araç sonucu izine `truncated` ve `hint` bayrakları eklendi.
- **04 Model yönlendirme:** `AIModelRouter.escalation_model`. Bayrak açıkken (admin yönlendirme kartı ya da `NORA_ESCALATE_ON_SIGNAL=1`) uydurma değer dürtmesi, doğrulayıcı düzeltmesi ya da aynı araçta ikinci hata turun kalanını seçili yükseltme modeliyle yapar (ayar `ai_provider_settings` `escalation` satırı; seçilmemişse kompleks hücrede mevcut modelden farklı ilk model). Yalnızca aynı sağlayıcı içinde; normal yönlendirme ve yedek sırası değişmez. İz `model_escalated`, sinyal `model_escalated` (bilgi amaçlı). Canlı ayar: açık, `gemini-3.6-flash`.
- **Yanında:** Gemini istemcisine çağrı başına 60 sn sınır (`GEMINI_CALL_TIMEOUT_MS`; aşım yönlendiricide geçici hata sayılıp sıradaki modele geçilir — yedek modeller 174 ve 264 sn askıda kalmıştı); gerileme betiği tek vakanın zaman aşımında koşuyu düşürmez.
- **Doğrulama:** `pytest tests` 440. Canlı koşu #4 (#3'e göre): 2/5; "yeni kırılan" iki vaka (bu ay hakediş, financedata kaynağı) bu turlarda doğrulayıcı "karşılıyor" dedi, yükseltme tetiklenmedi — fark yeni koddan değil model kararsızlığı ve IP hafızası kirliliğinden (bkz. kök AGENT.md bulgu a). Doğrulayıcı tur başına ~350–550 girdi token.
- **Uygulanmayanlar (planda ölçüme bağlı ikinci aşama):** kompleks isteklerde önden 1–3 adımlık araç planı (03 §4); veri sorularının önden "complex" sınıflandırılması (04 §4).
- **Durum:** Uygulandı

## 2026-12-24 — Kök planlar 01–04, 06–11 (`KokluPlanlar.md`) ve plan-08'in kalanı

- **Kaynak:** `AgentPlans/kok-*.md` (Kök 05 operatör kararıyla silinmişti), `plan-08-yetki-politikasi.md`. Operatör talebi: "tüm planları uygula"; Nora bakım modundayken uygulandı. Ayrıntı ve dosya listesi kök `AGENT.md` değişiklik günlüğünde (2026-12-24).
- **Kök 11 — sistem şeması:** sürümlü şema deposu ve fark; kaynak ↔ düğüm önerileri (12 kaynak, Kök 11 tablosuyla aynı; admin onayı bekliyor); kenarlardan 14 hipotez; `schema_lookup`, `schemaNode`/`schemaNeighbors`; panel "Sistem şeması" kartı (JSON yapıştır, eşlemeyi onayla/düzelt).
- **Kök 02 — paylaşım = izin:** GAS `drive.shared_files.list` (12 paylaşılan e-tablo görüldü); "Yeni paylaşılanlar" + tek tıkla kayıt → `source_onboarding` işi; değer döndürmeyen `key_overlap`; şema çiftleri önce, gece ≤12 GAS çağrısı; GAS bütçesi %80'de ağır işler ertelenir. Doğrulanan ilişkiler: Satınalma ENVANTER ↔ envanter listesi %83,7; Kasa firma ↔ Satınalma firma %76,4. Anti-join önerileri admin onayı bekliyor.
- **Kök 01 — kişi kaydı:** doğal dil değişiklik listesi (ekle, güncelle, yetki ver/al, alışkanlık notu, pasifleştir, cihaz), toplu geri alma, denetim izi; belirsizlikte uygulanmaz. Kimlik: cihaz/IP, e-posta adresi + SPF/DKIM/DMARC. Hafıza kişiye bağlı. `policy.allowed_tools` / `source_visible` (plan-08'in kalan adımı). Admin kaydı otomatik oluştu; pilot ekip henüz tanıtılmadı.
- **Kök 03 — katalog:** içe aktarım, ortak anahtar, aynı şablon ve şema kenarları; formül oranı + satır büyümesinden sekme türü; admin bağlantıları; `catalog_lineage`; gece `ErisimOnerileri.md`.
- **Kök 04 — alan denetimleri:** kasa↔finans (`sum_diff`), cari, bütçe, İSG aileleri kapalı; tutarlılık kapısı olmadan açılamaz. `person_profile`. İSG planı: dosya paylaşılınca `isg_overdue_actions` ile kapanır.
- **Kök 06 — bilgi tabanı:** Docs + metin sekmeleri, Yönerge `legacy`, hibrit arama, `knowledge_search` (kaynaklı `[n]`); toplantı karar/eylem çıkarımı (İCRA 7/14/21.12.2026 sekmeleri işlendi). Hakediş notları 549–553 veriyle doğrulandı: 550 ve 551 şüpheli işaretlendi (metin değişmedi).
- **Kök 07 — proaktif:** abonelik (`report_subscription`), kişi başına tek gece özeti, kota sırası, `notify_contacts` yalnızca öneri, `action_link` (yalnızca admin şablonu, Forms `entry.*`).
- **Kök 08 — değerlendirme v2:** oracle, `--repeat`, hakem model, oran karşılaştırması, `X-Nora-Eval` izolasyonu. İki veri vakası oracle'a çevrildi; ödeme vakasının elle yazılan beklentisi (MUSTAQBEL, 18 Aralık) eskimişti — oracle: 23 Aralık.
- **Kök 09 — öğrenme döngüsü:** olay → sınıflandırıcı → tek karar kartı; sütun bulgusu dosya üretmez; anlamsal tekrar önleme. 47 inceleme dosyası işlendi: 43 arşiv, 4 açık kart (GAS analiz kapsamı birleşik 7 fikir; PUANTAJ yeni sütunlar; Hatalı Kasa Kodları ve gunlukhareket MALİYET MERKEZİ boşluk artışı).
- **Kök 10 — güvenlik:** enjeksiyon savunması, denetim izi + KVKK dışa aktarım/unut, AI kayıt saklama (dry-run), sır kasası okuyucu, bağımsızlık politika testi, pilot sonu ön koşulları.
- **Doğrulama:** `pytest tests` 465, `npm test` 89, GAS @54 canlı salt okuma kontrolleri, gece adımları iki kez canlı koşuldu.
- **Ölçüm:** Ölçüm (Kök 08 betiği, 3 tekrar): taban #5 (eski kod, metin eşleşmesi) 1/5 → #7 3/5; yeni kırılan yok, yeni düzelen "erişemediğin e-tablo" ve "bu ay en son hakediş"; ödeme vakası doğru tarihi (23 Aralık, oracle) buluyor ama sohbet içi doğrulayıcı `answer_mismatch` verdiği için kötü sayılıyor (aynı gün birden çok firma); IdariKadro vakası metin kalıbı yüzünden kötü (cevap doğru). Hakem model çalışamadı: `gemini-4-hydrogen` ücretsiz katmanda 20 istek/gün, `gemini-3.6-flash` de aynı gün kota doldu, `gemini-3.8-flash` >120 sn askıda; varsayılan hakem `gemini-3.6-flash`, hakem hatasında metin eşleşmesi geçerli. Kotası dolan zorunlu model yönlendiricide sıradaki modele düşer (kullanıcı etkilenmez). Nora 2026-12-24 09:50'de bakımdan çıktı.
- **Operatöre kalanlar (kod değil karar/eylem):** şema eşlemelerinin onayı ve renk anlamı; pilot ekibin "Kullanıcılar" kartından tanıtılması; ilişki önerilerinin onayı; DB_COSTCODES/DB_COMPANIES/DB_PEOPLE kaydı; `dafnepmc@` dosyalarının paylaşımı; finans/bütçe/İSG dosyaları paylaşılınca sütun tarifinin düzeltilip tutarlılık kaydı; `NORA_AI_LOG_RETENTION=on` kararı (R6); GAS anahtarı döndürme ve sırların kasaya taşınması (R1); Kolay_Puantaj T.C. sütununun paylaşım kararı; 550/551 notlarının düzeltilmesi.
- **Bilerek yapılmayanlar:** otomatik kayıt seçeneği (b) — varsayılan tek tık; ayrı "anlık" uyarı kanalı (denetim gece çalıştığı için kritik bulgu sabah özetinde önce gelir); gece gerileme örneklemi (maliyet; koşu elle `--repeat 3`); sırların fiilen taşınması ve GAS anahtar döndürmesi (servis kesintisi riski, operatör işi); Google oturum kapısı (operatör kararı, ileride).
- **Durum:** Uygulandı
