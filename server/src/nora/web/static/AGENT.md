# Arayüz çalışma notları

Bu rehber `server/src/nora/web/static/` içindir; üst kurallar için
[../../../../AGENT.md](../../../../AGENT.md) ve [../../../../../AGENT.md](../../../../../AGENT.md)'yi oku.

- Arayüz `index.html` içinde HTML/CSS/JavaScript olarak tutulur; API alanlarıyla sözleşme değişirse `server/src/nora/api/` ve testleriyle eşleştir.
- Admin alanı `ADMIN_PANEL_START` / `ADMIN_PANEL_END` bloğudur. Sunucu admin olmayanlara bu bloğu HTML'den kaldırır; admin kontrollerini dışarı taşırma.
- Kullanıcı sohbeti bakımda `503` alır; `{maintenance: true, answer: ...}` yanıtı kullanıcıya gösterilmeli ve normal hata gibi kaybolmamalı. Bakım banner'ı `/api/v1/maintenance/status`'tan gelir.
- Üst akıl review geçmişi ve bakım kontrolleri admin-only uç noktalardan yüklenir; normal kullanıcı DOM'una özel panel/metric ekleme.
- Nora'yı Besle formlarındaki plan/fikir/Sheet/kişi girişlerini kapalı badge/details bölümlerinde tut. Gönderim sürerken submit düğmesinde spinner göster; sonuçta düğmeyi geri aç, yalnızca başarılı kayıtta formu temizle ve hatayı görünür bırak.
- Sheet ekleme yalnızca Spreadsheet ID ve açıklama ister; dosya adı GAS tarafından o tek ID açılarak bulunur. Kayıt sırasında içerik okunmaz; kaynak admin-only ve istek üzerine erişilir, genel Drive/paylaşılan dosya taraması yapılmaz.
- Mobilde sohbet formu sabit alt çubuktur; maskot kutusu gizlenir, yalnızca gönder düğmesinin üstünde kafa animasyonu görünür. Admin mobil paneli aynı formu korur.
- Normal kullanıcı masaüstünde tam gövdeli maskot ayakları üzerinde gönder düğmesinin üstünde durur; mobilde kafa maskotu kullanılır. Admin masaüstü panelinde fazladan maskot gösterilmez.
- Admin bakım kartında mesaj textarea'sı kontrol kapsayıcısının tam genişliğini doldurur; zamanlama tarih/saat alanları sınırlı genişlikte ve mobilde iki sütunda kalır.
- Düşünme adımları güncellenirken kullanıcı en alttaysa sohbeti otomatik takip et; kullanıcı yukarı kaydırdıysa konumu koru. Yeni yanıt otomatik kaydırmayı yalnızca kullanıcı yukarı çıkmadıysa yap; aksi halde yanıt görünüm dışındaysa titreşen oku göster ve tıklamada son mesaja git. Header'daki Nora adı/avatarı ve piksel maskot aynı petrol yeşili, mint ve altın paletini kullanır.
- Gelen posta kontrol kartı admin-only panel bloğunda kalmalı; elle tarama durumu, sonraki otomatik kontrol ve hata bilgisi bu kartta görünmeli.
- Admin sistemi, IP bazlı kullanım ve token metriklerini `textContent` kullanan tablolarla gösterir; mevcut Gemini model kataloğu/kota listesi panelde gösterilmez.
- API'den gelen mesajları `textContent` veya DOM text node ile göster; ham HTML olarak ekleme. Yeni form ve işlem hatalarını kullanıcıya görünür yap.
- CSS ve script testleri için canlı `7000` sunucusunu kullanma veya kapatma; değişiklikten sonra `tests/api/test_admin_access.py` ve ilgili bakım testlerini çalıştır.
