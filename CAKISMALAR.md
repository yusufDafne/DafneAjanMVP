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
- Kurum içi yalnızca dafneconstruction.com alan adıdır, gmail dahil diğerleri kurum dışıdır; bu ayrım yalnızca alıcıya uygulanır, gövdedeki adres değiştirilmez ve adres uydurulmaz; Nora'nın kendi Gmail posta kutusu kurum dışı taraf sayılmaz.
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
| — | — | Açık çakışma yok (2026-12-25). Yeni madde `Ç10`'dan başlar. | | | |

## Çözülenler

| No | Tarih | Çakışma | Çözüm |
|---|---|---|---|
| — | 2026-12-24 | Kök 12 2. basamak koşulu ("1. basamak 2 hafta çalışsın") ↔ operatörün 2. basamağı hemen istemesi | Operatör kararı kazandı; plan satırına not düşüldü. |
| — | 2026-12-25 | `CAPABILITIES_GAS.md` "e-posta gövdesinde markdown tablosu" ↔ operatör kararı (biçimli veri HTML) | Yönerge satırı ve `send_internal_email` açıklaması HTML'e çekildi. |
| Ç1 | 2026-12-25 | `CONSTITUTION.md` satır 11–13 ve 41 ("kurum dışı yanıt admin onayı için taslak kalır") ↔ dış e-posta kararı (2026-12-23) ve kod | Operatör onayıyla dört cümle yeni kurala çekildi: dış göndericiye yanıt ya da taslak yok, iç kişiye veya Yusuf'a iletilir, özellik talebi fikir olarak kaydedilir. Aynı dosyada satır 39'daki "düz metin e-posta" ifadesi HTML şablona çekildi. |
| Ç2 | 2026-12-25 | AGENT.md "port 7000'i kullanıcı istemeden yeniden başlatma" ve `ajan-gelistir` ↔ oturum pratiği | Operatör kararı: geliştirme işinde, son gerçek tur 90 saniyeden eskiyse Görev Zamanlayıcı ile yeniden başlatma serbest; uzun kesintide bakım modu. AGENT.md "Süreç ve git" ve beceri güncellendi. |
| Ç3 | 2026-12-25 | AGENT.md "Önce ölç" (her değişiklikten önce gündüz canlı koşu) ↔ canlı koşu geceye kararı (2026-12-25) | Kural yeniden yazıldı: gündüz pytest ve gerekirse etkilenen vakalar 1 tekrar, tam karşılaştırma gece; Faz Ö'ye kadar gece koşusu elle, sonra `nightly_eval`. |
| Ç4 | 2026-12-25 | Kök 13 §7 model merdiveni ↔ "arka plan yalnızca Gemini" | §7'ye merdivenin yalnızca Gemini modellerinden kurulacağı yazıldı; sohbet yolunun Claude ile ölçülmesi ayrı operatör kararı. |
| Ç5 | 2026-12-25 | Hiyerarşik araç seti iki planda (`~/.claude/plans/…` Faz 4 ↔ Kök 13 §7) | İki plana karşılıklı not: tasarım Faz 4'te, ölçüm ve kalma kararı §7'de. |
| Ç6 | 2026-12-25 | README "09:00–18:00" ↔ kod (`system_monitor.py`: 08–18, 12–13 hariç) | README satırı koda çekildi; `directives/AGENT.md` notu kapatıldı. |
| Ç7 | 2026-12-25 | AGENT.md "Tablo gerçeği … yapılmadı" ↔ kod | Doğrulandı: fikir bağlamında başlık ölçüsü yok, üretici istemi kuralı taşıyor. Keşif işi eksik başlıkta `completed_with_errors` diyordu → düzeltildi (`autonomous_discovery.py`), admin özeti "serbest yapılı sekme". AGENT.md satırı ve "Başlık-direnci" notu güncellendi. |
| Ç8 | 2026-12-25 | `AjanGelistirmeFikirleri.md` silinmiş `plan-08` bağlantısı | Durum "uygulandı (2026-12-24)", bağlantı `UygulananPlanlar.md`. Aynı taramada Kök 12 planının "2. basamak uygulanıyor" satırı da güncellendi. |
| Ç9 | 2026-12-25 | Admin IP maskesi (`admin_access`) ve kimlik talimatı ("yönetici cihazının ağ adresini, portunu açıklama") ↔ erişim adresi bilgisi (http://IP:7000) | Operatör kararı: IP yalnızca bağlantı adresi biçiminde (`://IP`) maskelenmez, diğer geçişlerde maske sürer. Kimlik talimatı: hangi cihazın yönetici olduğu ve yönetim mekanizması gizli; kullanıcı erişim adresi paylaşılabilir. Canlı: tanıtımda adres doğru verildi. |

## Madde ekleme biçimi

- **No:** sıradaki `Ç<n>`. Çözülen madde numarasını korur.
- **Nerede:** iki tarafın dosya ve satır ya da bölüm adı.
- **Çakışma:** neden çakıştığı, bir iki cümle.
- **Önerilen çözüm:** ne değişmeli.
- **Bekleyen:** kim ya da ne. Canlı istemi etkileyen değişiklik için operatör onayı gerekir.
- Çakışmayı çözmek için dosya değiştirildiyse kök `AGENT.md` değişiklik günlüğüne de yazılır.
