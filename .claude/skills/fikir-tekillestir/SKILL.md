---
name: fikir-tekillestir
description: workspace/agentic_reviews altındaki yeni geliştirme fikirlerini tekilleştirir (aynı sekme/değişiklik tipi için tek `-NNN-adet` dosyası). Yeni fikirler geldi, fikirleri tekilleştir, tekrarlı fikirler dendiğinde kullan.
---

# Fikir tekilleştirme

`workspace/agentic_reviews/` fikirlerin tek kayıt kaynağıdır. Ham dosyalar git dışıdır (çok sık üretilir); operatörün bu beceriyle birleştirdiği `*-adet*.md` dosyaları filtreden geçmiş sayılır ve commit edilir (`.gitignore` istisnası, 2026-12-25). Keşif ve üretim her çalışmada aynı bulguyu yeni `YYYY-MM-DD-NN-review.md` olarak yazar; bunları tek dosyada topla.

1. Kuru çalışma (dosya değiştirmez, planı yazar):
   `python .claude/skills/fikir-tekillestir/merge_ideas.py workspace/agentic_reviews`
2. Planı gözden geçir: gruplar mantıklı mı, birleşen satırlar aynı sekme ve değişiklik tipi mi.
3. Uygula: aynı komuta `apply` ekle.

Kurallar:
- Birleşen dosya `YYYY-MM-DD-<adet 3 hane>-adet[-N].md` adını alır; `id` alanı ve `**ID:**` satırı yeni adla güncellenir. Eski `*-adet*.md` dosyalarına dokunulmaz.
- Keşif fikirlerinde (açıklama sonunda JSON) `source`+`tab`+`changes` aynıysa sütunlar `columns` listesine girer, `count` kaç bulgu olduğunu verir.
- `merge_ideas.py` yalnızca birebir aynı fikirleri birleştirir. Anlamca yakın birleştirme yalnızca operatör istediğinde yapılır: fikirleri oku, kümeleri sen belirle (başlık, açıklama, üyeler) ve manifest JSON'u yaz, sonra `python .claude/skills/fikir-tekillestir/merge_clusters.py workspace/agentic_reviews manifest.json [apply]`. Önce dizini yedekle. Operatörün verdiği ilkeler (ör. başlık eksikliği hata değildir) küme açıklamalarına yazılır; ilkeye aykırı varsayımlı fikirler yeniden çerçevelenir. Üyelerin dolu değerlendirmeleri korunur.
- Keşif (`Kaynak bağlamını incele`) fikirleri sekme bazında (kaynak+sekme adı, boşluk/unicode normalize) tek dosyada birleşir.
- Durumu `OPEN` dışında olan ya da değerlendirmesi dolu fikirleri birleştirmeden önce kontrol et; değerlendirme metnini kaybetme.
- Dizin kod tarafından kullanılır; silme, yalnızca bu script'in birleştirdiği dosyaları kaldırır.
- `DevelopmentIdeaStore` `-adet` dosyalarını da okur (gece incelemesi, üreticinin tekrar kontrolü; "Birleşen fikirler" başlıkları dahil). Meta `id` dosya adıyla aynı olmalı; değilse dosya atlanır.
- Küme kararı durumla işaretlenir (`IDEA_STATUSES`): uygulandı → `DONE`, operatör ilkesiyle reddedildi/gürültü → `SKIPPED`, teknik olarak imkânsız → `BLOCKED`, sonraki işe kalan → `OPEN`. Gerekçe değerlendirme bölümünün başına `**Operatör kararı (tarih):**` satırıyla yazılır.
- Kümelemeden ve durum kararından önce kök `CAKISMALAR.md` "Bağlayıcı kararlar" okunur; bir karara aykırı fikir `SKIPPED` olur, gerekçede ilgili karar anılır.
- Operatör ilkesi (2026-12-22): başlık zayıflığı olağandır (rapor/form ekranları); başlık tamamlama/standardizasyon fikirleri `SKIPPED`. Absürt başlık yalnızca `layout:` yorum notu konusudur.
