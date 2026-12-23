# AGENT.md — Nora (Dafne kurumsal ajanı) · kök rehber

> Son doğrulama: 2026-12-08 · Sınıf: L · Test durumu: `pytest tests` 440 geçti (2026-12-23); `npm test` (gas_project) 82 geçti (2026-12-23)
> Kök dizin adı `AGENT_workspace` (eski ad `kurumsal-ajan-mvp`; README'de hâlâ geçer, bkz. R15). GitHub: `yusufDafne/DafneAjanMVP`, dal `main`.

Bu dosya tüm repo için geçerlidir; alt dizinlerin `AGENT.md` dosyaları buna **ek**tir (yalnızca o dizinde çalışırken oku). Okuyucular: (1) bu repoya ilk kez gelen model, (2) operatör, (3) gelecekteki geliştirme oturumları. **Kod ve testler doğrudur**; belge çelişirse belgeyi düzelt ve günlüğe yaz. Doğrulanmayan bilgi `(doğrulanmadı)`, çıkarım `(varsayım)`, operatörden gelen `(operatör kararı, tarih)` etiketiyle yazılır.

## TL;DR

- **Nora**, Dafne Mühendislik'in firma ajanıdır; hedef: çok kapsamlı **raporlama, analiz ve bildirim**. Mimari bu yüzden yatay (yeni tablo/kaynak/birim) ve dikey (yeni araç/analiz/rapor/bildirim katmanı) genişlemeye göre okunmalıdır (bkz. "Genişletme rehberi").
- Parçalar: **FastAPI API + arayüz** (`uvicorn`, port 7000) · **ayrı worker süreci** (`python -m nora.worker`) · **Apps Script (GAS) Web App geçidi** (`gas_project/`) · **tek SQLite** (`workspace/nora.sqlite3`). Kurulum/çalıştırma ayrıntısı [README.md](README.md).
- Hangi süreç ne çalıştırır → "Mimari / Süreç modeli". Arka plan işleri kuyrukta (`work_items`) ve API'nin lifespan görevlerinde olmak üzere **iki yerde** koşar; birini değiştirirken diğerini unutma.
- **Yönetici** = kaynak IP `192.168.1.54` (`admin_access.ADMIN_IP`), sunucuda `transport peer` ile doğrulanır; `X-Forwarded-For` ve `localhost` kimlik değildir.
- **Veri erişimi**: sohbet yalnızca admin kayıt defterindeki (`spreadsheet_sources`) tam-ID kaynakları **okur**. Diğer Drive dosyalarında yalnızca ad araması. **GAS kullanıcı dosyalarına asla yazmaz**; yazma yalnızca Nora'nın kendi çıktı/yönetim/log dosyalarında.
- **AI yönlendirme**: sohbet/e-posta Claude+Gemini (panelden açılanlar); **arka plan işleri yalnızca Gemini** (Claude'a düşmez). Merkezi kayıt `agent_runs` + `ai_exchanges` + `api_response_logs`.
- Ajan kaynak kodu/komut/keyfi kod çalıştırmaz, commit/push/deploy yapmaz; plan ve öneriler uygulama izni değildir. Kendi yeteneği yalnızca admin onaylı SQLite playbook'larıdır.
- **Fikirlerin tek kayıt kaynağı** `workspace/agentic_reviews/*.md` (SQLite'ta değil). ⚠️ Şu an diskteki 20 dosyanın hiçbiri koddaki dosya adı desenine uymuyor → kod onları görmüyor (R2).
- Aşama durumu: 0–3 tamam (teşhis, merkezi kayıt, keşif oturumu, bilgi notları); sırada 4 (chat/mail'de `knowledge_notes` sorgusu), sonra 5 (MVP denemesi).
- `workspace/` yerel çalışma verisidir (85 MB SQLite dahil). DB, log, kimlik bilgisi, kullanıcı içeriği commit edilmez.

## Oturum başlangıç protokolü (her agentic oturumda)

1. Bu dosyanın **TL;DR → Görev tablosu → Riskli noktalar → Geliştirme notları** kısmını oku; çalışacağın dizinin alt `AGENT.md`'sini ekle. Başka belge okuma (README 41 KB, docs/ geçmiştir; yalnızca ilgili konuda aç).
2. Notlara körü körüne güvenme: dosya/fonksiyon adını kullanmadan önce `Grep` ile doğrula. Bu repoda belgelerin kodla ayrışma geçmişi var (bkz. günlük 2026-12-08).
3. Büyük dosyalar — tamamını açma, önce `Grep` ile imza çıkar, sonra aralık oku: `agent_engine.py` (4145 sat.), `scheduled_mail.py` (2776), `autonomous_discovery.py` (2599), `source_context_index.py` (2058), `web/static/app.js` (2675), `admin_registry.py` (1038), `admin.py` (928).
4. `workspace/nora.sqlite3`'e sorgu: yalnızca `SELECT ... LIMIT`; `ai_exchanges`, `inbound_mail`, `conversation_messages` içeriğini dökme (özel veri). Yazma gerekiyorsa önce yedek (scratchpad); çalışan servis varken yalnızca güvenli yazılar (hint/kayıt defteri).
5. Oturum sonunda "Kendini geliştirme protokolü"nü uygula (güncelle: günlük, riskler, notlar).

## Görev → önce bak

| İş | Önce bak | Kritik sınır |
|---|---|---|
| API, admin erişimi, sohbet uçları | `server/src/nora/api/` (`routes/`, `dependencies.py`, `services.py`) | IP denetimini ve kamu/admin yanıt farkını koru; yeni admin ucu `Depends(require_admin)` |
| Sohbet davranışı, araçlar, sistem promptu | `modules/conversations/agent_engine.py` (`load_system_instruction`, `chat`) | Araç bildirimi ve dağıtım `chat()` içinde satır içi (R4); kamu/admin ayrımı `public_user` |
| Puantaj/mesai sorusu | `conversations/puantaj_tools.py` + GAS `sheets/attendance_tools.js` | Model sayı hesaplamaz; yanıt şablonla yazılır. İsteğe bağlı `project` → proje puantaj kaynağı |
| Proje raporu, denetim, gece anomali bildirimi | `modules/reports/` (`project_sources`, `report_checks`, `report_tools`, `audit_session`) + GAS `sheets/table_query.js`; admin `/admin/report-checks`, `/admin/project-sources[/sync]` | Denetim kod değil veridir; model yalnızca kapalı taslak önerir. Bildirim yalnızca yeni/kötüleşen bulgu, sabah mesai saatinde; kişiye gönderim denetim başına admin bayrağıyla |
| Yeni tablo/sekme tanıtmak | `.claude/skills/ajan-gelistir/SKILL.md` | Kod değil **hafıza** işi (hint/kayıt defteri); yazma yok |
| Kullanıcıdan tablo bilgisi toplamak (karşılama + röportör) | `conversations/table_briefings.py` (store, araçlar, prompt, karşılama, dışa aktarma), `GET /api/v1/briefing/welcome`, admin `/admin/briefings[/export]` | Beyanlar **doğrulanmamıştır**; talimat/gerçek sayılmaz, sohbet cevaplarına girmez. Kayıt sırasında tablo içeriği okunmaz |
| Keşif, profil, bilgi notları | `modules/monitoring/`, `modules/planning/discovery_session.py`, `worker.py` | Ham hücre değeri saklanmaz/gönderilmez; günlük kotalar |
| Fikir üretimi, gece değerlendirmesi | `modules/planning/autonomous_jobs.py`, `development_backlog.py` | Rapor/plan uygulama yetkisi değildir; R2 |
| Gelen/giden e-posta | `modules/mail/`, `agent_engine.process_inbound_email` | Yalnızca doğrulanmış `@dafneconstruction.com`; gövde 90 gün |
| Hatırlatma, tablo satır uyarısı | `modules/work/`, GAS `scheduler/sheet_event_alerts.js` | Zamanlama Python'da; GAS yalnızca teslimat/trigger |
| Bakım modu | `administration/maintenance_mode.py` | Yönetim uçları admin-only; kamu durumu yalnızca mesaj+etkinlik |
| AI sağlayıcı/model yönlendirme | `adapters/provider_model_router.py`, `adapters/claude/`, `adapters/gemini/` | Arka plan Gemini-only (`platform/ai_preference.py`) |
| Kuyruk, worker, run kaydı | `platform/queue/`, `platform/ai_exchange_log.py`, `worker.py` | Yeni iş türü 3 yerde kayıtlıdır (bkz. Genişletme) |
| Şema/tablo | `platform/database/schema.py` **ve** ilgili store | Tablolar tek yerde değil (R5); sütun eklemek elle `ALTER` |
| Apps Script | `gas_project/AGENT.md` → `src/` | Yazma yolu açılmaz; `npm test`; deploy izni aşağıda |
| Arayüz | `web/static/` (+ kendi `AGENT.md`) | Güvenilmeyen metin `textContent`; admin bloğu sunucuda kaldırılır |
| Yönerge/politika (prompt) | `directives/AGENT.md` | CONSTITUTION/CAPABILITIES_GAS/ESCALATION **canlı prompt'a girer** (R11) |
| Test | `tests/AGENT.md`, `gas_project/tests/AGENT.md` | Canlı sunucu/gerçek DB yok; geçici DB |
| Plan/fikir dosyaları | `workspace/agentic_reviews/`, `workspace/agentic_plans/`, `AgentPlans/` | Hiçbir plan uygulama izni değildir |

## Çalışma kuralları ve kullanıcı kararları

**Veri ve yetki**
- Kullanıcı dosyalarına yazma yok (GAS yalnızca okur); dağıtım izni bu kuralı gevşetmez; yazma yolu açan veya kullanıcı dosyası ID'si alan araç eklenmez (operatör, 2026-12-04).
- Nora yalnızca **açık kullanıcı talebiyle** yeni analiz Sheet/Docs dosyasını sabit çıktı klasöründe (`Nora - Kullanıcı Çıktıları`) oluşturabilir; paylaşım varsayılan kapalı, yalnızca doğrulanmış kurum içi kişiye ve açık istekle (Sheet düzenleyici, Docs görüntüleyici). Mevcut Drive dosyaları değiştirilemez.
- Admin Sheet kaydı: tam Spreadsheet ID + açıklama (+ isteğe bağlı iş birimi/dosya sahibi). GAS yalnızca o ID'yi açıp ad ve sekme metadata'sını doğrular, içerik okunmaz. Kayıt kalkınca erişim geçmişi `revoked`; kaynağa istek gitmez. Tüm Drive keşfi kapalı.
- Kaynak birimi/kişi defteri unvanı dosya sahibinden bağımsızdır; bildirim yönlendirmesi iş birimi + doğrulanmış temas kaydına dayanır. Geçici kişiler `isTemporary` ile işaretlenir.
- E-posta: kullanıcının açıkça istediği e-posta yalnızca kişi defterinde doğrulanmış `@dafneconstruction.com` alıcısına doğrudan gider (token/ikinci onay yok; CC/BCC/ek yok). Kurum dışına otomatik gönderim yok; belirsiz thread incelemede kalır. Gelen kurum içi e-posta: yalnızca 08:30–19:00 yerel, bakım kapalıyken; gövde ≤6.000 karakter, 90 gün sonra silinir.
- Geçici API anahtarı, kaynak kodu üçüncü taraf AI'ya göndermek veya otonom kod çalıştırmak için izin sayılmaz. Yeni kişisel bilgi, e-posta gövdesi, sır veya ham hata ayrıntısını rapor/telemetriye ekleme.
- Tam AI içerik kaydı (`ai_exchanges`, `api_response_logs`) **geçici operatör kararıdır** (2026-12-04); redaksiyon/retention yok. Veritabanını paylaşmadan veya admin erişimini genişletmeden önce geri getir (R6).

**Yetki politikası (tek kaynak: `server/src/nora/platform/policy.py`, 2026-12-23)**

| Kim | Ne | İstisna (pilot) | Tarih |
|---|---|---|---|
| Herkes | Kayıtlı kaynakları okur; kaynak kimliklerini yalnızca admin görür | — | 2026-12-04 |
| Admin | `source_access_status live=true` ile anlık GAS erişim kontrolü | `unregistered_access_check`: kayıtlı olmayan kimlik ad + durum düzeyinde | 2026-12-23 |
| Gelen posta | Dış e-posta iç kişiye yönlendirilir | `external_body_for_routing`: dış gövde yalnızca karar için okunur | 2026-12-23 |
| Sohbet | Tur sinyalleri gece döngüsüne girer | `chat_need_labels`: maskeli 80 karakter etiket, 30 gün | 2026-12-23 |
| GAS | Kullanıcı dosyasına yazmaz; yazma aksiyonları `APPROVED_GAS_WRITE_ACTIONS` ile sınırlı | yok | 2026-12-04 |

`NORA_PILOT_MODE=0` üç istisnayı birlikte kapatır: erişim kontrolü yalnızca kayıtlı kimlikle, dış e-posta özetsiz incelemeye, tur etiketi tutulmaz. Tablodaki istisna kimlikleri `PILOT_RELAXATIONS` ile test edilerek eşleşir (`tests/integrations/test_policy.py`). Sohbet araç sunumundaki `public_user`/`admin_user` dalları henüz `agent_engine.py`'de; politika modülüne taşınmaları sonraki adım (davranış değişmez).

**Tablo gerçeği (operatör kararı, 2026-12-08)**
- Tablolar çoğunlukla son kullanıcıya göre tasarlandı: başlıksız sayfalar, geçici/raporlama sayfaları, C3 gibi bir hücreden başlayan tablolar olağandır. `headerCompleteness`/`incompleteHeaderTabs` hata veya kalite sinyali **değildir**; keşif, profil ve fikir üretimi bu yapıya dirençli olmalı, başlık eksikliğini düzeltilecek sorun olarak üretmemelidir. Kod tarafı uygulaması **bir sonraki ajan geliştirme seansındadır** (yapılmadı; bkz. Geliştirme notları).

**İçe aktarılan sekmeler (operatör kararı, 2026-12-22)**
- Bazı tablolar başka tablolardan sayfaları IMPORTRANGE ile (bazen filtreli) çekip işler; örn. DB_INTERIMPAYMENTS `financedata`. Sistem bunu okurken ve kendini geliştirirken bilmeli: kopya sekme orijinalin alt kümesi olabilir, "kayıt yok" kesin değildir, orijinal kayıtlıysa orijinal sorgulanır, kopya+orijinal birlikte toplanmaz. GAS `sheets.metadata` ve `sheets.table.describe` sekmenin ilk 10×26 hücresindeki ilk IMPORTRANGE formülünden `importedFrom` {cell, sourceId, range, filtered, wrappers, scope: whole_tab|partial|unknown} döndürür (formül metni dönmez; `partial` = yalnızca bazı sütunlar, ör. IdariKadro kişi listesi); `admin_registry._clean_imported_from` önbelleğe alır, `find_registered_sources` kayıtlı orijinali `sourceRegisteredAs` ile adlandırır. Dolaylı içe aktarma (başka sekme üzerinden, `{A;B}`) görünmez: hint + `CAPABILITIES_GAS.md` + `ajan-gelistir` hâlâ gerekli. Önbellek metadata yenilenene kadar alanı taşımaz.

**Kurum dışı e-posta (operatör kararı, 2026-12-23)**: Nora yalnızca kurum içi e-postalara cevap verir. Dış e-posta `route_external_email` ile yorumlanır (gövde GAS `includeExternalBody` ile yalnızca karar için gelir, saklanmaz), `MorningMailWorker._route_external_message` kişi defterindeki iç kişiye GAS `gmail.messages.forward` ile iletir (güven ≥0,7, şüpheli değil); aksi Yusuf'a. Dış göndericiye taslak oluşmaz. Not: bu değişiklikten önce GAS dış gövdeyi hiç döndürmediği için dış akış `missing_message_body` ile hep NEEDS_REVIEW'a düşüyordu.

**Süreç ve git**
- Port 7000'deki yerel örneği kullanıcı istemeden başlatma/durdurma/yeniden başlatma. Test ayrı süreç ve geçici kaynakla. İstisna (operatör, 2026-12-04): canlı test için `server/start_agent.ps1`/`stop_agent.ps1`; bakım/keşif modunu test sonunda eski haline getir (operatör uzun oturum için açık bıraktıysa kapatma).
- Commit/push yalnızca kullanıcı isterse. İstenirse mesajı **Türkçe**, kısa, oturumu özetleyen yaz (aşama 0–3 commit'i `e82165b` İngilizce yazıldı; kural Türkçe). `.githooks/post-commit` upstream varsa **otomatik push** eder (uzak: GitHub `origin`). `.env.example` değişiklikleri commit edilmez (R1). GAS dağıtımı bu kuralın istisnasıdır.
- Bakım kalıcı manuel kip veya zaman aralığı olabilir; normal kullanıcı `503` + bakım mesajı alır, admin sohbeti açık kalır. Bakım Python sürecini kapatmak değildir.
- Dil: kod adları ve yorumlar Türkçe; tanımlayıcılar olduğu gibi kalır.
- **Önce ölç, sonra değiştir (2026-12-23):** prompt, model/yönlendirme, sohbet aracı veya GAS davranışı değişikliğinden önce `scripts/replay_chat_regressions.py` bir koşu alır (koşu kimliği `regression_runs`'a yazılır); değişiklik canlıya alınınca `--baseline <id>` ile karşılaştırılır. Yeni kırılma varsa değişiklik geri alınır ya da gerekçesi değişiklik günlüğüne yazılır. Set admin panelindeki "Gerileme seti" kartından gece adaylarıyla büyür (`workspace/eval/`, commit edilmez).

**GAS geliştirme ve dağıtım (operatör, 2026-12-04)**
- `gas_project/` ajanın kendi optimizasyon alanıdır. Agentic oturumlarda GAS kodunu geliştirebilir, `npm test` çalıştırabilir ve `deploy.ps1` ile **mevcut** deployment'ı ayrıca onay istemeden güncelleyebilirsin. Dışında: yeni deployment, script/deployment ID değişikliği, script property ayarı. clasp oturumu ve hesap kullanımı: `gas_project/AGENT.md`.
- Hedef yön: ham veri çekmek yerine GAS içinde analiz betiği çalıştırıp küçük, ham hücre içermeyen sonuç almak; sonuçlar `knowledge_notes`'a ölçülmüş gerçek olarak yazılır. Yeni betik kalıcı modüldür (`gas_project/src/modules/`, test + dağıtım); `dynamic/` klasörü yoktur. İleride ajanın kendisi betik yazıp dağıtacak (daha güçlü model — Claude Sonnet/Opus — planlı); **bugünkü arka plan modeli (Gemini) bunu yapmaz**, yetki o entegrasyonla ve operatör kararıyla ayrıca açılır.

**Plan dosyaları**
- `AgentPlans/` Sheet keşfinin görünür çıktısıdır; bekleyen planları commit etme. Bir plan (keşif veya yönetici talebi) uygulanıp doğrulanınca, hatırlatma beklemeden içeriğini `AgentPlans/UygulananPlanlar.md`'ye taşı ve bağımsız dosyayı sil; kısmen uygulanan/yönetici adımı bekleyen planı silme. `UygulananPlanlar.md` normal commit edilebilir.
- `workspace/escalations/` GAS köprüsünün ticket kuyruğu, admin API okur; boş görünse de silme. `workspace/agentic_plans/` insan incelemesi bekleyen plan önerileri.

## Mimari

### Süreç modeli

| Süreç | Başlatma | Ne çalıştırır |
|---|---|---|
| **API** | `uvicorn nora.api.app:app --app-dir server/src` (Görev Zamanlayıcı `KurumsalAjanFastAPI`) | HTTP rotaları + arayüz + **lifespan görevleri**: `NightlyImprovementWorker` (19:00 gece değerlendirmesi), `ProactiveDataQualityMonitor`, `AutonomousSheetDiscoveryWorker`, `MorningMailWorker` (gelen posta), `DiscoverySessionScheduler` (kuyruğa iş atar) |
| **Worker** | `python -m nora.worker` (`KurumsalAjanWorker`) | `WorkWorker` kuyruk işleri (`development_review`, `idea_generation`, `sheet_template_index`, `knowledge_deepen`, `knowledge_quality`, `knowledge_analysis`) + `LocalReminderScheduler` + heartbeat (`operation_events`) |
| **GAS** | Web App `/exec` (tek deployment) | `doPost` → tek geçit, `{version, action, requestId, params, secret}`; yanıt `{version, requestId, status, body, error}` |

`server/start_agent.ps1 [all|api|worker]` görevleri yönetir. İki süreç aynı SQLite dosyasını paylaşır (WAL).

### Katmanlar (`server/src/nora/`)

`api/` (HTTP, şema, bağımlılık) → `modules/<alan>/` (iş kuralları + store'lar) → `adapters/` (GAS, Claude, Gemini) ve `platform/` (config, DB, kuyruk, operasyon/AI kaydı). `bootstrap.py` uygulamayı kurar, `api/services.py` bağımlılıkları bağlar (`build_services`). Modüller: `administration`, `contacts`, `conversations`, `mail`, `monitoring`, `planning`, `work`. **Eski planlardaki `modules/sources`, `modules/reports`, `adapters/windows`, `platform/observability` fiilen yoktur** (boş/çok küçük; bkz. `docs/architecture-plan.md` "Gerçekleşen durum").

### Akışlar (özet)

- **Sohbet:** `POST /api/v1/chat` → `AgentEngine.chat` → sistem promptu (`load_system_instruction`: tarih, kimlik, directives 3 dosya, `MEMORY_LOG.md`, playbook'lar, kayıt defteri) → `AIModelRouter.generate_content` → araç döngüsü (GAS çağrıları `mcp_bridge.gas`) → yanıt. Normal kullanıcı `public_user`: araç seti ve kaynak erişimi kısıtlı.
- **Keşif/hafıza:** admin kayıt defteri → `sheet_template_index` işi (GAS `sheets.profile_batch`) → profil/sütun tabloları → `knowledge_deepen` (AI bağlam/ilişki notları) → `knowledge_quality` (metadata kontrolü, AI yok) → `knowledge_analysis` (GAS analiz betiği → `analysis:*` notu) → sohbette `hint` + `measuredFacts` (`agent_engine._bounded_sheet_agent_context`).
- **Gece/fikir:** keşif bağlamı → `idea_generation` (Gemini) → `agentic_reviews/*.md`; 19:00 `NightlyImprovementWorker` açık fikirleri değerlendirir, plan üretir, Yusuf'a bildirir.
- **Posta:** `MorningMailWorker` 24/7 rastgele 0–23 dk aralıkla başlık tarar (`gmail.inbox.search`); işleme yalnızca mesai+bakım kapalı; kurum içi → otomatik yanıt, dış → admin incelemesi.

Tablo/limit/sabit ayrıntısı → `server/AGENT.md`; GAS action haritası → `gas_project/AGENT.md`.

## Genişletme rehberi (yatay ve dikey)

Aşağıdaki "reçeteler" gerçek kodu izler. Her satırdaki **hepsi** birlikte değişmezse sessizce bozulur.

**Yatay (daha çok veri/birim/kullanıcı)**

| Eklemek istediğin | Dokun | Dikkat |
|---|---|---|
| Yeni tablo/Sheet/sekme | Kod **değil**: admin kayıt defteri (`/admin/sheets`) + hint (`/admin/hints`) + `ajan-gelistir` skill | Profil sekme adına bakmaz; ama **ada bağlı** yerler: GAS `ATTENDANCE_MEASURES` (`Mesai_Puantaj`/`IdariKadro`), `matrixLayout` (aynı iki ad), `_puantaj_source_id` (tekil kaynak seçer), `procurement` (`Data_Proc`). Aynı sekme adı ikinci kaynakta çıkarsa bunlar bozulur |
| Yeni birim/alıcı/kişi | `modules/contacts/contact_store.py` (admin `/admin/contacts`) | Bildirim yönlendirmesi doğrulanmış birim/unvan alanından; alıcı tahmin edilmez |
| Büyüyen tablo (satır/sütun) | Profil planı `_profile_plan` (hücre bütçesi 250.000); GAS `PROFILE_BATCH_MAX_CELLS` | İki sabit eşleşmeli; önce GAS, sonra Python deploy et |
| Daha fazla eşzamanlı iş | Kuyruk worker'ı tek; kapasite sınıfları yok | Önce DB boyutu/yazma kilidini ölç (R6) |

**Dikey (yeni yetenek katmanı)**

| Eklemek istediğin | Dokun (sırayla) |
|---|---|
| **Deterministik sorgu aracı** (puantaj kalıbı; rapor/analiz için tercih edilen yol) | 1) GAS `modules/sheets/<x>_tools.js` (salt okuma, sınırlı çıktı) 2) `web_app.js` handler tablosu 3) `mcp_bridge.GAS_ACTION_NAMES` (+ uzun sürerse `GAS_LONG_ACTIONS`) 4) Python `modules/conversations/<x>_tools.py` (declarations + prompt + şablon) 5) `agent_engine.chat` içinde `function_declarations` + `elif name == ...` dağıtımı (R4) 6) GAS testi `gas_project/tests/` + `tests/api/` 7) `npm test` + `deploy.ps1` |
| **Proje denetimi** (MailServisi tarzı rapor/anomali) | Kod değil: `report_checks` satırı (`POST /admin/report-checks`; şablonda `{role:<rol>}`, `{project}`, `{cursor}`). Yeni GAS primitifi gerekiyorsa `sheets/table_query.js` + `report_checks.ALLOWED_ACTIONS` + test |
| **Analiz betiği** (hafızaya ölçülmüş gerçek) | `gas_project/src/modules/sheets/analysis_scripts.js` + `monitoring/analysis_scripts.py` (`SCRIPT_CATALOG`, `SCRIPT_VERSION` ↑) + test; fikir bağlamı `capability_coverage` kataloğu otomatik görür |
| **Arka plan iş türü** (ör. `report_audit`) | `worker.py` işleyici sözlüğü + `discovery_session.py` (gün sınırı/aralık) + `api/routes/admin.py` iş türü listeleri (`/admin/runs` filtreleri, ~satır 208) + `tests/planning/` |
| **Rapor çıktısı** (Sheet/Doc) | GAS `drive/outputs.js` (`create_analysis_*`: ≤5 sekme, 1000 sat./50 sütun, 50.000 hücre; belge ≤50.000 karakter); Python tarafı `send_internal_email`/araç; paylaşım kuralı Anayasa'da |
| **Zamanlanmış rapor / bildirim** | Zamanlayıcı Python'da (`modules/work/reminder_scheduler.py` kalıbı; GAS trigger/polling yok); alıcı kişi defterinden; kritik uyarı `ESCALATION_PROTOCOL` + `notify_*` (`agent_engine`); `modules/reports` henüz yok — açılacaksa burada |
| **Yeni playbook/yetenek** | `AgentCapabilityStore` + `record_agent_capability`; admin etkinleştirir; kod gerekmez |
| **Yeni AI sağlayıcı/model** | `adapters/<sağlayıcı>/` + `provider_model_router.py` + `ai_provider_settings` + `.env` allowlist |
| **Yeni HTTP ucu** | `api/routes/<x>.py` + `api/routes/__init__.py` kaydı + `schemas/` + admin ise `require_admin` + `tests/api/` |
| **Yeni tablo (DB)** | Store içinde veya `schema.py`'de `CREATE TABLE IF NOT EXISTS`; mevcut tabloya sütun = elle `ALTER` (R5) |

**Genişlemeyi zorlaştıran yerler** (düzeltme önerileri Geliştirme notlarında): `agent_engine.chat()` tek metot içinde araç bildirimi+dağıtım (R4); şema dağınıklığı (R5); aynı özelliğin API lifespan'ı ve worker'da iki kopya kurulması (`NightlyImprovementWorker` iki yerde oluşturulur: `api/services.py` ve `worker.py`, parametreleri farklı).

## Tablo şekilleri: puantaj ve mesai matrisi (özet)

- `Mesai_Puantaj` (mesai saati) ve `IdariKadro` (gün puantajı) matristir: başlık satırı 1, A–L statik, **M'den itibaren tarih sütunları** (~500, ~1.000'e büyüyecek; ~350 personel); `PUANTAJ` uzun tablosu ayrı rapordur (~35 bin satır). Düzen koda gömülmez, başlık desenine göre her keşifte bulunur; `matrixLayout` ada bağlıdır ve **sohbet ajanı kullandığı için silinmez**.
- Puantaj/mesai sorusu: model hesaplamaz; `puantaj_aggregate|person|describe` (GAS `sheets.attendance.*`) hesaplar, **yanıt metnini Python şablonu yazar**; yalnızca ad-soyad ve DFN dönebilir. Tam metin (okuma bütçesi, artımlı okuma, ölçümler): [server/AGENT.md](server/AGENT.md) "Tablo şekilleri".

## Riskli noktalar (doğrulandı 2026-12-08)

| # | Risk | Kanıt | Durum / öneri |
|---|---|---|---|
| R1 | **Sır sızıntısı**: `.env.example` içinde gerçek görünümlü `GAS_LOG_SECRET_KEY` değeri commit `e82165b`'de repoda ve `origin` GitHub'a push edilmiş olabilir; çalışma kopyasında ayrıca `GAS_SECRET_KEY` doldurulmuş (commit edilmedi) | `git log -S`, `git diff .env.example` | **Operatör**: anahtarları döndür (GAS script property + `.env`), `.env.example`'ı boş şablona çevir, geçmiş temizliğini sen karar ver. Değerleri belgeye yazma |
| R2 | **Fikir dosyaları kod tarafından görülmüyor**: `IDEA_FILE_PATTERN` yalnızca `…-NN-review.md` kabul eder; `fikir-tekillestir` skill'i birleşenleri `…-NNN-adet[-N].md` adlandırıyor; diskte 20 dosya var, 20'si `-adet`, eşleşen 0 | `development_backlog.py:14`, store `open_count()==0` | Açık. Gece değerlendirmesi, `/development-ideas`, `/review-plan-feed` ve fikir sıra numarası bu dosyaları yok sayar; ya desen `-adet`'i kabul etmeli ya skill adlandırmayı değiştirmeli (karar operatörün) |
| R3 | **GAS_Log'a yetkisiz yazma**: `doPost` `finally`'de yetkiden bağımsız log satırı yazar; 5000 satırda en eski 1000 silinir; `action`/`requestId` uzunluğu sınırsız | `web_app.js` (`writeGasLog_`), ponytail #1 | Açık. Düzeltme: yetki geçince yaz, 80 karakter sınır (`docs/ponytail_review_2026-12-04.md`) |
| R4 | **`AgentEngine` tanrı nesnesi**: 4145 satır; `chat()` ≈ 1650 satır, araç bildirimleri (~2668–3231) ve `elif` dağıtımı (~3321–4000) satır içi; sohbet+e-posta+keşif incelemesi+fikir üretimi aynı sınıfta | `agent_engine.py` | Genişlemenin ana darboğazı; "araç kayıt defteri" önerisi aşağıda |
| R5 | **Şema tek yerde değil**: `schema.py` 14 tablo kurar; ~28 tablo store'ların kendi `CREATE TABLE IF NOT EXISTS`'ında (`admin_registry`, `scheduled_mail`, `sheet_discovery`, `system_monitor`, `reminder_scheduler`, `ai_exchange_log` …). Eski belgeler "tek şema" diyordu | `grep CREATE TABLE` | Belgeler düzeltildi; sütun ekleme elle `ALTER`, bütün tablo envanteri `server/AGENT.md` |
| R6 | **Retention yok**: `ai_exchanges` (mail başına ~1 MB; araç döngüsü konuşmayı yeniden gönderir) ve `api_response_logs` sınırsız büyür; DB şu an 85 MB; admin `/admin/runs/{id}/exchanges` limitsiz döner | `ai_exchange_log.py`, ponytail #4 | Açık (operatörün geçici kararı). Zamanlamayı genişletmeden önce tablo boyutlarını ölç |
| R7 | **Gece otomatik keşif/fikir bakım olmadan başlar**: `off_hours` tek başına `ideaEnabled/discoveryEnabled`'i true yapar; README bunu bilinçli davranış diye anlatıyor, ponytail #6 istenmeyen sayıyor | `maintenance_mode.py` (`off_hours`), `discovery_session.py` | **Operatör niyeti belirsiz** (README ↔ ponytail çelişiyor); karar al, sonra tek tarafı düzelt |
| R8 | **Run kaydı ve posta sayacı**: yeniden denenen iş `INSERT OR REPLACE` ile ilk hata kaydını ezer (`run_id=item.id`); posta yanıt üretimi 2 hatada kalıcı `NEEDS_REVIEW` (zaman penceresi yok) | `worker.py:75`, `ai_exchange_log.py:182`, `scheduled_mail.py:1199`, ponytail #2,#5 | Açık. Ponytail #3, #7, #8 bu oturumda **doğrulanmadı** |
| R9 | **GAS testi kırıktı**: `registered_sheets.test.js` "date-header summary…" sabit "gelecek" tarihi 2026-12-05 geçince kırıldı (kod doğruydu). `deploy.ps1` testi çalıştırmaz; kural "dağıtmadan önce `npm test`" elle uygulanır | `npm test` 2026-12-22 | Kapandı 2026-12-22: tarih 2099'a çekildi. Testte bugüne göre "gelecek" tarih sabit yazma |
| R10 | **clasp oturumu ~24 saatte düşer**; kalıcı çözüm yok | `gas_project/AGENT.md` | Operatör `clasp login`; hesap haritası `~/.clasp-accounts` |
| R11 | **Canlı prompt'a giren yönergeler koddan kayabilir** (`CONSTITUTION`, `CAPABILITIES_GAS`, `ESCALATION_PROTOCOL`, `MEMORY_LOG.md`). 2026-12-08'de düzeltildi: gece incelemesi 19:00/Gemini, CSV+pandas satırı, `core_*.js` atfı. Bilerek kalan: "GAS kod değiştirme etkin değil" bölümü (sohbet ajanı için doğru). README'deki "09:00–18:00" hâlâ eski (kod 08–18, öğle arası hariç) | `directives/`, `agent_engine.py:432` | Bu dosyalardaki her düzenleme çalışan ajanı anında etkiler; kodla çelişen satırı koda göre düzelt ve `directives/AGENT.md` listesini güncelle |
| R12 | **Admin kimliği tek sabit IP** (`ADMIN_IP`): cihazın IP'si değişirse (DHCP) panel kilitlenir; paylaşılan IP'de herkes admin olur | `admin_access.py` | Kabul edilmiş tasarım; kullanıcı hesapları Roadmap Faz 5 |
| R13 | **GAS geniş yetki**: anonim Web App + `drive`, `mail.google.com`, `documents`, `spreadsheets`, `script.scriptapp` kapsamları; tek paylaşılan secret ile korunur | `appsscript.json` | Kabul edilmiş; kapsamı genişletme, yazma kodunu yalnızca `drive/outputs.js`, `scheduler/`, `system/gas_log.js`'te tut |
| R14 | **Eşleşen sabitler iki dilde**: GAS `PROFILE_BATCH_MAX_CELLS` ↔ Python `PROFILE_BATCH_MAX_CELLS`; `SCRIPT_VERSION` ↔ `analysis_scripts.js`; `GAS_ACTION_NAMES` ↔ `web_app.js` işleyici tablosu; `tests/integrations/test_gas_contract.py` bunları kısmen korur | kod | Değişirken ikisini birlikte güncelle; önce GAS deploy |
| R16 | **Sohbet modeli veri uydurabiliyor** (gemini-3.1-flash-lite): 2026-12-22'de araç çağırmadan "data_interim'i inceledim" deyip tarih/firma/tutar uydurdu; geçmiş cevaplar (araç sonucu olmadan) bağlama girdiği için örnek alınıyor. Ayrıca GAS `sheets.table.query` tarih sütununda `min/max` toplamını `null` döndürüyor (sıralama çalışıyor) | `ai_exchanges` 877, 882; GAS canlı sorgu | Kısmen: `ungrounded_values` dürtme + uyarı (bkz. günlük). Açık: güçlü sohbet modeli seçimi (operatör), GAS tarih `min/max` düzeltmesi (R9 kırmızıyken deploy yok) |
| R15 | **Belge borcu**: README `cd .\kurumsal-ajan-mvp` yolları ve eski anlatım (`kurumsal-ajan-mvp/.env.example`); `roadmap_phases.md` "SQLite geliştirme kuyruğu" ifadesi | belge | README gövdesi bu oturumda yeniden yazılmadı; yalnızca roadmap ve mimari plan senkronlandı |

## Geliştirme notları ve fikirleri (yapılmadı)

Öncelik sırası önerisi: **R1 → R2 → R3 → R4 → başlık-direnci → aşama 4**.

- [ ] **R1 sır döndürme** — yalnızca operatör yapabilir (script property). Ardından `.env.example` temizliği.
- [ ] **R2 fikir dosyası adı uyumu** — seçenek A: `IDEA_FILE_PATTERN`'a `-adet(-N)?` ekle (store `add_idea` sıra hesabı ve `ID` biçimi buna göre test edilmeli); seçenek B: skill'i `-review` adına döndür. Uygulamadan önce `tests/planning/test_development_backlog.py` desenleri incelenmeli.
- [ ] **Başlık-direnci** (operatör kararı 2026-12-08): `headerCompleteness`/`incompleteHeaderTabs` fikir üretimi bağlamından ve `quality_finding`/değerlendirme sinyallerinden çıkarılmalı; fikir promptlarına "başlık eksikliği hata değildir" kuralı eklenmeli; `merge_clusters.py` zaten bu ilkeyi küme açıklamasına yazıyor. Uygulama bir sonraki ajan geliştirme seansında.
- [ ] **Araç kayıt defteri (R4)** — `puantaj_tools.py` şablonunu genelle: her araç (bildirim + işleyici + `public_user` kuralı + prompt) tek modülde, `chat()` yalnızca kayıt defterini dolaşsın. Davranış değişmeden, araç araç taşı; her adımda `tests/conversations` + `tests/api/test_puantaj_tools.py`.
- [ ] **Aşama 4**: chat/mail'de `knowledge_notes` sorgusu. Not: `hint` ve `analysis:*` zaten kaynak aramasında geliyor (`_bounded_sheet_agent_context`); eksik olan serbest sorgu/derinlik katmanı (`relationships`, `quality_finding`) kullanımı. Aşama 5: MVP denemesi (migration temizliği tamam).
- [x] **Proje denetimi + gece anomali bildirimi** (2026-12-21): `modules/reports/`, GAS `sheets.table.*`, `report_audit` işi, denetim kataloğu (veri). Açık: kişi kapsamı şimdilik kişi defterinden tahmin (operatör ayrıntıyı verecek); `izinSSID` kaynakları ve Projects kayıt defteri erişimi `AgentPlans/ErisimBekleyenSSID.md`'de bekleyebilir; admin paneline denetim kartı (UI) yok, uçlar var.
- [ ] **Rapor ve bildirim katmanı** (nihai hedef): zamanlanmış rapor talebi (roadmap örnek talebi: pazartesi 08:30 geciken işler özeti), rapor şablonları, birim bazlı alıcı yönlendirme. Önce deterministik araç + `create_analysis_*` çıktısı, sonra zamanlayıcı; `modules/reports/` bu iş için açılabilir.
- [ ] **Retention/redaksiyon** (R6): `ai_exchanges` yalnızca yeni mesajları sakla veya 30 gün sil; `exchanges` ucuna `limit`.
- [ ] **Ponytail #1, #2, #5, #6** (R3, R8, R7) — `docs/ponytail_review_2026-12-04.md`; #3, #7, #8 önce doğrula.
- [ ] **Şema birleştirme** (R5): store'ların `CREATE TABLE`'larını `schema.py`'ye toplamak veya (daha ucuz) tablo envanterini `server/AGENT.md`'de güncel tutmak.
- [ ] **Çift kurulum** (`NightlyImprovementWorker` API'de ve worker'da): hangisinin gerçekten çalıştığını/ikisinin gerekliliğini doğrula (doğrulanmadı).
- [ ] **Kullanıcı hesapları/RBAC** (roadmap Faz 5), **kalıcı clasp kimlik doğrulaması** (R10), **Claude ile ajan-yazımı GAS betikleri** (Faz 4; yetki ayrıca açılır).
- [x] `.claude/` (skill'ler) commit edildi (2026-12-21, `edff4e5`).
- [ ] **Tanıtım toplanana kadar ayrıntılı keşfi bekletme**: yeni kaydedilen kaynak, gece penceresinde (19:00–07:00 veya keşif/fikir modu) otomatik `sheet_template_index`/`knowledge_*` ile profillenir; "kullanıcı tanıtımı önce" için kaynak başına bir bekletme bayrağı yok. Gerekirse `claim_next_source` (`sheet_discovery.py`), `AutonomousSheetDiscoveryWorker` tarama listesi ve `worker.py` kaynak listeleri tek yardımcıdan süzülmeli.
- [x] **IMPORTRANGE tespiti** (operatör, 2026-12-22; 2026-12-22 yapıldı, kopya sekmede "eksik satır" bulgusunu bastırma henüz yok): `sheets.profile_batch`/`table.describe` her sekmenin ilk veri hücresinin formülünü (`getFormula`) okuyup `importedFrom` (IMPORTRANGE/QUERY/FILTER + kaynak kimliği, `source(s)` sekmesiyle eşleştirilerek) döndürsün; profil ve `find_registered_sources` bunu sekme bilgisine eklesin, keşif/fikir üretimi kopya sekmede "eksik satır" bulgusu üretmesin. GAS değişikliği + deploy gerekir (R9 kırmızı).
- [ ] **Kullanıcı tanıtımlarını işleme**: `table_briefings` içeriği şu an yalnızca saklanır/dışa aktarılır; güçlü modelle işlendikten sonra doğrulanmış kısımlar `hint`'e (`ajan-gelistir`) taşınır. Otomatik `knowledge_deepen` girdisi yapılmadı (beyan güvenilmez ipucu olduğu için).

## Karar kayıtları

- **Tek SQLite** (2026-11-30): modül başına ayrı DB yok; eski DB'ler uzlaştırılıp silindi. Veri taşıma = açık migration + doğrulama.
- **Migration dizini kaldırıldı** (2026-12-04): şema `CREATE TABLE IF NOT EXISTS`; üretim öncesi sıfırdan kurulum varsayımı (`docs/architecture-plan.md`).
- **Modüler monolit** (mimari plan): mikroservis ve boş adapter yok; kuyruk/DB gerekirse PostgreSQL + harici kuyruğa taşınır (açık genişleme noktası: `platform/queue`).
- **Arka plan = Gemini-only** (2026-12-04): ücretli sağlayıcıda token yakmamak için sessiz Claude düşüşü yok; arka plan giriş noktaları `ensure_ai_available()` çağırır, `ensure_claude_available()` yalnızca posta taslağında.
- **GAS tek proje, `dynamic/` yok** (2026-12-04): kalıcı modüller; yeni yetenek = kod + test + deploy.
- **Puantaj deterministik** (2026-12-08): model veriyi okuyup yorumlamaz; araç hesaplar, Python şablonu yazar.
- **Fikir kayıtları Markdown** (operatör): SQLite'a yazılmaz; dosya durum+değerlendirme için tek kaynak.
- **Tablo başlıkları kalite sinyali değil** (operatör, 2026-12-08): bkz. "Tablo gerçeği".
- **Proje kaynakları ve gece denetimi** (operatör, 2026-12-21): SistemDafne'den edinilen SSID'ler GAS doğrulamasıyla doğrudan kayıt defterine işlenir (birim `Proje/<rol>`), açılamayanlar operatöre not edilir. Kapsam şimdilik Nora kişi defteri (tahmini eşleme). Bildirim yalnızca yeni/kötüleşen bulgu: önce Yusuf'a sabah özeti, kişiye gönderim denetim başına admin bayrağıyla. Proje rapor araçları kimlik olmadığından tüm (pilot) kullanıcılara açık; hassas sütun engeli kalır.
- **Neden `matrixLayout` silinmez**: profil kullanmasa da sohbet ajanı tarih sütunu aralığı için kullanıyor.

## Değişiklik günlüğü

- 2026-12-23 — **Plan 03 açık mod, Plan 04 yükseltme açık, erişim bekleyen SSID doğrulaması** (operatör kararı): `NORA_ANSWER_CHECK` varsayılanı `on`; yükseltme modeli ayrı ayar (`ai_provider_settings` `escalation`, admin yönlendirme kartında seçilir; canlı `gemini-3.6-flash`), normal yönlendirme değişmez. Gemini çağrısına 60 sn sınır. `project_sources.upsert` hâlâ kapalı kaynakta "Doğrulandı…" ile başlayan notu otomatik notla ezmez. 10 erişim bekleyen kimlik GAS `sheets.access_check` + Yusuf'un Drive bağlayıcısı (salt okuma) ile denetlendi: 6'sı var (sahibi Dafne Erp sistem hesabı; Satın Alma/Depo/Malzeme Talep Isparta, Satın Alma/Malzeme Talep Libya Test, Projects) ama GAS dağıtım hesabıyla paylaşılmamış; 4'ü (Isparta Kasa, Isparta Puantaj, Isparta stok 1Ej3pq…, Libya Kasa test) Yusuf'un hesabından da bulunamadı — `AgentPlans/ErisimBekleyenSSID.md`. Koşu #4: 2/5, iki yeni kırılma yeni koddan değil (doğrulayıcı "karşılıyor", yükseltme yok). Bulgu: GAS `sheets.table.query` `max` toplamı tarih sütununda `null` döner (tarih sayısal değil). pytest 440.
- 2026-12-23 — **Ajan ilkeleri planları 01–08 uygulandı** (01–07 → `AgentPlans/UygulananPlanlar.md`; 08 kısmen, `AgentPlans/plan-08-yetki-politikasi.md`; fikirler `AgentPlans/AjanGelistirmeFikirleri.md`). (02) `platform/logging_setup.py`: API ve worker `workspace/logs/{api,worker}.log` (10 MB × 5, uvicorn erişim satırları dahil); `chat_turn_signals` + model, girdi/çıktı/önbellek token, süre, model çağrısı; admin "Son sohbet turları" (`GET /admin/turns`); gece tablosunda toplam token + ortanca süre. (01) `conversations/regressions.py` + `regression_runs`; `replay_chat_regressions.py --baseline`, `forbid`, `maxSeconds`; admin "Gerileme seti" kartı (`GET/POST /admin/regressions`); kural "Süreç ve git"te. (05) cevap altında 👍/👎 (+ 👎 notu ≤300, maskeli), `POST /chat/feedback` oturum eşleşmeli, `chat_feedback`, `user_negative` → gece + aday notu. (06) `note_quality` `hint_mismatch` (büyük harfli ad ↔ yakın başlık, ör. "ŞİRKET" → "ŞİRKET (Seçimli)"), `hint_texts` `updatedAt`, `reviewAfterDays` (vars. 90) + gece "gözden geçirilecek notlar"; `tests/reports/test_prompt_hygiene.py`. (07) `mail/mail_budget.py` (kota saatlik `system.health`; critical her zaman, cevap/iletim >10, bildirim >20, hatırlatma >30; gelen posta `mail_budget` ile DEFERRED; günde bir "kota azaldı"), `platform/degradation.py` (ham hata yerine açık Türkçe mesaj + `degraded:<tür>`; admin teknik ayrıntıyı görür), keşif sırası vadesi geçmiş AI notu çok olan kaynak önce, gece bildiriminde kalan e-posta kotası. (03) `conversations/answer_check.py`: riskli turda (dürtme, araç hatası, ≥4 araç, kesik/ipuçlu sonuç) tek kısa doğrulama çağrısı; `NORA_ANSWER_CHECK` varsayılan **shadow** (yalnızca `answer_mismatch_shadow`), `on` tek düzeltme turu ya da uyarı eki. (04) `escalation_model`: bayrak (admin yönlendirme kartı ya da `NORA_ESCALATE_ON_SIGNAL=1`) açıkken uydurma değer / doğrulayıcı düzeltmesi / aynı araçta ikinci hata turun kalanını kompleks hücrenin aynı sağlayıcıdaki modeliyle yapar; bugün yönlendirme politikası boş olduğu için etkisiz. (08) `platform/policy.py` (`NORA_PILOT_MODE`, `PILOT_RELAXATIONS`, `APPROVED_GAS_WRITE_ACTIONS`), "Yetki politikası" tablosu, `tests/integrations/test_policy.py`. Gerileme karşılaştırması: #1 (eski kod) 4/5 → #2 (Plan 01–02) 4/5, yeni kırılma yok → #3 (tümü) 3/5; #3'teki "yeni kırılan" IdariKadro vakası beklenti ifadesi eksikliğiydi (cevap "tamamı kopyalanmış değildir"; beklentiye eklendi), hakediş ödeme vakası üç koşuda da kararsız. Bulgular: (a) `conversation_store.IP_MEMORY_CUES` "kimin"/"hangi" içerdiği için bu kelimeli her soruya aynı IP'nin önceki cevapları bağlam olarak giriyor — gerileme koşuları birbirini kirletiyor, canlıda da eski cevaplar veri sanılabilir (karar operatörde); (b) `REPORT_PROMPT`'taki "izin (İzinler)" rolünün kayıtlı kaynağı yok; (c) Gemini kota hatasında yedek `gemini-3.8-flash` 174 sn askıda kaldı (tur 191 sn); (d) financedata `sheets.table.query` bir koşuda 108 sn. Testlerde `NORA_MAIL_BUDGET=off`, `NORA_ANSWER_CHECK=off` (`tests/__init__.py`). pytest 440.
- 2026-12-23 — **GAS temel paketi + erişim durumu + sohbet sinyalleri + dış e-posta yönlendirme** (plan: `~/.claude/plans/compressed-pondering-milner-…md`; fikirler `AgentPlans/AjanGelistirmeFikirleri.md`): (0) dürtme yalnızca kaynak bulunduysa, `CONTROL_PREFIX` + soru tekrarı, `echoes_control` (≥0,25 örtüşme) yankıda dürtme öncesi taslağı döndürür. (E) dış e-posta `route_external_email` + `_route_external_message` (yukarıdaki operatör kararı). (1) GAS `system.health`, `system.capabilities`, `sheets.access_check`, `gasVersion`. (2) sohbet aracı `source_access_status` (`modules/reports/access_status.py`; ID'ler yalnızca admin'e, `live` yalnızca admin), `sync_from_registry` sonunda `recheck_inaccessible` (kayıt defterinden bağımsız). (3) `chat_turn_signals` (`conversations/turn_signals.py`: izden sinyal, maskeli 80 karakter etiket, 30 gün), gece `chatHealth` + `…-chat-gap-review.md` + `workspace/eval/chat_regression_candidates.jsonl`, fikir bağlamına `chat:*` sinyalleri, bildirimde sohbet sağlığı tablosu; `scripts/replay_chat_regressions.py`. (5) puantaj şablonu + modelin rakamsız yorumu; sistem talimatına "Cevap Öncesi Kontrol". Faz 4 (hiyerarşik araçlar) ölçüm toplanana kadar başlamadı. Gerileme seti (`workspace/eval/chat_regressions.jsonl`, 5 vaka) ilk koşuda GAS sort kısıtı yüzünden yanlış "en son ödeme" cevabını yakaladı → GAS @50; son koşu 5/5. pytest 408, npm 82.
- 2026-12-23 — **gece çalışması düzeltmeleri**: (1) keşif AI notları 4 Aralık'tan beri %77 reddediliyordu — prompt "sourceNote tabs dizisi" diyordu, model `tabs`'ı `sourceNote` içine koyuyordu; `review_sheet_discovery_context` iç içe `tabs`'ı kabul eder, istenmeyen/yinelenen sekmeyi atar, eksik sekme sonraki turda sorulur; `_validate_ai_note` profilde olmayan başlıklı keyField/columnNote'u atar (önce tüm notu reddediyordu). Geçmiş 207 yanıtın replay'i: kayıt %23 → %88. (2) `_clean_sheet_tabs` sekme adını kırpmaz ("29.08.2026 " her gece `sekme bulunamadı`). (3) Fikir üretimi son 7 günde kullanılmamış keşif sinyali yoksa modeli çağırmaz (`no_new_discovery_signals`; 2026-12-23 gecesi 7 fikrin 7'si aynı iki sinyaldendi). (4) Keşif AI inceleme/kaydetme hataları `operation_events`'e yazılır (servis stdout'u dosyaya gitmiyor). (5) GAS @47 `importedFrom.scope` (whole_tab/partial/unknown); `find_registered_sources` her içe aktarıma düz Türkçe `meaning` ekler — model `filtered:true`'yu görüp IdariKadro'yu (yalnızca kişi listesi içe aktarılıyor) "filtreli kopya" sayıyordu. (6) `no_data_read_retry` dürtmesi yapı/kaynak sorularında doğru cevabı bozuyordu (geçmişte 6/10); metni artık yalnızca veri sorusunda okumayı ister, yapı sorusunda cevabı korutur. pytest 394.
- 2026-12-22 — **IMPORTRANGE tespiti + R9 kapandı**: GAS `sheetImportedFrom_` (sheet_tools.js) metadata ve `table.describe`'a `importedFrom` ekler; Python önbellek beyaz listesi + `find_registered_sources` `sourceRegisteredAs`. R9: test tarihi geçmişti. `npm test` 75, pytest 392.
- 2026-12-22 — **halüsinasyon koruması + hakediş hafızası**: `agent_engine.ungrounded_values` cevaptaki tarih/tutarı (TR/EN biçim, ISO ±1 gün) bu turun araç sonuçlarıyla kıyaslar; yoksa araç döngüsü içinde bir kez dürter (model araç çağırabilir), hâlâ yoksa cevaba "⚠️ Doğrulanmadı" eklenir. Geçmiş 136 turda 6 bayrak, 6'sı gerçek uydurma (877, 882 dahil). `sheet_read_range`/`sheet_get_date_summary` GAS `action_failed` hatası artık sohbeti düşürmez, modele döner. `report_table_*` araçları proje rolü olmayan kayıtlı kaynakta `spreadsheetId` ile çalışır (erişim sınırı `mcp_bridge` allowlist'i; değişmedi); prompt: farklı para birimi toplanmaz. GAS'tan doğrudan salt-okuma keşfiyle 10 admin hint yazıldı (id 549–558: DB_INTERIMPAYMENTS ×5 — data_interim tahakkuktur, ödeme financedata'dadır —, DB_INVENTORY, WHOUSE_STOCKS, TDF_DATABASE, İCRA TOPLANTISI NOTLARI, Shahat Kat Bazlı İlerleme; Shahat artık erişilebilir). `pytest tests` 391. Canlı: kod servis yeniden başlatılınca, hint'ler hemen.
- 2026-12-22 — **agentic planlar uygulandı**: `conversations/sensitive_mask.py` araç sonuçlarında TCKN (sağlama)/IBAN (mod-97)/TR telefonu modele girmeden maskeler (`agent_engine` FunctionResponse öncesi tek nokta). Satın alma–irsaliye–fatura planı denetim verisi olarak: `delivered_invoice_no_missing` (anomali) ve `invoice_before_delivery` (bilgi); `{today-N}` yer tutucusu. `workspace/agentic_plans` dosyalarına sonuç durumu yazıldı (2 uygulandı, 2 kısmen, 3 reddedildi—başlık ilkesi, 1 engelli—İSG kaynağı yok). `pytest tests` 389.
- 2026-12-22 — **tablolu mail + fikir/plan birleştirme**: `render_agent_email` markdown pipe tablolarını responsive HTML tabloya çizer (dar ekranda media query); gece denetimi özeti başlıklı tablo + hücre linki + "yeni" etiketiyle gider; model mail gövdesinde tablosal veriyi markdown tablosu yazar. Operatör ilkesi: başlık eksikliği hata değildir (rapor/form ekranları) — keşif kanıt kapısı başlığı tek başına kanıt saymaz, absürt başlıklı sekme `layout:<sekme>` notuyla yorumlanır; fikir üreticisi başlık metriklerini görmez, yakın tekrar başlığı (kelime/odak ifadesi benzerliği) reddeder, saatte bir üretir; `DevelopmentIdeaStore` birleşik `-adet` dosyalarını da okur (önceden görünmüyordu → aynı fikirler yeniden üretiliyordu). Profil kaymasında neredeyse boş sütun tip oynaması ve yalnızca başlık değişimi uyumsuzluk sayılmaz. Yeni denetim `future_dated_invoices` (`{today}` yer tutucusu; GAS tarih sınırlı filtre yalnızca tarih hücresini kıyaslar, @45). `sheet_discovery` hata yolundaki `attempts` KeyError düzeltildi. 146 fikir → 26 küme dosyası, 16 keşif planı → 2 birleşik plan. `pytest tests` 387; `npm test` 73/74 (R9).
- 2026-12-21 — **proje raporları + gece denetimi**: SistemDafne MailServisi raporları (bekleyen talep, eksik/fazla teslimat, kasa kodu, İK işaretleme, negatif stok, mesai boşluğu, planlanan izin, yeni kasa hareketi) kopyalanmadan parametrik GAS primitiflerine (`sheets.table.describe|query|match|balance`, `projects.registry.read`) ve veri olarak saklanan denetim kataloğuna (`report_checks`) dönüştürüldü. `modules/reports/`: proje×rol kaynak eşlemesi (`project_sources`, Projects kayıt defteri senkronu, `scripts/seed_project_sources.py`), sohbet araçları `report_*`, `report_audit` gece işi (01:00 sonrası, AI yok) → `knowledge_notes` `audit:*` → yeni/kötüleşen bulgu sabah özeti. Puantaj araçlarına isteğe bağlı `project`. `pytest tests` 379 geçti; `npm test` 72/73 (R9).
- 2026-12-21 — **kullanıcı tablo tanıtımı**: her sayfa açılışında karşılama + kısa direktifler (`/briefing/welcome`); sohbette röportör akışı (`table_briefing_status`, `record_table_briefing`) beyanları `table_briefings`e yazar; admin `/admin/briefings` ve `/export` (güçlü modele verilecek düz metin). Kayıt defterine 4 tablo eklendi: `DB_INVENTORY`, `WHOUSE_STOCKS`, `TDF_DATABASE`, `İCRA TOPLANTISI NOTLARI` (`KASA_LBY_SHAHAT` zaten kayıtlıydı; `DB_INTERIMPAYMENTS` ve `Shahat Kat Bazlı İlerleme` GAS hesabında erişim yok → kaydedilmedi). Canlı: servis yeniden başlatılana kadar yok.
- 2026-12-21 — **kişiler ve tablo sahipleri**: kişi defterine Teknik Ofis/Bütçe/Hakediş/İK sorumluları (unvandan tahmin edilen çalışma alanlarıyla) eklendi; `DB_INTERIMPAYMENTS`→Şenol Tepe, `KASA_LBY_SHAHAT`→Selahattin Bayçelebi, `Shahat Kat Bazlı İlerleme`→Çağdaş Köseoğlu sahip olarak bağlandı (sahip yalnızca erişim-kaybı bildirimi ve export'ta kullanılır; veri kalitesi bildirimi yönlendirmesi çalışma alanı/birim/unvandan gelir). **Hata düzeltildi**: `find_contact_for_interests` boş ('' her metinde geçer) veya <3 karakterli ('ik'⊂'tedarik') değerlerle sahte skor veriyordu; artık ≥3 karakter. Canlı: servis yeniden başlatılana kadar eski eşleşme kodu çalışır (veri yazıldı, davranış aynı).
- 2026-12-08 — **belge kodla senkronlandı**: kök ve alt `AGENT.md` dosyaları şablona göre yeniden kuruldu; "tek şema" iddiası, "Anthropic-only adapter" tanımı, İngilizce/Türkçe karışımı, eksik süreç modeli, eksik riskler düzeltildi; `docs/architecture-plan.md`'e "Gerçekleşen durum", `roadmap_phases.md`'ye düzeltmeler eklendi. Koda dokunulmadı. Canlı: —
- 2026-12-08 `58a2868` — Puantaj deterministik GAS araçları, Gemini model geçişi, yönlendirme kuralları.
- 2026-12-04 `4b14f70`…`e82165b` (7 commit) — GAS yetenek özeti/`dynamic/` kaldırma, sütun şeridi + artımlı profil + analiz betikleri, admin panel ayrımı/hafıza kartı, migration → tek şema, merkezi AI/GAS kayıt + Gemini-only keşif + bilgi notları (aşama 0–3).
- 2026-12-02/03 (`04b0f61`…`301ff58`) — Gemini→Claude geçişi, çoklu sağlayıcı yönlendirme, audit/plan görünürlüğü. 2026-11-30 — modül-özel DB'ler ana DB'ye uzlaştırıldı.

## Derin referans — yalnızca ilgili konuda çalışırken oku

- `server/AGENT.md`: tablo envanteri, iş türleri ve kotalar, keşif/profil planı, posta işleme sınırları, canlı test yöntemi, bilgi notu derinlik katmanları.
- `gas_project/AGENT.md`: action haritası, yeni action reçetesi, deploy/clasp, analiz betiği ve puantaj sözleşmeleri.
- [README.md](README.md): kurulum, çalıştırma, güvenlik duvarı, e-posta ve GAS davranışı (tarihli ve yer yer eski; kodla doğrula).
- [docs/architecture-plan.md](docs/architecture-plan.md): hedef mimari ve gerçekleşen durum tablosu. [roadmap_phases.md](roadmap_phases.md): faz listesi (onay değildir). [docs/ponytail_review_2026-12-04.md](docs/ponytail_review_2026-12-04.md): açık inceleme bulguları.
- `directives/`: canlı politika ve prompt kaynakları.

## Bu dosyayı ne zaman güncelle

- Süreç/zamanlayıcı/iş türü/kota/tablo, erişim ve veri izni, posta/yayın politikası veya GAS action değişince ilgili kuralı **ve** alt rehberi eşleştir.
- Risk çözülünce silme: ~~üstünü çiz~~ **DÜZELTİLDİ (tarih)** + günlüğe tek satır; yeni risk bulunca R-numarası ver.
- Yeni modül/dizin eklenince Görev tablosunu, Genişletme rehberini ve sahip dizindeki rehberi güncelle; `workspace/` içine rehber koyma.
- Kozmetik/CSS/metin değişiklikleri belgeyi etkilemez. Kod ile çelişirse kodu doğru say, belgeyi düzelt, günlüğe `belge kodla senkronlandı` satırı ekle.
- "Son doğrulama" tarihini yalnızca gerçekten doğruladıysan yükselt.

## Kendini geliştirme protokolü (oturum sonu)

1. Bu oturumda öğrendiğin pahalı bilgiyi (gizli bağımlılık, yanlış teşhis, operatör kararı) ilgili bölüme ekle; kodu okuyunca 10 saniyede anlaşılanı yazma.
2. Riskler: yeni bulgu ekle, çözüleni çiz, doğrulanmayanı etiketle.
3. Geliştirme notları: yapılanı işaretle (`[x]` + tarih), yeni fikri ekle, önceliği güncelle.
4. Günlüğe tek satır (tarih · ne · dosyalar · canlı mı).
5. Dosya ~30 KB'ı aşarsa (katı sınır değil, bölme işareti): tarihçeyi "Derin referans"a veya alt `AGENT.md`'ye taşı; TL;DR + Görev tablosu + Riskler üstte kalmalı.
