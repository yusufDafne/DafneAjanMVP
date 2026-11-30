# Ajan Yol Haritası — Açık Fazlar

Bu dosyada yalnızca uygulanmamış veya daha ileri doğrulama gerektiren planlar
tutulur.

## Açık fazlar

1. **İzinli Google Drive kaynaklarını yapılandırma**
   - Şimdiki davranış: admin yalnızca belirli bir Spreadsheet ID'yi ve açıklamasını
     vererek kaynağı ekler; geniş Drive/paylaşılan dosya keşfi çalışmaz.
   - İleride tüm görüntüleme erişimi olan dosyaların keşfi gerekirse ayrı bir
     yapılandırma tasarla: kapsam seçimi, yalnızca dosya türü filtresi, sayfa/
     sonuç sınırı, zaman/kota bütçesi, artımlı tarama ve kapatma/temizleme
     kontrolleri.
   - Bu keşfi varsayılan açma. Uygulamadan önce admin onayı, gizlilik etkisi ve
     Apps Script/Drive maliyetleri ayrıca gözden geçirilsin.

2. **Veri indeksi ve teknik araştırma**
   - Başlık/anlam indeksini kaynak revizyonuyla güvenli biçimde geçersizleştir.
   - Kolon değişikliğinde indeks yenilemesini testlerle doğrula.
   - Güncel teknik bilgi için kaynaklı araştırma, güven düşükse üst akıl yükseltmesi
     ve onaylanmış sonucu ajanın yönergesine ekleme akışını tasarla.
   - Kullanıcı adı/şifre ihtiyacında düz metin parola saklama; Argon2id benzeri
     standart hash ve oturum güvenliği tasarla.

3. **Otonom kod değişikliği ve yayın — güvenlik sınırları netleşmeli**
   - Üçüncü taraf modele kaynak dosyaları göndermeden, sınırlı dosya izin listesi,
     izole çalışma ağacı, test/güvenlik kontrolleri ve üst akıl onayıyla otonom kod
     akışını tasarla.
   - Commit/push hatalarını açıkça raporla; deployment yalnızca testleri geçen GAS
     değişikliğinde kararlı deployment kimliğine yapılsın.
   - Push/deploy yalnızca insan onayıyla çalışsın; yapılan değişiklikler önceden
     belirlenmiş kapsamdan dışına çıkmasın.

## Yerel geliştirme fikirleri

Detaylı açıklamalar SQLite geliştirme kuyruğunda tutulur.

- Malzeme teslimat gecikme takibi ve kalite özeti modülü.
- Satın alma–irsaliye–fatura uyuşmazlığının izinli alanlarla salt-okunur eşleştirmesi.
- Açıkça izin verilmiş stok ve sarf kaynaklarıyla varsayım/güven düzeyi gösteren stok tahmini.
- Onaylı baz program ve gerçekleşen miktarları karşılaştıran iş programı/metraj sapması.
- Tedarikçi/alt yüklenici uygunluk takibi ve belge bitişi hatırlatmaları.
- İSG/kalite düzeltici faaliyetlerinin kanıta dayalı takip modülü.

## Çalışma sınırları

- Arka plan worker'ları yerel FastAPI sürecine bağlıdır.
- Otomatik kontrol salt-okunur veri toplar.
- Ajanın bu yeteneklere ilişkin doğrudan kod, commit, push veya GAS dağıtımı
  yetkisi bulunmaz.
