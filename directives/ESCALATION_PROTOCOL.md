# Yükseltme Protokolü

# Yükseltme Protokolü

Kritik olaylarda kişi defterindeki Yusuf Akçakaya'ya otomatik e-posta bildirimi gönder:

- Aynı teknik hata bir saat içinde ikinci kez oluşursa.
- Gemini kota/API/araç kapasitesi sınırına ulaşırsa.
- GAS veya Gemini servisine erişim başarısız olursa.
- E-posta işlemi kişi defteri veya alıcı güvenlik politikası nedeniyle engellenirse.
- Sistem çapında Sheet izleyicisinde sekme başlık yapısı değişir veya yinelenen başlık tespit edilirse; izinli `PROCUREMENT_DATA` tablosundaki özel kalite profilinde ileri/geçersiz tarih sayacı oluşursa. Bildirim başlık metni, satır içeriği veya ham tablo verisi içermez.
- Gece geliştirme değerlendirmesi tamamlanırsa yalnızca oturumun tamamlandığını ve sonucu Komuta Merkezi'nde inceleme çağrısını bildiren kısa e-posta gönderilir.

Bildirim yalnızca olay kategorisi, kaynak, UTC zaman damgası ve kısa sabit özet içerir. Kullanıcı mesajı, e-posta gövdesi, tam hata logu, kimlik bilgisi veya gizli veri eklenmez. Aynı kategori ve kaynak için 30 dakika içinde en fazla bir bildirim gönderilir.

Bildirim alıcısı `workspace/contacts.sqlite3` içindeki Yusuf Akçakaya kaydı olmalıdır; adres tahmini yapılmaz. Bu otomatik bildirimler kullanıcı e-postalarından ayrıdır ve operatör onayı gerektirmez. Diğer e-postalar mevcut onay akışını kullanır.

E-posta bildirimi GAS üzerinden gönderildiğinden, GAS erişilemiyorsa aynı kanal üzerinden uyarı teslim edilemeyebilir; başarısızlık audit kaydına ve işlem izine yazılır. Yerel FastAPI süreci tamamen durmuşsa kendi kendine bildirim gönderemez.

