# Git hook çalışma notları

Bu rehber `.githooks/` içindir; proje kuralları [../AGENT.md](../AGENT.md)'de.

- Commit sonrası hook (`post-commit`) upstream varsa `git push` çalıştırır; uzak `origin` = GitHub `yusufDafne/DafneAjanMVP`, yani **her commit dışarı gider**. Commit'ten önce `git diff --cached`'de sır olmadığını doğrula (kök `AGENT.md` R1: `.env.example` ve `GAS_*` anahtarları).
- Kullanıcı açıkça istemedikçe commit, push veya hook çalıştırma. İnceleme bekleyen işi çalışma ağacında bırak.
- Kimlik bilgisi, etkileşimli prompt kapatma ayarı veya global Git hesabı değiştirme. Push hatası varsa commit'i silmeden hata metnini raporla.
