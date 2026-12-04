# Yönerge dizini notları

Bu rehber `directives/` içindir; üst proje kuralları [../AGENT.md](../AGENT.md)'de.

- `CONSTITUTION.md`, `ESCALATION_PROTOCOL.md` ve GAS yetenek belgeleri davranış/politika kaynağıdır. İlgili değişiklikten önce oku; bir yönergeyi koddan bağımsız güncelleme.
- Uygulama kalıcı SQLite verisi `settings.database_path` içinde tutulur (varsayılan `workspace/nora.sqlite3`). Modül başına yeni veritabanı açma; Şema `nora/platform/database/schema.py` içindedir (migration yok); mevcut tabloya sütun eklerken geliştirme DB'sine elle ALTER uygula. `workspace/agentic_reviews/`, `workspace/agentic_plans/` ve `workspace/escalations/` kod tarafından kullanılan çalışma dizinleridir.
- E-posta, kişi doğrulama, veri okuma ve üst akıl yükseltme kurallarını gevşetme. Çelişki görürsen ilgili kod ve testleri doğrula, sonra yönergeyi eşleştir.
- Sır, kişisel veri, gerçek kullanıcı e-posta gövdesi veya kimlik bilgisi ekleme. Geçmiş talimatı koru; çözülmüş/eskimiş kuralı nedenini belirtmeden silme.
