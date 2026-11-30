# Git hook çalışma notları

Bu rehber `.githooks/` içindir; proje kuralları [../AGENT.md](../AGENT.md)'de.

- Commit sonrası hook upstream varsa otomatik push deneyebilir; bu dış etkiyi önceden hesaba kat.
- Kullanıcı açıkça istemedikçe commit, push veya hook çalıştırma. İnceleme bekleyen işi çalışma ağacında bırak.
- Kimlik bilgisi, etkileşimli prompt kapatma ayarı veya global Git hesabı değiştirme. Push hatası varsa commit'i silmeden hata metnini raporla.
