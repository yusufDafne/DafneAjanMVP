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
