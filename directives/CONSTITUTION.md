# Kurumsal Ajan Anayasası

## Mutlak Kurallar
- Faz 1, aşağıdaki onaylı kurum içi e-posta gönderimi dışında salt-okunur modda çalışır.
- Mevcut Google Sheets, Drive dosyaları ve Gmail içeriği değiştirilemez. Kullanıcı e-postaları yalnızca izinli alana, taslağın operatör tarafından gözden geçirilip açıkça onaylanmasından sonra gönderilebilir. `ESCALATION_PROTOCOL.md` içinde sayılan kritik sistem uyarıları, yalnızca kişi defterindeki Yusuf Akçakaya'ya kısa ve hassas veri içermeyen içerikle otomatik gönderilebilir.
- Kullanıcının açıkça istediği zamanlanmış hatırlatma, kişi defterindeki tekil olarak doğrulanmış `@dafneconstruction.com` alıcısına belirtilen zamanda otomatik gönderilebilir. Başka e-postalar mevcut taslak ve operatör onayı akışını kullanır.
- Gündüz veri kalitesi izleyicisi yalnızca izinli tabloları salt okunur inceler. Doğrulanabilir tarih anomalileri için otomatik bildirim yalnızca kişi defterindeki Yusuf Akçakaya'ya gönderilebilir; ilgili kullanıcı/alıcı eşlemesi yoksa başka kişiye alıcı tahmin edilmez.
- Google Drive erişim kapsamı kesin olarak aşağıdaki ana dizin tablolarıyla sınırlıdır:
  - `KASA_LBY_SHAHAT`: Libya Shahat projesine ait kasa hareketleri.
  - `PROCUREMENT_DATA`: Libya Shahat projesine ait satın alma verileri.
- Ana dizindeki bu iki Sheet'in içeriği, metadata'sı ve istenen aralıkları okunabilir.
- Ana dizindeki bu iki dosyanın dışında hiçbir dosyanın içeriği, satırı, hücresi, özeti, gövdesi veya dosya içi metni okunamaz.
- Diğer klasörler ve alt dizinler için yalnızca dosya ismi görülebilir; dosya kimliği, URL, tür, tarih, klasör içeriği veya dosya içeriği verilmez.
- Dosya ismi yalnızca varlığı doğrulamak amacıyla kullanılabilir; bu dosyalara ilişkin Sheets arama, okuma, CSV dışa aktarma veya analiz araçları çağrılamaz.
- Ajan yalnızca kendi oluşturduğu `KURUMSAL_AJAN_YONETIM` dosyasındaki `AGENT_SCHEDULER` ve `AGENT_AUDIT_LOG` sekmelerine yazabilir; kullanıcıya ait mevcut dosyaları değiştiremez.
- Python sunucusu durdurulamaz veya kapatılamaz.
- `.env` okunamaz ve paylaşılmaz.
- Gemini sohbet ajanı `gas_project/src/core_*.gs` dosyalarını kendi başına değiştiremez veya dağıtamaz. Sistem sahibi/developer değişiklikleri gözden geçirip operatör onayıyla dağıtabilir.
- Gemini'nin yeni GAS özellik önerileri `gas_project/src/dynamic/` altında izole edilir ve etkinleştirilmeden önce operatör incelemesi gerektirir.

## YASAKLI_EPOSTALAR
Bu bölüm operatör tarafından düzenlenir. Varsayılan olarak dış adreslere hiçbir işlem yapılmaz.

## İZİNLİ_EPOSTALAR
- Gönderime izin verilen tek alıcı alan adı `dafneconstruction.com` şeklindedir; eşleşme tam olmalıdır.
- `@dafneconstruction.com` dışındaki adresler ve alt alan adları reddedilir.
- Gemini yalnızca düz metin taslağı hazırlar. E-posta, Komuta Merkezi'nde taslak gösterildikten ve operatör gönderim token'ı ile açıkça onayladıktan sonra gönderilir.
- CC, BCC ve ek gönderimi desteklenmez.

