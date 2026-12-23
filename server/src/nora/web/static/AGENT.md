# Arayüz çalışma notları

> Son doğrulama: 2026-12-08 · Sınıf: S · `app.js` ≈2.675 satır, `style.css` ≈590, `index.html` ≈346 — büyük dosyalarda önce `Grep`, sonra aralık oku.

Bu rehber `server/src/nora/web/static/` içindir; üst kurallar için
[../../../../AGENT.md](../../../../AGENT.md) (server) ve [../../../../../AGENT.md](../../../../../AGENT.md) (kök)'yi oku.
Sunucu tarafı gizli bağımlılık: `api/routes/ui.py` `<!-- ADMIN_PANEL_START -->…<!-- ADMIN_PANEL_END -->` bloğunu admin olmayan istekten regex ile siler ve `__IS_ADMIN__` yer tutucusunu değiştirir; blok işaretçilerini silme/yeniden adlandırma (yoksa `RuntimeError`).

- Arayüz üç dosyadır: `index.html` (yapı), `style.css`, `app.js`; `/static/` altından servis edilir; API alanlarıyla sözleşme değişirse `server/src/nora/api/` ve testleriyle eşleştir.
- Karşılama (tüm kullanıcılar, admin dahil): `index.html`'deki `.welcome` metni yalnızca yedektir; `app.js` `renderWelcome()` her sayfa açılışında `GET /api/v1/briefing/welcome` ile selam + direktifleri + tablo düğmelerini (düğme `… tablosunu tanıtmak istiyorum` mesajını gönderir) `textContent` ile çizer. Direktif metinleri sunucuda (`table_briefings.WELCOME_*`), burada değil.
- Admin alanı `ADMIN_PANEL_START` / `ADMIN_PANEL_END` bloğudur. Sunucu admin olmayanlara bu bloğu HTML'den kaldırır; admin kontrollerini dışarı taşırma.
- Admin panelinde gelen posta kontrolü üstte tam genişlikte; sade sistem özeti ve kompakt bakım kontrolü onun altındaki yan yana kartlardadır. Diğer yönetim kartları devamında akar.
- “İnceleme gerekli” iç e-postalarının gövdesini yalnızca admin panelindeki ayrıntı isteği gösterir. Admin yalnızca doğrulanmış iç göndericiye aynı thread'de doğrudan yanıt verebilir veya iletiyi yoksayabilir; belirsiz/dış katılımcılara otomatik gönderim yapılmaz. Gönderimde token veya ikinci onay isteme.
- Kullanıcı sohbeti bakımda `503` alır; `{maintenance: true, answer: ...}` yanıtı kullanıcıya gösterilmeli ve normal hata gibi kaybolmamalı. Bakım banner'ı `/api/v1/maintenance/status`'tan gelir.
- Üst akıl review geçmişi ve bakım kontrolleri admin-only uç noktalardan yüklenir; normal kullanıcı DOM'una özel panel/metric ekleme.
- “İncelemeler ve Öneri Planları” tek admin-only akışında `/api/v1/review-plan-feed` kullanır. Kaynağı (gece fikri, e-posta/yetenek açığı veya Sheet bulgusu) ve durumu açıkça göster; değerlendirme tamamlandı durumunu plan uygulandı gibi sunma. Uygulanmış plan arşivi ayrı bir geçmiş kaydıdır.
- Nora'yı Besle formlarındaki plan/fikir/Sheet/kişi girişlerini kapalı badge/details bölümlerinde tut. Gönderim sürerken submit düğmesinde spinner göster; sonuçta düğmeyi geri aç, yalnızca başarılı kayıtta formu temizle ve hatayı görünür bırak.
- Sheet ekleme yalnızca Spreadsheet ID ve açıklama ister; dosya adı GAS tarafından o tek ID açılarak bulunur. Kayıt sırasında içerik okunmaz; kaynak admin-only ve istek üzerine erişilir, genel Drive/paylaşılan dosya taraması yapılmaz.
- Admin kaynak keşfinde AI bağlam incelemesi varsayılan olarak açıktır ama checkbox ile kapatılabilir; Claude'a yalnızca kolon başlığı ve toplu profil metrikleri gönderilir, ham hücre değerleri gönderilmez. Kaynak, sekme ve seçili kolon notları fingerprint ile saklanır. İstek/token bütçeleri worker logunda ve sonuç özetinde görünür.
- Mobilde sohbet formu sabit alt çubuktur; maskot kutusu gizlenir, yalnızca gönder düğmesinin üstünde kafa animasyonu görünür. Admin mobil paneli aynı formu korur.
- Normal kullanıcı masaüstünde tam gövdeli maskot ayakları üzerinde gönder düğmesinin üstünde durur; mobilde kafa maskotu kullanılır. Admin masaüstü panelinde fazladan maskot gösterilmez.
- Admin bakım kartında aç/kapat kontrolü kompakt görünür; mesaj ve zamanlama alanları kapalı details bölümündedir. Tarih/saat alanları sınırlı genişlikte ve mobilde iki sütunda kalır.
- Düşünme adımları güncellenirken kullanıcı en alttaysa sohbeti otomatik takip et; kullanıcı yukarı kaydırdıysa konumu koru. Yeni yanıt otomatik kaydırmayı yalnızca kullanıcı yukarı çıkmadıysa yap; aksi halde yanıt görünüm dışındaysa titreşen oku göster ve tıklamada son mesaja git. Header'daki Nora adı/avatarı ve piksel maskot aynı petrol yeşili, mint ve altın paletini kullanır.
- Gelen posta kontrolü admin-only panel bloğunda kalmalı; rastgele aralıklı 24/7 tarama durumu ve talep geçmişindeki durum/başlangıç-bitiş zamanları bu kartta görünmeli. İşleme her gün sunucu yerel saatiyle 08:30–19:00 arasında, bakım modu kapalıyken yapılır; bekleme bilgilendirmesi yalnızca kurum içi gönderene gider.
- Admin sistemi, IP ve model bazlı Anthropic input/output token metriklerini `textContent` kullanan tablolarla gösterir; API anahtarı veya fatura/bakiye bilgisi panelde gösterilmez.
- Asistan cevabının altındaki 👍/👎 (`createFeedbackControls`) yalnızca `turnId` olan model cevabında çizilir; e-posta taslağı ve kişi seçiminde gösterilmez. 👎 sonrası satır içi not kutusu `POST /api/v1/chat/feedback`'e `sessionId` ile gider. Admin "Son sohbet turları" ve "Gerileme seti" kartları açılınca (`toggle`) yüklenir.
- API'den gelen mesajları `textContent` veya DOM text node ile göster; ham HTML olarak ekleme. Yeni form ve işlem hatalarını kullanıcıya görünür yap.
- CSS ve script testleri için canlı `7000` sunucusunu kullanma veya kapatma; değişiklikten sonra `tests/api/test_admin_access.py` ve ilgili bakım testlerini çalıştır.
