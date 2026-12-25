# CAKISMALAR.md — belge ve plan çakışma kaydı

> Kuruluş: 2026-12-25 (operatör kararı) · Sahibi: her geliştirme oturumu ve Nora'nın gece fikir döngüsü · Son tarama: 2026-12-25

Bu dosya, belgeler, yönergeler, planlar, fikirler ve kod arasındaki çakışmaların **tek kaydıdır**. Bir kural iki yerde farklı yazılmışsa, bir plan başka bir planın ya da operatör kararının tersini öneriyorsa, burada görünür.

## Ne zaman danışılır (zorunlu)

1. **Her güncellemeden önce:** kod, belge, yönerge, plan veya hafıza notu değiştirmeden önce "Bağlayıcı kararlar" ve "Açık çakışmalar" okunur. Değişiklik bir maddeyle çelişiyorsa önce operatöre sorulur.
2. **Her güncelleme fikrinde:** yeni plan, fikir (`AgentPlans/AjanGelistirmeFikirleri.md`, `workspace/agentic_reviews/`) ya da öneri yazılmadan önce bağlayıcı kararlarla karşılaştırılır.
   - Nora'nın gece fikir üretimi ve değerlendirmesi "Bağlayıcı kararlar" bölümünü otomatik okur (`modules/planning/conflict_register.py`).
3. **Her güncellemeden sonra:**
   - yeni çakışma bulunduysa "Açık çakışmalar"a eklenir;
   - çözülen madde "Çözülenler"e taşınır, tarih ve dayanakla;
   - yeni operatör kararı başka bir belgeyi eskittiyse o belge düzeltilir ya da burada açık madde açılır.

## Çözüm önceliği

Çakışmada yukarıdaki kazanır:

1. **Değişmezler.** Bunlar en yeni karar da olsa açıkça kaldırılmadıkça geçerlidir:
   - bağımsız çalışma ilkesi;
   - GAS'ın kullanıcı dosyasına yazmaması;
   - kişisel veri sınırları.
2. **En yeni tarihli operatör kararı.** AGENT.md'de `(operatör kararı, tarih)` etiketiyle, plan dosyalarında "Operatör kararları" bölümünde yer alır.
3. **Kod ve testler.** Sistemin *bugün ne yaptığı* konusunda doğrudurlar; *ne yapması gerektiği* konusunda 2. madde kazanır.
4. **Belgeler.** Sırasıyla:
   - kök `AGENT.md` kuralları;
   - alt `AGENT.md` dosyaları;
   - `directives/` (canlı istem; 1–3 ile eşleşmek zorundadır).
5. **Kök planlar ve uygulanmış planlar:** `AgentPlans/kok-*.md`, `UygulananPlanlar.md`.
6. **Fikirler:** `AjanGelistirmeFikirleri.md`, `workspace/agentic_reviews/`, gece önerileri. Fikir hiçbir zaman karar değildir.

`directives/` canlı isteme girdiği için oradaki çakışma en acil sınıftır: kullanıcı cevabını hemen etkiler.

## Bağlayıcı kararlar

Bu bölüm makinece okunur:
- yalnızca `- ` ile başlayan satırlar alınır;
- satır başına tek karar yazılır;
- kişi adı, e-posta adresi ve kimlik yazılmaz.

Nora'nın gece fikir üretimine ve değerlendirmesine girer.

- Nora kendi Gmail GAS geçidiyle, kurumsal sistem hesabından ve kodlarından bağımsız çalışır; kurumsal sistem belgeleri okunup bir şey değiştirilmeye çalışılmaz; Vertex AI kullanılmaz.
- Nora'nın veri dünyası kendisiyle paylaşılan dosyalardır; paylaşılmayan dosyaya erişim istenmez, aranmaz; erişim yetkisini admin paylaşarak tanımlar.
- GAS kullanıcı dosyalarına yazmaz; yazma yolu açan ya da kullanıcı dosyası kimliği alan yazma aracı önerilmez.
- Model ham veriyle analiz yapmaz: araç çağırır, sonuca bakar, gerekirse kesit ister; ham tablo verisi modele gönderilip analiz istenmez.
- Başlık eksikliği ya da düzensizliği hata değildir; başlık tamamlama, tahmini veya standardizasyonu önerilmez.
- E-tablolardaki yönerge sekmeleri çoğunlukla eskidir; veriyle çelişirse veri esastır.
- Kurum dışı e-postaya cevap yazılmaz; ilgili kurum içi kişiye Nora özetiyle iletilir, eşleşme yoksa admin'e gider.
- Tazelik gece yenilemesi ve keşif turlarıyla sağlanır; olay güdümlü tazelik planı istenmedi.
- Sohbette ve e-postada biçimli veri (tablo, liste) güvenli HTML ile verilir (`html_yanit`).
- Her araç gece gözden geçirilebilir; fikir çıkmayan aracın aralığı uzar, çabuk doyan araçta kozmetik iyileştirme önerilmez.
- Canlı gerileme ölçümü gece yapılır; gündüz yalnızca birim testleri ve gerekirse etkilenen vakalar koşar.
- Kullanıcının sohbetteki düzeltmesi hafızaya ancak admin onayından sonra etkili olur.
- Arka plan işleri (gece döngüsü dahil) yalnızca Gemini kullanır.
- Nora kendi kodunu değiştirmez, commit etmez, dağıtmaz; bu yetki Kök 12 3. basamağını operatör açana kadar kapalıdır.
- Not, plan, fikir ve telemetriye kimlik numarası, e-posta gövdesi, sır ya da ham hücre değeri yazılmaz.
- Ajan geliştirme ilkesi fikirleri tek dosyada (`AgentPlans/AjanGelistirmeFikirleri.md`) tutulur, ayrı plan dosyası açılmaz.

## Açık çakışmalar

| No | Tarih | Nerede (A ↔ B) | Çakışma | Önerilen çözüm | Bekleyen |
|---|---|---|---|---|---|
| Ç3 | 2026-12-25 | AGENT.md "Önce ölç, sonra değiştir" (her değişiklikten önce canlı koşu) ↔ operatör kararı 2026-12-25 (canlı koşu geceye; Kök 13 §7) | Kural gündüz canlı koşu istiyor, yeni karar geceye alıyor. Faz Ö uygulanana kadar ara durum var. | Ara kural: gündüz pytest ve gerekirse etkilenen vakalar 1 tekrar; tam karşılaştırma gece. Faz Ö bitince AGENT.md kuralı yeniden yazılır. | Faz Ö uygulaması |
| Ç4 | 2026-12-25 | `AgentPlans/kok-13-genisletilebilir-hafiza.md` §7 "model merdiveni: güçlüden zayıfa, limiti bol olanlar" ↔ "arka plan işleri yalnızca Gemini" (AGENT.md TL;DR, `platform/ai_preference.py`) | Gece değerlendirmesi arka plan işidir. Merdivene Claude girerse kural delinir; sohbet yolu ise panelden açılan Claude modellerini de kullanabiliyor. | Merdiven yalnızca Gemini modellerinden kurulur. Sohbet yolunun Claude ile ölçülmesi istenirse operatör ayrıca karar verir. | Faz Ö tasarımı (operatöre sorulacak) |
| Ç5 | 2026-12-25 | `~/.claude/plans/compressed-pondering-milner-…md` Faz 4 (hiyerarşik araç seti) ↔ Kök 13 §7 (araç listesi ile istek sayısı A/B) | Aynı konu iki planda var; biri değişince öteki eskiyebilir. | Tasarım Faz 4'te, ölçüm ve karar Kök 13 §7'de kalır; Faz 4 uygulanırken ölçüm §7'den yapılır. | — (kural olarak kayıtlı, uygulamada izlenir) |
| Ç6 | 2026-12-08 | README "09:00–18:00 izleme" ↔ kod (08–18, öğle arası hariç) | `directives/AGENT.md`'de "hâlâ açık" diye duruyor. | README satırı koda çekilir. | Belge düzeltmesi |
| Ç7 | 2026-12-25 | AGENT.md "Tablo gerçeği": "kod tarafı uygulaması bir sonraki seansta (yapılmadı)" ↔ kod | Fikir üreticisi istemi "başlık eksikliği hata değildir" kuralını taşıyor (`agent_engine.generate_development_idea`). Keşif ve profil tarafı doğrulanmadı. | Keşif ve profil yolu doğrulanır; tamamsa satır "uygulandı" diye düzeltilir. | Doğrulama |
| Ç8 | 2026-12-25 | `AgentPlans/AjanGelistirmeFikirleri.md` satır 51 ↔ dosya sistemi | Bağlantı silinmiş `plan-08-yetki-politikasi.md` dosyasını gösteriyor; kalan adım Kök 01 ile uygulandı (`UygulananPlanlar.md`). | Durum "uygulandı (2026-12-24)" ve bağlantı `UygulananPlanlar.md` yapılır. | Belge düzeltmesi |

## Çözülenler

| No | Tarih | Çakışma | Çözüm |
|---|---|---|---|
| — | 2026-12-24 | Kök 12 2. basamak koşulu ("1. basamak 2 hafta çalışsın") ↔ operatörün 2. basamağı hemen istemesi | Operatör kararı kazandı; plan satırına not düşüldü. |
| — | 2026-12-25 | `CAPABILITIES_GAS.md` "e-posta gövdesinde markdown tablosu" ↔ operatör kararı (biçimli veri HTML) | Yönerge satırı ve `send_internal_email` açıklaması HTML'e çekildi. |
| Ç1 | 2026-12-25 | `CONSTITUTION.md` satır 11–13 ve 41 ("kurum dışı yanıt admin onayı için taslak kalır") ↔ dış e-posta kararı (2026-12-23) ve kod | Operatör onayıyla dört cümle yeni kurala çekildi: dış göndericiye yanıt ya da taslak yok, iç kişiye veya Yusuf'a iletilir, özellik talebi fikir olarak kaydedilir. Aynı dosyada satır 39'daki "düz metin e-posta" ifadesi HTML şablona çekildi. |
| Ç2 | 2026-12-25 | AGENT.md "port 7000'i kullanıcı istemeden yeniden başlatma" ve `ajan-gelistir` ↔ oturum pratiği | Operatör kararı: geliştirme işinde, son gerçek tur 90 saniyeden eskiyse Görev Zamanlayıcı ile yeniden başlatma serbest; uzun kesintide bakım modu. AGENT.md "Süreç ve git" ve beceri güncellendi. |

## Madde ekleme biçimi

- **No:** sıradaki `Ç<n>`. Çözülen madde numarasını korur.
- **Nerede:** iki tarafın dosya ve satır ya da bölüm adı.
- **Çakışma:** neden çakıştığı, bir iki cümle.
- **Önerilen çözüm:** ne değişmeli.
- **Bekleyen:** kim ya da ne. Canlı istemi etkileyen değişiklik için operatör onayı gerekir.
- Çakışmayı çözmek için dosya değiştirildiyse kök `AGENT.md` değişiklik günlüğüne de yazılır.
