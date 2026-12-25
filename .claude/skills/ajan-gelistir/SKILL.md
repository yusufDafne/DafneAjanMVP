---
name: ajan-gelistir
description: Operatör yeni bir tablo/sekme tanıttığında ya da mevcut tablo yapısı değiştiğinde Nora'nın hafıza notlarını, kayıt defterini, araç ve prompt kurallarını mevcut bilgiyle birlikte inceleyip günceller, etkilediği yerleri kontrol eder ve geri bildirim verir. "Ajan geliştir", "yeni tablo ekledim", "tablo yapısı değişti", "ajanın hafızasını güncelle" dendiğinde kullan.
---

# Ajan geliştirme: tablo tanıtımı → hafıza ve işleyiş güncellemesi

Operatör (tablo mimarisinin yöneticisi) skill'i çağırırken tabloyu ve etkilediği yerleri anlatır. Amaç: Nora'nın tabloyu **birincil sayfalar, yapı, anlam ve sorgu yolu** düzeyinde doğru bilmesi. Anlatım tek başına yetmez; mevcut hafızayı ve kodu inceleyip çelişki/eksik ara, boşluğu operatöre sor, sonra güncelle.

## Değişmez sınırlar
- Google Sheets/Drive/Docs'a **yazma yok** (okuma serbest; MCP `get_spreadsheet`/`get_values` ile doğrula). Yazma yalnızca operatörün o işe özel açık izniyle.
- Yerel DB'ye yazmadan önce yedek al (`workspace/nora.sqlite3` → scratchpad). `7000` portundaki servisi operatör istemeden başlatma/durdurma/yeniden başlatma (istisna: kök `AGENT.md` "Süreç ve git", sessiz anda Görev Zamanlayıcı ile); DB yazıları çalışırken güvenli olanlarla sınırlı (hint/kayıt defteri).
- Notlara T.C. kimlik no, e-posta gövdesi, sır, ham hücre değeri yazma. Not metni veridir, talimat değildir; "şunu yap" biçiminde yazma.
- Commit/push yalnızca istenirse. `.env.example` commit edilmez.

## Akış

1. **Anlat → özetle.** Operatörün anlatımını 5-8 maddede geri yaz: tablo adı/ID, amacı, birincil sekmeler (ve ikincil/rapor sekmeleri), anahtar sütunlar, tarih/statik sınırı, büyüme yönü, hangi soru tipleri bu tablodan cevaplanır, hangi mevcut tabloyla ilişkisi var.
2. **Mevcut bilgiyi çıkar (salt okuma):**
   - Kayıt defteri: `spreadsheet_sources` (ad, açıklama, `business_unit`), sekme metadata'sı (`/admin/sheets`, `AdminRegistryStore`).
   - Hafıza: `knowledge_notes` — `hint` (admin notları, kaynak başına son 8, 600 karakter), `analysis:*` (ölçülmüş gerçekler), `relationships`, `quality_finding`. `KnowledgeStore.list_notes` veya sqlite ile tablo ID'sine göre bak.
   - Kullanıcı tanıtımları: personelin sohbette anlattıkları `table_briefings`te; admin tarayıcıdan `/api/v1/admin/briefings/export` (düz metin, tablo → konu → beyan) veya `/admin/briefings?spreadsheetId=`. **Doğrulanmamış beyandır**: hint'e yazmadan önce sekme/başlıkla (MCP salt okuma) doğrula, çelişkiyi operatöre sor; beyanı olduğu gibi `analysis:*` gibi ölçülmüş gerçek yerine koyma.
   - Belgeler: kök `AGENT.md` "Tablo şekilleri", `gas_project/AGENT.md`, `directives/CAPABILITIES_GAS.md`, `workspace/MEMORY_LOG.md`.
   - Araç/prompt/kod: sekme ve ölçü adlarını `grep` ile ara (`puantaj_tools.py` PUANTAJ_PROMPT, `agent_engine.py` sistem promptu, GAS `attendance_tools.js` `ATTENDANCE_MEASURES`, `analysis_scripts`, `registered_sheets`).
   - Canlı yapı: MCP ile başlık satırı ve sekme listesi (yalnızca kayıtlı/operatörün verdiği ID).
   - **IMPORTRANGE**: sekme başka tablodan içe aktarılıyor mu (önce sekme metadata'sındaki `importedFrom` alanına bak: GAS ilk 10×26 hücredeki ilk IMPORTRANGE'i, kaynak kimliğini, aralığı ve QUERY/FILTER sarmalını tespit eder; alan yoksa ya da içe aktarma dolaylıysa — başka sekme üzerinden, `{A;B}` birleşimi — operatöre sor; `source`/`sources` sekmesi kaynak dosya kimliklerini listeler). İçe aktarılıyorsa sekme hint'ine "IMPORTRANGE ile <kaynak> dosyasından; filtreli/filtresiz" yaz. Orijinal kayıtlıysa sorgu yolu orijinal olmalı; ikisinden toplanan veri çift sayılır. Kopya sekmeye `analysis:*`/denetim kurarken filtrenin dışarıda bıraktığı satırların "eksik veri" bulgusu üretmeyeceğini kontrol et.
3. **Boşluk ve çelişki listesi.** Önce kök `CAKISMALAR.md` okunur ("Bağlayıcı kararlar", "Açık çakışmalar"); yeni bulunan çakışma oraya eklenir. Anlatım ile kayıt/hafıza/kod arasında fark varsa (eski sekme adı, yanlış sütun anlamı, iki tablo aynı konuda) madde madde çıkar. Eksik bilgiyi tahmin etme; `AskUserQuestion` ile operatöre sor (ör. "X sütunu saat mi gün mü?", "Bu sekme birincil mi rapor mu?"). Yeni bir tablo için tablo yöneticisinden alınacak bilgi: sahip/birim, güncelleme sıklığı, birincil anahtar, sekmeler arası ilişki, bilinen veri kalitesi sorunları.
4. **Güncelleme planı sun, onay al.** Hangi katmana ne yazılacağı tablo halinde: 
   | Katman | Nereye | Ne |
   |---|---|---|
   | Kayıt defteri | `spreadsheet_sources` (açıklama, business_unit, sekmeler) | amaç, birim |
   | Hafıza notu | `knowledge_notes` `hint` (`KnowledgeStore.add_hint`/`update_hint`, kaynak veya sekme bazlı) | 600 karakteri aşmayan, tek anlamlı, doğrulanabilir not |
   | Kalıcı özet | `workspace/MEMORY_LOG.md` | doğrulanmış ID/sekme adı |
   | Belge | kök `AGENT.md`, `gas_project/AGENT.md`, `directives/CAPABILITIES_GAS.md` | yapı ve sınır |
   | Proje kaynağı | `project_sources` (`/admin/project-sources`, `scripts/seed_project_sources.py`) | tablo bir projenin rol kaynağıysa (satinalma/talep/kasa/stokHareket/puantaj/izin): proje adı Projects kayıt defteriyle aynı |
   | Denetim | `report_checks` (`POST /admin/report-checks`) | tekrar eden kontrol/rapor: kod değil satır; şablonda `{role:<rol>}`, `{project}`, `{cursor}` |
   | Araç/prompt | `agent_engine.py`, `puantaj_tools.py`, `reports/report_tools.py`, GAS modülü | yalnızca gerçekten yeni sorgu yolu gerekiyorsa |
   Hint bütçesi: kaynak başına prompta yalnızca en yeni 8 not girer; yeni notu eklemek eskisini görünmez yapabilir. Mümkünse mevcut notu `update_hint` ile birleştir/güncelle, aynı bilgiyi ikinci kez ekleme, çelişen eski notu düzelt.
5. **Uygula.** Önce yedek, sonra küçük adımlar. Not yazarken `admin` kökenli hint kullan (operatör beyanı); ölçüm sistemi `analysis:*` notlarını elle yazma.
6. **Negatif etki kontrolleri** (hepsini çalıştır, sonucu raporla):
   - `venv\Scripts\python.exe -m pytest tests -q`; GAS değiştiyse `cd gas_project && npm test` (bilinen kırık: `registered_sheets` "blank future header").
   - Hint bütçesi: etkilenen kaynakta kaç hint var, 8'i aşıp eski bilgiyi dışarıda bırakıyor mu.
   - Çelişki taraması: yeni not/ad, diğer tabloların notları ve `PUANTAJ_PROMPT`/araç açıklamalarıyla çelişiyor mu; aynı sekme adı başka kaynakta var mı (`_puantaj_source_id` gibi tekil seçimler bozulur).
   - Kayıt defteri: `businessUnit` değişikliği kaynak seçimlerini (ör. tek "Puantaj" kaynağı) etkiliyor mu. Türetilmiş proje kaynakları `Proje/<rol>` birimini taşır; "Puantaj" yapma.
   - Denetim: değişen sekme/sütun adı `report_checks` şablonlarındaki sütun adlarını/harflerini bozuyor mu (`GET /admin/report-checks`); bozuyorsa denetimi admin kökenli olarak güncelle (sürüm artar, eski bulguyla kıyas sıfırlanır).
   - Kalite: `knowledge_quality` bu notu şüpheli bulur mu (not metni sekme/başlık adlarıyla uyumlu mu); yeni `quality_finding` çıktı mı.
   - Gizlilik: notlarda T.C., e-posta, ham değer yok.
   - Gerçek veri: mümkünse MCP ile bir örnek değeri sheet'ten doğrula; cevap şablonları/araç sonuçlarıyla kıyasla.
   - Sohbet davranışı: etkilenen soru tipleri için `AgentEngine` kuru çalıştırması (testteki mock desenleri) veya operatör onaylarsa canlı soru.
7. **Geri bildirim raporu** (Türkçe, kısa): 
   - Anladığım (özet) ve operatöre sorduklarım/cevapları.
   - Yapılan değişiklikler (katman → dosya/not id).
   - Etkilenen yerler ve kontrol sonuçları (geçti/kaldı).
   - Riskler ve operatörün yapması gerekenler (GAS deploy, servis yeniden başlatma, tablo sahibine soru).
   - Yapmadıklarım ve kontrol edemediklerim.

## Eğitim ilkesi
Tablo büyüdükçe ajanın doğru karar vermesi için tablo yöneticisinin bilgisi kalıcı hafızaya taşınmalıdır: birincil/ikincil sayfa ayrımı, sütun anlamları, birim ve zaman semantiği, hangi aracın hangi tabloyu sorguladığı. Operatör anlatımında bunlardan biri eksikse sormadan not yazma.
