# Ajan Yol Haritası Fazları

Önceki konuşmalarda `roadmap_phases` adlı dosya repoda bulunmadığından, tamamlanmış fazlar mevcut kod ve testlere göre yeniden oluşturulmuştur. Aşağıdaki durumlar 27 Kasım 2026 itibarıyla doğrulanmıştır.

## Tamamlananlar

1. **Yerel ajan temeli ve güvenlik sınırları — tamamlandı**
   - FastAPI sohbet arayüzü, GAS geçidi ve yerel yapılandırma.
   - `.env` ve yerel çalışma veritabanları Git dışında.
   - Drive erişimi yalnızca izinli kök `KASA_LBY_SHAHAT` ve `PROCUREMENT_DATA` Sheet'leriyle sınırlandırılmıştır.

2. **Tablo yorumlama ve satın alma verisi — tamamlandı**
   - `Data_Proc` kolon başlıklarına göre talep, irsaliye/teslim ve fatura tarihleri ayrıştırılır.
   - Satır sırasından “son alım” çıkarılmaz; ileri/bozuk tarih ve teslim miktarı işaretleri test edilir.

3. **Bağlamlı sohbet ve yerel kişi defteri — tamamlandı**
   - Takip mesajları için sınırlandırılmış SQLite konuşma bağlamı.
   - Kişi adı ve kayıtlı e-posta doğrulaması; belirsiz isimlerde açık seçim.

4. **Onaylı e-posta ve kritik üst akıl bildirimleri — tamamlandı**
   - Normal kurum içi e-postalar taslak ve operatör onayı gerektirir.
   - Tanımlı kritik bildirimler Yusuf'un kişi defteri kaydına hassas içerik olmadan iletilir.

5. **Yerel hatırlatma kuyruğu — tamamlandı**
   - Kalıcı SQLite, tek worker, yinelenen gönderim koruması ve yerel sunucu kapalıyken teslim sınırlaması.
   - Hatırlatmalar için GAS trigger/polling kullanılmaz.

6. **Gemini model seçimi ve kota yönetimi — tamamlandı**
   - İstek karmaşıklığına göre model seçimi, model başına RPM/TPM/RPD takibi ve kota hatasında fallback.

7. **GAS dağıtımı ve kararlı Web App adresi — tamamlandı**
   - Windows `deploy.ps1` doğru GAS dizininden çalışır ve mevcut deployment kimliğini günceller.

8. **GitHub geliştirme geçmişi — tamamlandı**
   - `origin` GitHub remote'u ve `main` upstream yapılandırılmıştır.
   - Upstream varsa `.githooks/post-commit` commit sonrasında push dener; başarısız push commit'i geri almaz.

## Uygulanan Fazlar

9. **Gece geliştirme değerlendirmesi — uygulandı, kontrollü v1**
   - Ajanın henüz sahip olmadığı yeni bir yetenek istendiğinde kısa bir geliştirme fikri yerel SQLite kuyruğuna otomatik eklenir; normal tek seferlik işler eklenmez.
   - Worker 19:00'da başlar; 19:00-07:00 gece oturumu için en fazla beş açık fikri Gemini model yönlendiricisi ve kota korumalarıyla değerlendirir. Değerlendirme gece penceresi içinde sunucu başlarsa da o gece bir kez çalışır.
   - Düşük değerli veya spekülatif işi atlayabilir. Yalnızca kapsamı büyük, daha sonraki agentic oturum gerektiren işler için sınırlı Markdown planı üretir; oturum bitince Yusuf'a bildirim gönderir. Açık fikir yoksa model çağrısı yapmadan geçer.
   - Sonuç/model/durum SQLite'ta tutulur; her deneme (başarılı, başarısız veya atlandı) `workspace/agentic_reviews/` altında yerel inceleme paketi bırakır. Tamamlanan ve başarısız değerlendirmeler üst akla özet bildirim gönderir; yönetici son raporları panelde ve `GET /api/development-reviews` ile görür.
   - Worker kaynak kodu düzenlemez, harici modele kaynak kodu göndermez, komut çalıştırmaz, commit/push ya da GAS dağıtımı yapmaz. Otomatik kod işi ayrı, denetimli bir agentic çalışma akışı olarak planlanmalıdır.

10. **Gündüz sistem gözetimi — uygulandı, erişim sınırlarına uygun salt-okunur v1**
    - Yerel worker, Drive dosya adlarını 24 saatte bir envanterler; izinli olmayan dosyalar için ad dışında hiçbir bilgi almaz veya saklamaz. Ayrıntılı izleme yalnızca ana dizindeki `KASA_LBY_SHAHAT` ve `PROCUREMENT_DATA` Sheets'lerine uygulanır; sekme keşifleri bu iki dosya arasında 30-90 saniye, scope kontrolleri 0-30 dakika aralıkla yayılır. 30-90 saniye tüm Drive'ı baştan tarama sıklığı değildir.
    - Görülmemiş/uzun süredir bakılmamış scope'lar öne alınır. Tek scope kontrolleri değişken 0-30 dakika aralığına yayılır; sürekli/yoğun çağrı döngüsü oluşmaması için yerel worker en az 60 saniye bekler. Sekme veri değişim hızına göre sonraki kontrol aralığı ayrı olarak 30 dakika ile 24 saat arasında ayarlanır.
    - Genel kontrol izinli iki Sheet'in metadata'sını alır, satır içeriğini izleme servisine taşımaz; başlıklar ilk kontrolde ve her 14 günde bir okunur. Diğer dosyaların sekmeleri, metadata'sı veya içeriği okunmaz. Başlık değişikliği ve yinelenen başlıklar scope'a bağlı bulgu olarak izlenir.
    - Mesai penceresi 08:00-18:00, öğle arası 12:00-13:00 hariçtir. İzinli kök `PROCUREMENT_DATA` / `Data_Proc` için ayrıca mevcut kompakt tarih kalite özeti çalışır. Diğer tablolar için iş kuralları uydurulmaz; ilgili veri profilleri daha sonra doğrulanmış kurallarla eklenebilir.
    - Bulgular scope bazında SQLite'ta tutulur ve tekrarlı bildirim engellenir. Otomatik bildirim ilgili profil uzmanlığı/sorumluluğu tekil eşleşen kurum içi kişiye gider; eşleşme yoksa Yusuf'a daha genel bir üst akıl bildirimi gönderilir. Satır içeriği veya başlık metni e-postaya eklenmez. Dosya adı envanteri Drive belgelerinin gövdesini okumaz. Kullanıcıya açık standart Sheet araçlarının iki kök dosya izni değişmemiştir.

11. **Gelen e-posta ile konuşma — polling v1 uygulandı**
    - Yerel worker 07:00-08:00 arasında 20 dakikada bir en fazla 10 okunmamış iletinin başlık/gönderen metadata'sını alır. 08:30 oturumunda kurumiçi ve kurumdışı gövdeler en fazla üçer anahtar için sınırlı okunur; kaynak gövde veritabanında tutulmaz. E-posta başlığından türetilen kurum sınıflandırması yalnızca teslim/gönderim politikasına göre kullanılır.
    - Kurumiçi yanıt doğrulanan @dafneconstruction.com alıcısına 08:30 oturumunda otomatik gönderilir. Kurumdışı yanıt için taslak SQLite'ta kalıcı olur ve yalnızca admin onay/token akışıyla GAS üzerinden gönderilir.
    - E-postada açık yeni özellik talebi algılanırsa teknik başlık ve kapsam/beklenen davranış/etki/test açıklamasıyla geliştirme backlog'ına eklenir. İç talepler kısa bilgilendirme yanıtını otomatik gönderebilir; dış taleplerin bilgilendirme yanıtı admin onayını bekler.
    - Yeni iç gönderen kişi defterine düşük etkili boş profille eklenir. Dış alıcıya otomatik veya onaylı gönderim mevcut anayasa/politika gereği kapalıdır.
    - Pub/Sub/webhook gerçek zamanlı seçenek olarak daha sonra, Google Cloud kurulumu ve HTTPS erişimi netleşince değerlendirilebilir; polling v1 düşük operasyon maliyeti için seçilmiştir.

12. **Ajan kimliği ve kişi profili — tamamlandı**
    - Değiştirilebilir ajan adı `workspace/agent_profile.json` ile ayarlanır; varsayılan ad Nora'dır. E-posta şablonu Outlook uyumlu tablo/inline CSS, SVG kaynak ve PNG/CID avatar kullanır.
    - Normal kullanıcı arayüzünde 200×200 sabit kutu içinde Nora paletli piksel maskot bulunur; masaüstü ve mobil boyutları ayrı, yatay yürüyüş ve el sallama animasyonları azaltılmış hareket tercihini gözetir.
    - Kişi defterine düşük etkili uzmanlık/sorumluluk/ilgi/karakteristik alanları eklendi. Yusuf'un ERP, backend ve yazılım uzmanlığı ile Dafne Mühendislik sistem geliştirme sorumluluğu başlangıç profiline yazıldı. Gerçek oturum kullanıcısı doğrulanmadığı için bu profil herkese uygulanmaz.

16. **IP anahtarlı mini hafıza ve normal kullanıcı gizliliği — uygulandı, kontrollü v1**
    - IP başına hashlenmiş hafıza anahtarı `workspace/conversation_context.sqlite3` içinde 30 gün TTL, son altı tur ve 3.000 karakter bağlam bütçesiyle tutulur.
    - Hafıza yalnızca hatırlama/önceki işlem tipindeki isteklerde çağrılır; bağımsız sohbetlerde eski konuşma otomatik olarak Gemini bağlamına eklenmez.
    - Normal kullanıcı yanıtları mutlak yollar, iç klasör/dizin yapısı, proje/dosya adları ve AGENT/CLAUDE/README gibi sistem dosyaları için ek temizleme filtresinden geçer.
    - Gelecekte kullanıcı adı eklenirse IP hafıza anahtarı kullanıcı kimliğiyle ilişkilendirilebilecek şekilde tasarlanmıştır; şu aşamada yeni kimlik kanıtı eklenmez.

## Açık Fazlar

13. **Veri indeksi ve teknik araştırma — planlı**
    - Başlık/anlam indeksini kaynak revizyonuyla geçersizleştirme ve kolon değişikliğinde güvenli yenileme.
    - Güncel teknik bilgi için kaynaklı araştırma, güven düşük olduğunda üst akla yükseltme ve onaylanmış sonucu yönerge/belleğe ekleme.
    - Kullanıcı adı/şifre ihtiyacında düz metin parola saklanmaz; güvenli hash ve oturum yönetimi tasarlanır.

14. **Otonom kod değişikliği ve yayın — planlı, güvenlik sınırları netleşmeli**
    - Mevcut gece worker'ı fikirleri değerlendirir ve gerektiğinde plan yazar; kod üretip uygulamaz, commit/push veya GAS deploy yapmaz.
    - Gemini'ye kaynak dosyaları göndererek otomatik kod yazdırma bu projede etkinleştirilmedi. Kodun üçüncü taraf modele aktarılması ve üretilen kodun yerel Git/Clasp yetkileriyle çalıştırılması ayrı bir veri ve yürütme riski oluşturur.
    - İleride bu yetenek ancak yerel/kurumca onaylı model, sınırlı dosya izin listesi, izole çalışma ağacı, test/güvenlik kontrolleri ve OAuth kapsamı değişikliği için üst akıl onayıyla tasarlanmalıdır. Push/deploy hataları açıkça raporlanmalı; deploy yalnızca testleri geçen GAS kaynak değişikliğinde kararlı deployment kimliğine yapılmalıdır.

15. **Bakım modu ve üst akıl inceleme teslimi — uygulandı, kontrollü v1**
    - Yönetici panelinden kalıcı manuel bakım modu aç/kapat, kullanıcı mesajı düzenle, zamanlı pencere ekle ve iptal et. SQLite durumu sunucu yeniden başlatmalarında korunur; herkese açık durum uç noktası yalnızca aktiflik ve mesajı verir, yönetim uçları yönetici IP'siyle korunur.
    - Bakımda normal sohbet `503` ve kullanıcıya dönük mesajla yanıtlanır; `192.168.1.54` yönetici sohbeti ve paneli erişilebilir kalır. Bakım penceresi sunucuyu durdurmaz; arka plan worker'ları çalışmaya devam eder.
    - Gece değerlendirmesinin sonucu, hata sınıfı veya atlama gerekçesi yerel `workspace/agentic_reviews/` dosyasına yazılır ve üst akla sınırlı özet bildirilir. Başarısız/atlanmış raporlar da admin panelinden görülebilir.
    - İnceleme akışı kaynak dosyalarını harici AI servisine göndermez, kendi kendine kod/komut çalıştırmaz ve Git/Clasp işlemi yapmaz. Geçici API anahtarıyla otonom kod üretme ve uygulama bu fazın kapsamında değildir.
    - Admin paneli geniş ekranın yaklaşık yarısını sistem bilgilerine ayırır; son geliştirme rapor/planlarını, zamanlanmış işleri, son/en sık kullanan IP'leri ve son 24 saat sistem/IP model tokenlarını gösterir. IP başına birikimli sohbet sayısı ve karakter miktarı saklanır; mesaj metni tutulmaz. Token metadata'sı yoksa model çağrısında yerel tahmin açıkça işaretlenir.
    - Mobilde sohbet alanı ve sabit alt giriş çubuğu korunur. Nora'nın büyük maskot kutusu mobilde gizlenir; yalnızca gönder düğmesinin üstünde kafa animasyonu görünür. Admin paneli de tek sütuna düşer ve alt giriş çubuğunu korur.

## Yerel geliştirme fikirleri

Detaylı açıklamalar SQLite geliştirme kuyruğunda tutulur; bu kaynaklar için yeni Drive dosyası/sekmesi okunması ayrıca yetkilendirilmelidir.

- **Ajanın eklediği küçük fikir:** malzeme teslimat gecikme takibi ve kalite özeti modülü.
- **Satın alma–irsaliye–fatura uyuşmazlığı:** izinli alanlarla salt-okunur eşleştirme; tarih anlamlarını, miktarları ve KDV durumunu ayrı tutma.
- **Kritik malzeme stok tahmini:** yalnızca açıkça izin verilmiş stok ve sarf kaynaklarıyla, varsayım/güven düzeyi gösteren tükenme uyarısı.
- **İş programı/metraj sapması:** onaylı baz program ve gerçekleşen miktarları karşılaştırma; gecikme nedeni uydurmama.
- **Tedarikçi/alt yüklenici uygunluk takibi:** yetkili kayıtlarla belge bitişi hatırlatmaları; kişi ve alıcıyı doğrulama.
- **İSG/kalite düzeltici faaliyet takibi:** gecikmiş aksiyonları kanıta dayalı izleme; insan müdahalesinin ve acil prosedürlerin yerine geçmeme.

## Çalışma ve güvenlik sınırları

- Arka plan worker'ları yerel FastAPI sürecine bağlıdır; makine/sunucu kapalıyken çalışamaz.
- Otomatik kontrol salt-okunur veri toplar. Kullanıcı e-postası, satır içeriği veya ham hata ayrıntısı otomatik bildirimde paylaşılmaz.
- İnsan tarafından onaylanan commit'ler upstream varsa Git hook'u ile gönderilir; gece worker'ı bu commit akışını kendi başına tetiklemez.
- Ajan kimliği ve e-posta şablonu değiştirilebilir; kullanıcı profillerinin davranışa etkisi sınırlı tutulur. Mail polling/draft üretimi yerel sunucu çalışırken işler, sunucu kapalıysa gecikir.
