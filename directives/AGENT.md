# Yönerge dizini notları (`directives/`)

> Son doğrulama: 2026-12-08 · Üst proje kuralları [../AGENT.md](../AGENT.md).

## Hangi dosya ne zaman okunur — ⚠️ canlı prompt riski

- **Çalışan ajanın sistem promptuna girenler** (`agent_engine.load_system_instruction`, her çağrıda diskten okunur): `CONSTITUTION.md`, `CAPABILITIES_GAS.md`, `ESCALATION_PROTOCOL.md` ve `workspace/MEMORY_LOG.md`. Bu dosyalarda yapılan **her düzenleme canlı ajanın davranışını anında değiştirir**; operatör onayı olmadan düzenleme, her değişikliği kodla/testle doğrula.
- `INTERNAL_ANALYSIS.md` prompta girmez; geliştirme/planlama yöntem belgesidir. Admin paneli `/directives` ile `*.md` dosyalarını listeler ve düzenleyebilir (admin-only).
- Yönerge düzenlemesinden önce kök `CAKISMALAR.md` okunur; canlı istemdeki çakışmalar orada en acil sınıftır (ör. Ç1, 2026-12-25'te çözüldü: `CONSTITUTION.md` dış e-posta satırları).
- Politika kaynağı bu dosyalardır; kodla çelişirse önce ilgili kod ve testleri doğrula, sonra yönergeyi eşleştir. Bir yönergeyi koddan bağımsız güncelleme. Geçmiş talimatı koru; çözülmüş/eskimiş kuralı nedenini belirtmeden silme.

## Düzeltilen eski satırlar (2026-12-08, operatör onayıyla — kök R11 kapandı)

- `CAPABILITIES_GAS.md`: gece incelemesi "02:30 / Sonnet" → "19:00 / Gemini" (kod: `NIGHTLY_REVIEW_HOUR = 19`, arka plan işleri `gemini_only`). "CSV çek + pandas" satırı → GAS'ın hesaplanmış özet araçları; sohbet ajanında CSV/pandas aracı yok (`sheet_analyze_large_csv` yalnızca `mcp_bridge.py`'deki MCP aracıdır, `agent_engine`'e bağlı değil; `pandas` `pyproject.toml`'da bağımlılık olarak durur).
- `CONSTITUTION.md`: var olmayan `gas_project/src/core_*.js` → `gas_project/src/` altındaki GAS dosyaları.
- `INTERNAL_ANALYSIS.md`: "CSV'yi Python/pandas ile işle" → GAS tarafı özetler; "beklemede/yeni endpoint yayınlanmamıştır" paragrafı güncel duruma çekildi (ilgili kişi listesi/dış servis hâlâ "yok" varsayımı **kodda doğrulanmadı**).
- Bilerek **değiştirilmedi**: `CAPABILITIES_GAS.md` "GAS Kod Güncelleme ve Dağıtım Durumu" (sohbet ajanı için doğru; geliştirme oturumları `deploy.ps1` ile dağıtabilir). Gündüz gözetimi "08–18, 12–13 hariç" koda uygun.
- ~~Hâlâ açık: README'deki "09:00–18:00" izleme saati (kod 08–18, öğle arası hariç).~~ **DÜZELTİLDİ (2026-12-25, CAKISMALAR Ç6).**

## Diğer kurallar

- Uygulama kalıcı SQLite verisi `settings.database_path`'tedir (varsayılan `workspace/nora.sqlite3`); modül başına yeni DB açma. Şema yalnızca `platform/database/schema.py`'de değil, store'ların kendi `CREATE TABLE`'larındadır (migration yok); mevcut tabloya sütun eklerken geliştirme DB'sine elle `ALTER` uygula. `workspace/agentic_reviews/`, `agentic_plans/`, `escalations/` kod tarafından kullanılan çalışma dizinleridir.
- E-posta, kişi doğrulama, veri okuma ve üst akıl yükseltme kurallarını gevşetme.
- Sır, kişisel veri, gerçek kullanıcı e-posta gövdesi veya kimlik bilgisi ekleme.

## Bu dosyayı ne zaman güncelle

Bir yönerge eklenir/silinir, prompt'a giren dosya listesi (`agent_engine.py:432`) değişir veya yukarıdaki eskimiş satırlardan biri düzeltilirse (satırı çiz, kök R11'i güncelle).
