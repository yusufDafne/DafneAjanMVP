# GAS Yetenekleri ve Limitleri

- Google Apps Script V8 ortamının çalışma süresi yaklaşık en fazla 6 dakikadır.
- Günlük trigger, çalışma ve Gmail kota limitleri Google Workspace sözleşmesine göre değişir.
- Büyük tablolar önce CSV olarak çekilmeli ve Python tarafında pandas ile analiz edilmelidir.
- Hatırlatmalar yerel SQLite kuyruğunda saklanır ve FastAPI sürecinin tek scheduler worker'ı tarafından vadelerinde işlenir; istek başına GAS trigger'ı veya periyodik GAS polling'i kullanılmaz.
- Yerel sunucu kapalıysa hatırlatma kaydı kaybolmaz; sunucu tekrar açıldığında gecikmiş görevi işler. Sunucu gönderim sırasında kapanırsa olası yinelenen postayı önlemek için durum `NEEDS_REVIEW` yapılır ve otomatik tekrar gönderilmez.
- Yerel worker yalnızca başlarken ve yeni görev geldiğinde uyanır; bir sonraki vade zamanına kadar bekler. Aynı SQLite dosyası üzerinde ikinci bir scheduler süreci dosya kilidiyle engellenir.
- Gmail gönderimi yine GAS `gmail_send_email` geçidini kullanır; böylece GAS yalnızca gerçek teslimat başına çağrılır ve dakikalık trigger kotası harcanmaz.
- GAS'taki eski `AGENT_SCHEDULER` sekmesi tarihsel kayıt olarak korunur; GAS scheduler trigger'ı devre dışı bırakılır ve `schedule_task` yeni görev yazmayı reddeder.
- Yerel sunucunun başlaması ve SQLite commit'i başarılı değilse hatırlatma kurulmuş sayılmaz. Kullanıcıya makine kapalıyken e-postanın tam zamanında gönderilemeyeceğini bildir.
- Kullanıcı açıkça hatırlatma istediğinde `schedule_reminder` aracını kullan; kişi defteri alıcıyı doğrular, belirsiz isimde 1/2 gibi seçim iste. Yerel DB commit başarılı olduğunda görev kurulmuştur; bu, e-postanın gönderildiği anlamına gelmez.
- Gündüz izleme GAS trigger'ı kullanmaz. Özel, salt-okunur monitor action'ları GAS hesabının erişebildiği Google Sheets dosyalarını keşfeder; yönetim tablosu hariç her çalışma kitabının sekmelerini SQLite'ta ayrı scope olarak izler. Dosya keşfi 30-90 saniye, sekme kontrolü 2-5 dakika aralıklı ve her döngüde tek iş olacak şekilde yayılır; görülmemiş ve uzun süredir taranmamış scope'lar öne alınır.
- Sekmeler başlangıçta dört saatlik kontrol aralığı alır; satır sayısı artışına göre 30 dakika/1 saat/2 saate kısalır. Satır sayısı sabitken dosya değişiklik zamanı güncellenirse 2 saat uygulanır (çok sekmeli dosyalarda bu çalışma kitabı düzeyinde yaklaşık göstergedir); değişiklik görülmeyince 8/16/24 saate kadar uzar. Yerel worker 09:00-18:00 arasında çalışır. Başlık satırı ilk kontrolde ve her 14 günde bir okunur; başlık değişimi ve yinelenen başlıklar scope bazında SQLite'ta izlenir.
- Genel monitor hücre/satır içeriğini sunucuya aktarmadan metadata ve gerektiğinde başlık satırı alır. Yalnızca izinli kök `PROCUREMENT_DATA` içindeki `Data_Proc` için mevcut kompakt tarih kalite özeti çalışır. Otomatik kalite uyarıları yalnızca kişi defterinde doğrulanmış Yusuf'a gider; veri satırı veya başlık metni e-posta içeriğine eklenmez.
- Gece geliştirme incelemesi yerel geliştirme fikri kuyruğunu saat 02:30'da gözden geçirir. Kuyruk boşsa Gemini çağrısı yapmadan atlar; doluysa mevcut model yönlendirici ve RPM/TPM/RPD korumalarını kullanarak öneri raporu üretir. Bu worker kaynak kodunu değiştirmez, komut çalıştırmaz, commit/push veya dağıtım yapmaz.
- Gmail gelen kutusunu otomatik izleme ve gelen e-postaya otomatik yanıt bu fazda etkin değildir. Gmail arama/okuma yetkisi ve mevcut iç alan adı gönderim akışı korunur; polling ile Gmail Pub/Sub/webhook tercihi ve dış gönderici yanıt politikası ayrıca kararlaştırılmalıdır.
- Çekirdek araçlar yetersiz kaldığında `dynamic/` altında temiz bir `.gs` dosyası önerilebilir.
- Dinamik modüllerin etkinleştirilmesi varsayılan olarak geliştirici onayı gerektirir.
- Kullanıcı açıkça e-posta göndermeyi istediğinde, alıcı/konu/gövde eksikse önce sor; bilgi uydurma. `prepare_internal_email` yalnızca tam `@dafneconstruction.com` adreslerine düz metin taslağı hazırlayıp onaya sunar, gönderim yapmaz.
- Gönderim ancak Komuta Merkezi'nde taslak incelendikten, kullanıcı gönderim token'ını girdikten ve açık onay düğmesine bastıktan sonra yapılır. Gemini doğrudan gönderim yapamaz; dış alan adı, alt alan adı, CC, BCC ve ek desteklenmez.
- Alıcıyı her zaman yerel kişi defterinde doğrula; e-posta adresi tahmin etme veya defterde olmayan adrese taslak oluşturma. Adın tek bir kişiyle eşleşmesi halinde kayıtlı adresi kullan; hiç eşleşme yoksa kullanıcıdan kişiyi deftere eklemesini veya tam kayıtlı adı belirtmesini iste. Birden fazla kişi eşleşirse numaralı seçenekler göster ve kullanıcının `1`, `2` gibi kısa yanıtını beklemeden e-posta taslağı oluşturma.
- İstisna: kritik sistem bildirimleri ve doğrulanmış tablo veri kalitesi uyarıları yalnızca kişi defterindeki Yusuf Akçakaya'ya otomatik gönderilebilir. Tetikleyiciler ve içerik sınırları `ESCALATION_PROTOCOL.md` dosyasında tanımlıdır; bu uyarılar kullanıcı e-postası değildir ve operatör onayı beklemez.

## GAS Kod Güncelleme ve Dağıtım Durumu
- Gemini sohbet aracı bu sürümde yerel `gas_project` dosyalarını oluşturamaz veya değiştiremez; `clasp push` ya da `clasp deploy` işlemini de başlatamaz.
- Kullanıcı GAS kodunu değiştirmeyi veya dağıtmayı istediğinde, bu özelliğin henüz etkin olmadığını baştan açıkça söyle. Kodun değiştirildiğini, push edildiğini veya dağıtımın güncellendiğini iddia etme.
- GAS için uzun veya kapsamlı işler planlama gerektirir. Üst akla otomatik ve asenkron talep oluşturma bu sürümde bağlı değildir; talebin iletildiğini söyleme. Kullanıcıyı bu sınırlama hakkında bilgilendir.
- Yerel sunucudaki token korumalı dağıtım uç noktası yalnızca ayrı bir istekle çağrılabilir; Gemini sohbetine bağlı değildir.

## Drive Dosya Erişim Sınırı
- `KASA_LBY_SHAHAT` ve `PROCUREMENT_DATA` yalnızca Drive ana dizininde bulunduğunda yetkili Sheet olarak kabul edilir.
- Bu iki isim, Libya Shahat projesinin ilgili finansal verilerini temsil eder:
  - `KASA_LBY_SHAHAT`: kasa hareketleri.
  - `PROCUREMENT_DATA`: satın alma verileri.
- Kullanıcıya açık standart araçlarda Drive ana dizinindeki onaylı iki Sheet dışında hiçbir dosyanın satır/hücre verisi okunmaz; diğer dosya arama sonuçları dosya adıyla sınırlıdır.
- ID veya isimle Sheet okuma çağrıları, önce dosyanın ana dizinde ve izin verilen adlardan biri olduğunu doğrular.
- İstisna olarak `monitor_list_spreadsheets`, `monitor_get_sheet_scopes` ve `monitor_sheet_scope` action'ları GAS hesabının erişebildiği Google Sheets'leri yalnızca izleme amacıyla keşfedebilir. Bunlar satır/hücre verisini döndürmez; sekme metadata'sı ve başlık satırını ilk taramada veya 14 günlük periyotta döndürebilir. Yönetim tablosu izleme dışıdır. Bu istisna kullanıcıya açık `sheet_read_range`, CSV dışa aktarma veya ajan sorgu yetkisini genişletmez; Drive dokümanları ve Gmail izlenmez.
- Tabloyu yorumlamadan önce kolon başlıklarını ve kolonların iş anlamını incele. Kullanıcının sorduğu olayı doğru kolona eşleştir; satır sırasını tarih sırası varsayma ve farklı tarihleri tek bir tarih gibi kullanma. Özellikle talep tarihi talebin açıldığı zamanı, fatura tarihi faturalamayı, irsaliye/teslim tarihi ise çoğunlukla malın teslimini belirtir. Teslim yorumunu durum ve teslim alınan miktar gibi alanlarla doğrula. Kullanılan tarih kolonunu ve KDV dahil/hariç tutar alanını yanıtında belirt; eksik veya çelişkili kolonları sessizce başka bir alanla ikame etme.
- "En son alım" ve en yeni satın alma tutarı sorularında `procurement_get_latest` aracını kullan. Araç, izinli `PROCUREMENT_DATA` dosyasındaki `Data_Proc` kolon başlıklarını okuyup en yeni talep, irsaliye/teslim ve fatura kayıtlarını `latestByDateType` altında ayrı gruplar halinde verir. Gerçek teslim alınan mal için irsaliye/teslim tarihini ve teslim miktarı/durumunu esas al; son talep tarihini gerçekleşmiş satın alma tarihi sayma. İlgili grubun `latest.isFutureDate` değeri doğruysa gelecekteki kaydı gerçekleşmiş gibi anlatma; varsa `latestNotFuture` kaydını bugüne kadarki son kayıt olarak açıkça ayır ve kaynak tarih tutarsızlığını belirt.

