# Kök ajan geliştirme planları (2026-12-23)

**Durum: Uygulandı (2026-12-24).** Plan dosyaları kurala göre `UygulananPlanlar.md`'ye taşınıp silindi; ayrıntı kök `AGENT.md` değişiklik günlüğünde. Bu dosya dizin, operatör kararları ve inceleme eşlemesi kaydı olarak kalır.

Kurum içi bir ajanın sahip olması gerekenler ve Nora'nın bugünkü durumu birlikte düşünülerek yazılan temel planlar. Sayı sabit değildir; operatör kararıyla plan eklenir ya da silinir.

## Temel işleyiş (operatör kararı, 2026-12-23 — bütün planların üstünde)
- **Bağımsızlık:** Nora, kurumsal sistemden (`sistem@dafneconstruction.com`, SistemDafne) bağımsız çalışır. Kendi Gmail hesabındaki GAS ağ geçidinde kalır; kurumsal hesaba taşınmaz; Vertex AI kullanılmaz.
- **Paylaşım izindir:** Nora yalnızca sahiplerinin kendisiyle paylaştığı dosyalarda çalışır. `dafnepmc@gmail.com` dosyalarının erişimini operatör verir.
- **Çapraz kontrol:** paylaşılan bir dosyadan her türlü rapor çıkarılır. Dosya, paylaşılan diğer dosyalarla çapraz kontrol edilerek çıkarım yapılır. Hafıza bu dosyalardan kazanılır.
- **Sistem dokümanlarına dokunulmaz:** kurumsal altyapıya geçmek ya da sisteme uyum sağlamak için sistem dokümanları ve yapılandırma dosyaları okunup bir şey değiştirilmeye çalışılmaz.
- **Kota:** Gmail ve tüketici GAS kotalarına takılana kadar bu düzen sürer.
- **Hassas veri ve yetki:** veri yetkisini yönetici tabloyu paylaşarak verir; hassas tablolar paylaşılmaz. Kullanıcıları, yetkileri ve alışkanlıkları admin doğal dille besler. Şimdilik pilot ekip kullanır.
- **Sistem şeması:** admin verir (`workspace/seeds/sistem_semasi.json`). Sezgisel referanstır; güncellenince admin bildirir.
- **Yönergeler:** e-tablolardaki yönerge sekmeleri çoğunlukla eskidir; referans alınmaz, gerektiğinde "eski olabilir" bilinerek bakılır.
- **Tazelik:** mevcut yöntem sürer (olay güdümlü plan istenmedi).
- Ayrıntı kök `AGENT.md` "Bağımsız çalışma ilkesi"nde.

**Kaynaklar:**
- `workspace/agentic_reviews/` altındaki 47 inceleme ve `workspace/agentic_plans/` altındaki 1 plan;
- Nora'nın canlı GAS erişim kontrolü;
- operatör talebiyle bir kez yapılan `SistemDafne/` salt okunur keşfi. Bu keşfin tek çıktısı Kök 03'teki **paylaşım istek listesi**dir; kod ve belge bir daha okunmaz.

Hiçbir e-tabloya, Drive dosyasına ya da SistemDafne dosyasına yazılmadı. Sistem şeması operatörün sohbette verdiği içerikten kaydedildi.

## Planlar
| # | Plan | Bir cümleyle |
|---|---|---|
| 01 | Kullanıcı ve yetki | Admin kullanıcıyı, yetkiyi ve alışkanlığı doğal dille besler ("yetkisini al/ver"); kişi kaydı (`nora_users`); pilot ekip; kişiye bağlı hafıza; LAN'da cihaz ya da IP, e-postada adres ile tanıma |
| 02 | İzin temelli kaynak edinimi ve çapraz kontrol | **Temel işleyiş:** paylaşılan dosya fark edilir, tanınır; ortak anahtarlar değer döndürmeden ölçülür (önce şemanın önerdiği çiftler); ilişkilerden çapraz kontrol önerileri; Gmail kotası içinde |
| 03 | Veri kataloğu ve soy ağacı | Katalog yalnızca paylaşılan kaynaklardan (içe aktarım, anahtar, şablon ve şema kenarları); sekme türü gözlemle; paylaşım istek listesi |
| 04 | Alan raporları ve çapraz denetimler | Kasa↔finans, cari, bütçe, İSG, kişi künyesi; Nora'nın kendi araçlarıyla, operatör tarifiyle, şirket ekranıyla sayı tutarlılığı |
| 06 | Bilgi tabanı | Paylaşılan Docs ve toplantı notlarından kaynaklı cevap; yönerge sekmeleri `legacy` (eski olabilir) etiketli ve veriyle doğrulanır; toplantı karar ve eylem takibi |
| 07 | Proaktif asistan ve güvenli eylem | Abonelik; kişi başına günde tek sabah özeti, kota paylı; eylem yalnızca ön doldurulmuş ya da derin bağlantıyla |
| 08 | Değerlendirme v2 | Beklentiyi koşu anında kaynaktan hesaplayan oracle; izole ve tekrarlı koşu; hakem model |
| 09 | Gece öğrenme döngüsü | Bulgu → olay → küme → karar kartı → görev; beklenen dönüşüm ve gürültü kendiliğinden kapanır; gece içi tekrar yok; şema ↔ veri uyuşmazlığı kart olur |
| 10 | Güvenlik ve yönetişim | AI kaydı kademeli saklama; sırlar kasada; enjeksiyon savunması; denetim izi; bağımsızlık ve paylaşım ilkesinin politika testleri; hassas veri paylaşımla yönetilir, maskeleme güvenlik ağı |
| 11 | Sistem şemasıyla yönlendirilen keşif | Admin'in verdiği şema bilgi grafiğinin iskeleti: kaynak ↔ düğüm eşlemesi; kenarlardan çapraz kontrol hipotezleri; tarama yükü azalır; güncelleme ve fark akışı |
| 12 | [Kendini geliştirme merdiveni](kok-12-kendini-gelistirme-merdiveni.md) | Sorgu tarifi → bileşik sorgu → kod önerisi (PR) → sınırlı otomatik birleştirme; her basamak ölçümle açılır, fren yolları dokunulmaz. 1. ve 2. basamak uygulandı (2026-12-24) |
| 13 | [Genişletilebilir hafıza ve kendini geliştirme döngüsü](kok-13-genisletilebilir-hafiza.md) | Hafıza türü kaydı (yaz, doğrula, çağır, emekliye ayır), ortak köken/geçerlilik zarfı, tek çağırma yolu ve token bütçesi; sütun sözlüğü ve veri kalitesi bulgusu; gün içi sinyalden gece doğrulanmış hafızaya; tür başına A/B ölçümü (sonraki oturum) |

**Değişiklik notları:**
- Eski Kök 02 (kurumsal altyapıya geçiş: `sistem@`'e taşıma, Vertex AI) ve Kök 05 (olay güdümlü tazelik) operatör kararıyla **silindi**.
- Kök 02 temel işleyişin planı olarak yeniden yazıldı; Kök 11 admin'in verdiği sistem şemasıyla eklendi.
- `plan-08-yetki-politikasi.md`'nin kalan adımı (`allowed_tools`) Kök 01 ile uygulandı; dosya silindi.

## Önerilen sıra ve bağımlılık
1. **Kök 11** (şema) ve **Kök 02** (temel işleyiş): birlikte. Şema, ilişki keşfinin hangi çiftleri deneyeceğini söyler.
2. **Kök 01** (kullanıcı ve yetki): pilot ekip hemen tanıtılabilir; küçük.
3. **Kök 03** (katalog) ve **Kök 10** (yönetişim).
4. **Kök 08** (değerlendirme v2): davranış değiştiren adımlardan önce ölçüm.
5. **Kök 04** (alan raporları): paylaşılan dosyalar arttıkça.
6. **Kök 09** (gece döngüsü): Kök 03 sekme türü ve Kök 11 şema bağlamı üzerine.
7. **Kök 06** (bilgi tabanı) ve **Kök 07** (proaktif).

## Hemen yapılabilecekler
- **Nora'nın açabildiği ama kayıtlı olmayan 3 dosya:** Nora'nın GAS hesabı bunları bugün açabiliyor (zaten paylaşılmış). Admin panelinden yalnızca ID ile kaydedilmeleri yeterli.
  - DB_COSTCODES (`1kYUNcbZdTpCBzvRxIlFRexSl4JHDQUewH-15Do-gs2A`): maliyet kodu sözlüğü.
  - DB_COMPANIES (`1tWv_Pg_vWTYREEwmfy8po5G3tIM6NT39UI7jGB6HM_4`): firma ana verisi.
  - DB_PEOPLE (`1EYeqwBMgfzp7vgCz9UkfOtseLR49BkzWaB4uu53M6Ls`): kişi ana verisi. Paylaşılmış durumda; hassas alan taşıyorsa paylaşım kararı yöneticide.
  - Üçü kaydedilince şemanın "Dropdown" kenarları (DB Cost Codes / Firma VT / Peoples → Satınalma) hemen sözlük üyeliği denetimi olarak ölçülebilir (Kök 11).
- **Sistem şeması kaydedildi:** `workspace/seeds/sistem_semasi.json` (55 düğüm, 61 kenar; konum alanları atıldı). İlk kaynak ↔ düğüm eşlemesi Kök 11'de, admin onayını bekliyor.
- **Operatörün paylaşacakları:** Kök 03'teki listede `dafnepmc@` dosyaları (DB_CONTRACTS, Shahat Bütçe, GENEL PUANTAJ BİLGİLENDİRME) ve `sistem@` dosyaları (İzin Takip Merkez/Libya, Kısmi Yayın, Birim Fiyat, `ErisimBekleyenSSID.md`'deki 6 dosya) var. Bunlar Nora'nın GAS hesabıyla görüntüleyici olarak paylaşılınca gece senkronu alır. Kök 02 uygulanınca bu kendiliğinden fark edilir.
- **Eski yönergeden türetilen notlar:** hakediş admin notları 549–553 `Yönerge_R1`'den türetildi. Veriyle yeniden doğrulanmaları Kök 06'nın ilk adımı; notlar kendiliğinden değiştirilmez.
- **İzinler kaynağı:** `REPORT_PROMPT`'taki "İzinler" rolünün kaynağı İzin Takip Merkez ve İzin Takip Libya Shahat. Paylaşılıp `izin` rolüyle eklenince `planned_leaves` gerçek veriyle çalışır.

## Operatör kararları (toplu)
- Kök 02: paylaşılan dosyanın tek tıkla mı yoksa kendiliğinden mi kaydedileceği.
- Kök 01: kayıtsız kullanıcıya pilotta ne kadar cevap verileceği; Google oturumu kapısının ne zaman açılacağı.
- Kök 11: ilk kaynak ↔ düğüm eşlemesinin onayı; şema renklerinin anlamı (sezgi dosyada `colorHint`).
- Kök 07: varsayılan aboneler; kota darken öncelik sırası.
- Kök 10: AI kayıt saklama süreleri (R6); servis hesabı anahtarının (Nora'nın kullanmadığı) kasaya taşınması; T.C. sütunu taşıyan Kolay_Puantaj sekmesinin paylaşımda kalıp kalmayacağı.
- Kök 04: Finans (DATA_FIN) ve bütçe dosyalarının sahibinin bulunup paylaşım istenmesi.

## İncelemelerin işlenmesi (47 inceleme + 1 agentic plan)
Her dosya bir kök plana bağlandı; işlenemeyen dosya kalmadı, bu yüzden ek plan gerekmedi. 2026-12-24: Kök 09 ile işlendi — 43 dosya `workspace/agentic_reviews/archive/`'e taşındı (silinmedi), 4 açık karar kartı kaldı; durumlar SQLite `review_cards`'ta.

| Dosya | Başlık | Durum | İşlendiği plan | Beklenen sonuç |
|---|---|---|---|---|
| `2026-12-03-001-adet-3` | Kurumsal Belgeler İçin Çevrimdışı Hassas Veri Maskeleme ve Anonimleştirme Modülü | DONE | Kök 10 (güvenlik ağı olarak kalır; hassas tablo paylaşılmaz); Kök 09 arşiv | kapandı |
| `2026-12-03-001-adet-4` | Yerel Kurumsal Sıkça Sorulan Sorular (SSS) Tabanlı Akıllı Otomatik Yönlendirme | REVIEWED | Kök 06 (SSS ve yönlendirme) | plana işlendi |
| `2026-12-08-003-adet-2` | Toplantı transkriptlerinden karar/eylem takibi ve toplantı bağlamlı özetleme | REVIEWED | Kök 06 (karar çıkarımı) + Kök 07 (eylem hatırlatma) | plana işlendi |
| `2026-12-22-00-review` | Kaynak bağlamını incele: KASA_LBY_SHAHAT / gunlukhareket — sütun `MALİYET MERKEZİ`: empty_rate_increased | OPEN | Kök 09 `quality_drift` | karar kartı |
| `2026-12-22-001-adet-2` | Kaynak bağlamını incele: Puantaj ana veri / Kolay_Puantaj | REVIEWED | Kök 09 (expected_rollover (ay dönüşümü) adayı) | kendiliğinden kapanır |
| `2026-12-22-001-adet-3` | Kaynak bağlamını incele: Puantaj ana veri / IdariKadro | REVIEWED | Kök 09 (expected_rollover (ay dönüşümü) adayı) | kendiliğinden kapanır |
| `2026-12-22-001-adet-4` | Kaynak bağlamını incele: Puantaj ana veri / Mesai_Puantaj | REVIEWED | Kök 09 (expected_rollover (ay dönüşümü) adayı) | kendiliğinden kapanır |
| `2026-12-22-001-adet-5` | Kaynak bağlamını incele: Puantaj ana veri / IdariKadro sayfasının kopyası | REVIEWED | Kök 09 (expected_rollover (ay dönüşümü) adayı) | kendiliğinden kapanır |
| `2026-12-22-001-adet-6` | Kaynak bağlamını incele: Puantaj ana veri / IdariKadro sayfasının kopyası 1 | REVIEWED | Kök 09 (expected_rollover (ay dönüşümü) adayı) | kendiliğinden kapanır |
| `2026-12-22-001-adet-7` | Kaynak bağlamını incele: Puantaj ana veri / PUANTAJ | SKIPPED | Kök 09 (noise; gürültü filtresi) | arşiv |
| `2026-12-22-001-adet-8` | Kaynak bağlamını incele: WHOUSE_STOCKS / Depo Özet | SKIPPED | Kök 09 (report_screen_churn / noise) | arşiv |
| `2026-12-22-001-adet` | Kaynak bağlamını incele: Puantaj ana veri / Kolay_Mesai | OPEN | Kök 09 (expected_rollover (ay dönüşümü) adayı) | kendiliğinden kapanır |
| `2026-12-22-002-adet-2` | Kaynak bağlamını incele: PROCUREMENT_DATA / Data_Proc | SKIPPED | Kök 09 (noise) | arşiv |
| `2026-12-22-002-adet` | Kaynak bağlamını incele: KASA_LBY_SHAHAT / gunlukhareket | OPEN | Kök 09 (quality_drift) | karar kartı |
| `2026-12-22-003-adet-2` | Kaynak bağlamını incele: KASA_LBY_SHAHAT / ICMAL | SKIPPED | Kök 09 (report_screen_churn / noise) | arşiv |
| `2026-12-22-003-adet` | Sütun erişim sıklığı, güncellik ve kullanım ömrü analizi | BLOCKED | Kök 03 (güncellik: profil anlık görüntülerinden satır büyümesi; ayrıca erişim sıklığı ölçülmez) | kısmen karşılanır |
| `2026-12-22-004-adet` | Kaynak bağlamını incele: DB_INTERIMPAYMENTS / Carikontrolsekmesi | SKIPPED | Kök 09 (report_screen_churn / noise) | arşiv |
| `2026-12-22-006-adet` | Kaynak bağlamını incele: Shahat Kat Bazlı İlerleme / İlerleme Shahat | SKIPPED | Kök 09 (report_screen_churn / noise) | arşiv |
| `2026-12-22-01-review` | Kaynak bağlamını incele: PROCUREMENT_DATA / PROC_REPORT — sütun `(başlıksız)`: type_distribution_changed | OPEN | Kök 09 `report_screen_churn` + Kök 03 (rapor ekranı) | kendiliğinden kapanır |
| `2026-12-22-010-adet` | Kaynak bağlamını incele: Puantaj ana veri / İCMAL_songun | SKIPPED | Kök 09 (report_screen_churn / noise) | arşiv |
| `2026-12-22-011-adet` | Analiz edilmemiş büyük/gizli sekmeler için analiz kapsamı ve önceliklendirme | DONE | Kök 09 (analiz kapsamı kuyruğu; tekrarları bu karta bağlanır) + Kök 11 (şemalı öncelik) | kapandı |
| `2026-12-22-012-adet` | Kaynak bağlamını incele: Puantaj ana veri / İCMAL | OPEN | Kök 09 (schema_change adayı) | karar kartı |
| `2026-12-22-013-adet` | Kaynak bağlamını incele: PROCUREMENT_DATA / Hatalı Kasa Kodları | OPEN | Kök 09 (quality_drift) | karar kartı |
| `2026-12-22-014-adet-2` | Kaynak bağlamını incele: Puantaj ana veri / mailicerikleri1 | SKIPPED | Kök 09 (report_screen_churn / noise) | arşiv |
| `2026-12-22-014-adet-3` | Kaynak bağlamını incele: PROCUREMENT_DATA / PROC_REPORT | SKIPPED | Kök 09 (report_screen_churn / noise) | arşiv |
| `2026-12-22-014-adet` | Zaman serisi/puantaj matrislerinde süreklilik, boşluk ve yoğunluk analizi | DONE | Kök 04 (mesai boşluğu ailesi) | kapandı |
| `2026-12-22-018-adet` | Başlıksız ve düzensiz başlıklı tablolar: hata değil, rapor ekranı yorumu | SKIPPED | Kök 03 (sekme türü sınıflandırması) | yapısal çözüm |
| `2026-12-22-02-review` | Kaynak bağlamını incele: PROCUREMENT_DATA / PROC_REPORT — sütun `(başlıksız)`: type_distribution_changed | OPEN | Kök 09 `report_screen_churn` + Kök 03 (rapor ekranı) | kendiliğinden kapanır |
| `2026-12-22-029-adet` | Profil ile tablo içeriği uyumsuzluğu: veri tipi, şema ve anlamsal uyum | DONE | Kök 08 (anlamsal uyum hakem modeli) + Kök 09 | kapandı → genişletilir |
| `2026-12-22-03-review` | Kaynak bağlamını incele: PROCUREMENT_DATA / PROC_REPORT — sütun `(başlıksız)`: type_distribution_changed | OPEN | Kök 09 `report_screen_churn` + Kök 03 (rapor ekranı) | kendiliğinden kapanır |
| `2026-12-22-04-review` | Kaynak bağlamını incele: PROCUREMENT_DATA / PROC_REPORT — sütun `(başlıksız)`: type_distribution_changed | OPEN | Kök 09 `report_screen_churn` + Kök 03 (rapor ekranı) | kendiliğinden kapanır |
| `2026-12-22-05-review` | Kaynak bağlamını incele: PROCUREMENT_DATA / PROC_REPORT — sütun `(başlıksız)`: type_distribution_changed | OPEN | Kök 09 `report_screen_churn` + Kök 03 (rapor ekranı) | kendiliğinden kapanır |
| `2026-12-22-06-review` | Kaynak bağlamını incele: PROCUREMENT_DATA / PROC_REPORT — sütun `(başlıksız)`: type_distribution_changed | OPEN | Kök 09 `report_screen_churn` + Kök 03 (rapor ekranı) | kendiliğinden kapanır |
| `2026-12-22-07-review` | Kaynak bağlamını incele: PROCUREMENT_DATA / PROC_REPORT — sütun `(başlıksız)`: type_distribution_changed | OPEN | Kök 09 `report_screen_churn` + Kök 03 (rapor ekranı) | kendiliğinden kapanır |
| `2026-12-22-08-review` | Kaynak bağlamını incele: Puantaj ana veri / PUANTAJ — sütun `CLAİM / TAŞERON KESİNTİ`: column_added | OPEN | Kök 09 `schema_change` + Kök 04 (künye/maaş kontrolü sütunu) | karar kartı |
| `2026-12-22-09-review` | Kaynak bağlamını incele: Puantaj ana veri / PUANTAJ — sütun `HATA VERİ KONTROL`: column_added | OPEN | Kök 09 `schema_change` + Kök 04 (künye/maaş kontrolü sütunu) | karar kartı |
| `2026-12-22-10-review` | Kaynak bağlamını incele: Puantaj ana veri / Kolay_Puantaj — sütun `T.C.`: type_distribution_changed | OPEN | Kök 10 (`sensitive_column_seen` bilgi; paylaşım kararı yöneticide) + Kök 09 | bilgi |
| `2026-12-22-11-review` | Kaynak bağlamını incele: İCRA TOPLANTISI NOTLARI / 21.12.2026 — sütun `(başlıksız)`: column_added | OPEN | Kök 06 (toplantı sekmesi içerik olayı) + Kök 09 `content_tab_growth` | kendiliğinden kapanır |
| `2026-12-22-12-review` | Kaynak bağlamını incele: İCRA TOPLANTISI NOTLARI / 21.12.2026 — sütun `(başlıksız)`: column_added | OPEN | Kök 06 (toplantı sekmesi içerik olayı) + Kök 09 `content_tab_growth` | kendiliğinden kapanır |
| `2026-12-22-13-review` | Kaynak bağlamını incele: İCRA TOPLANTISI NOTLARI / 21.12.2026 — sütun `(başlıksız)`: column_added | OPEN | Kök 06 (toplantı sekmesi içerik olayı) + Kök 09 `content_tab_growth` | kendiliğinden kapanır |
| `2026-12-23-00-review` | GAS Analiz Kapsamı İçin Profil Uyumsuzluğu Temelli Önceliklendirme Modeli | OPEN | Kök 09 (gece içi tekrar → tek karar kartı) + Kök 11 (öncelik şema bağlantı yoğunluğuyla) | birleştirilecek |
| `2026-12-23-01-review` | Büyük Boyutlu Analiz Edilmemiş Sekmeler İçin GAS Kapsam Genişletme ve Tetikleyici Modeli | OPEN | Kök 09 (gece içi tekrar → tek karar kartı) + Kök 11 (öncelik şema bağlantı yoğunluğuyla) | birleştirilecek |
| `2026-12-23-02-review` | GAS Analiz Betikleri İçin Kapsam Dışı Büyük Sekme İstisna Yönetimi ve Tetikleyici Mekanizması | OPEN | Kök 09 (gece içi tekrar → tek karar kartı) + Kök 11 (öncelik şema bağlantı yoğunluğuyla) | birleştirilecek |
| `2026-12-23-03-review` | Profil-Sekme Uyumsuzluğu İçin Bağlamsal İyileştirme ve İşaretleme Modeli | OPEN | Kök 09 (gece içi tekrar → tek karar kartı) + Kök 11 (öncelik şema bağlantı yoğunluğuyla) | birleştirilecek |
| `2026-12-23-04-review` | GAS Analiz Kapsamı İçin Profil-Metrik Çapraz Doğrulama ve Tetikleme Modeli | OPEN | Kök 09 (gece içi tekrar → tek karar kartı) + Kök 11 (öncelik şema bağlantı yoğunluğuyla) | birleştirilecek |
| `2026-12-23-05-review` | Profil-Sekme Uyuşmazlığı İçin GAS Betik Atama ve Kapsam Optimizasyonu | OPEN | Kök 09 (gece içi tekrar → tek karar kartı) + Kök 11 (öncelik şema bağlantı yoğunluğuyla) | birleştirilecek |
| `2026-12-23-06-review` | Büyük Sekmeler İçin Yeni GAS Analiz Betiği Kapsam Entegrasyonu | OPEN | Kök 09 (gece içi tekrar → tek karar kartı) + Kök 11 (öncelik şema bağlantı yoğunluğuyla) | birleştirilecek |
| `agentic_plans/2026-12-03-i-sg-…` | İSG ve Kalite Düzeltici Faaliyet Takipçisi | Engelli | Kök 04 (`isg_overdue_actions`; kaynak DafnePanel "İSG NCR-CVHR Aksiyon Takip") + Kök 03 (erişim önerisi) | engel kalktı |

Bu dosya yalnızca kayıttır; kendiliğinden kod değişikliği, commit veya dağıtım yetkisi vermez.
