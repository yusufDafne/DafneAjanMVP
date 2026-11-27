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
   - Kullanıcı açıkça istediğinde geliştirme fikirleri yerel SQLite kuyruğuna eklenir.
   - Her gece 02:30'da en fazla beş açık fikir mevcut Gemini model yönlendiricisi ve kota korumalarıyla incelenir.
   - Açık fikir yoksa model çağrısı yapılmadan oturum atlanır. Sonuç, kullanılan model ve durum yerel DB'de tutulur; fikirler ve son rapor `GET /api/development-ideas` ile görülebilir.
   - Bu worker öneri üretir; kendi kendine kaynak kodu düzenlemez, komut çalıştırmaz, commit/push ya da GAS dağıtımı yapmaz. Gelecekte otomatik kod işi ayrı branch, test ve operatör onayıyla sınırlandırılmalıdır. Yeni Google yetkisi/deployment gerektiren öneri dağıtımdan önce Yusuf'a sunulmalıdır.

10. **Gündüz veri kalitesi gözetimi — uygulandı, sınırlı v1**
    - Yerel worker çalışma saatlerinde yaklaşık 2-4 saatlik rastgele aralıklarla uyanır; GAS trigger'ı kurmaz.
    - Yalnızca izinli satın alma tablosu için kolon adları ve tarih kalite sayaçlarını döndüren dar `procurement_quality_summary` GAS action'ını çağırır; satır içerikleri izleme servisine aktarılmaz. Geçersiz ve ileri tarihleri saptar, SQLite'ta aktif/çözülen bulguları tutar ve yinelenen e-postayı engeller.
    - Otomatik bildirim yalnızca kişi defterinde doğrulanan Yusuf'a gönderilir. Veri satırı, e-posta gövdesi veya ham log bildirim içeriğine eklenmez.
    - Kasa tablosu ve diğer sekmeler için genel kolon/kalite profilleri, başlık indeksi ve ilgili kullanıcıya güvenilir sahiplik eşlemesi sonraki genişletme işidir; ajan bu eşlemeyi tahmin etmez.

## Sonraki Fazlar

11. **Gelen e-posta ile konuşma — karar bekliyor**
    - Gmail sorgulaması/okuması ve mevcut iç alan adı gönderim akışı vardır; yeni gelen mesajı otomatik izleyip yanıtlayan worker henüz yoktur.
    - Polling ile Gmail Pub/Sub push/webhook; gecikme, kota, Google Cloud kurulumu ve erişilebilir HTTPS gereksinimleri karşılaştırılmalı. Kullanıcıyla bu seçim yapılmadan otomatik e-posta yanıtı açılmamalıdır.
    - Gönderici adı/adresi ve kurum içi/dışı sınıflandırması doğrulanmalı; e-posta gövdesi güvenilmeyen girdi sayılmalı. Dış alıcıya gönderim mevcut anayasa/politikada yasaktır ve ayrıca açık politika kararı gerektirir.

12. **Kişilik, veri indeksi ve teknik araştırma**
    - Başlık/anlam indeksini kaynak revizyonuyla geçersizleştirme ve kolon değişikliğinde güvenli yenileme.
    - Ciddiyet ve hitap tonunu doğrulanmış kişi ilişkisi ile bağlama göre seçen karakter profilleri; rastgele davranış yalnızca ayrıca tasarlanır.
    - Güncel teknik bilgi için kaynaklı araştırma, güven düşük olduğunda üst akla yükseltme ve onaylanmış sonucu yönerge/belleğe ekleme.
    - Kullanıcı adı/şifre ihtiyacında düz metin parola saklanmaz; güvenli hash ve oturum yönetimi tasarlanır.

## Çalışma ve güvenlik sınırları

- Arka plan worker'ları yerel FastAPI sürecine bağlıdır; makine/sunucu kapalıyken çalışamaz.
- Otomatik kontrol salt-okunur veri toplar. Kullanıcı e-postası, satır içeriği veya ham hata ayrıntısı otomatik bildirimde paylaşılmaz.
- İnsan tarafından onaylanan commit'ler upstream varsa Git hook'u ile gönderilir; gece worker'ı bu commit akışını kendi başına tetiklemez.
