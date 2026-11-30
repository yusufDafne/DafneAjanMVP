# Arayüz çalışma notları

Bu rehber `server/static/` içindir; üst kurallar için [../../AGENT.md](../../AGENT.md) ve [../AGENT.md](../AGENT.md)'yi oku.

- Arayüz `index.html` içinde HTML/CSS/JavaScript olarak tutulur; API alanlarıyla sözleşme değişirse `server/main.py` ve testleriyle eşleştir.
- Admin alanı `ADMIN_PANEL_START` / `ADMIN_PANEL_END` bloğudur. Sunucu admin olmayanlara bu bloğu HTML'den kaldırır; admin kontrollerini dışarı taşırma.
- Kullanıcı sohbeti bakımda `503` alır; `{maintenance: true, answer: ...}` yanıtı kullanıcıya gösterilmeli ve normal hata gibi kaybolmamalı. Bakım banner'ı `/api/maintenance/status`'tan gelir.
- Üst akıl review geçmişi ve bakım kontrolleri admin-only uç noktalardan yüklenir; normal kullanıcı DOM'una özel panel/metric ekleme.
- Mobilde sohbet formu sabit alt çubuktur; maskot kutusu gizlenir, yalnızca gönder düğmesinin üstünde kafa animasyonu görünür. Admin mobil paneli aynı formu korur.
- Admin sistemi, IP bazlı kullanım ve token metriklerini `textContent` kullanan tablolarla gösterir; mevcut Gemini model kataloğu/kota listesi panelde gösterilmez.
- API'den gelen mesajları `textContent` veya DOM text node ile göster; ham HTML olarak ekleme. Yeni form ve işlem hatalarını kullanıcıya görünür yap.
- CSS ve script testleri için canlı `7000` sunucusunu kullanma veya kapatma; değişiklikten sonra `tests/test_admin_access.py` ve ilgili bakım testlerini çalıştır.
