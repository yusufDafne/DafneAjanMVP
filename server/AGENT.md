# server/AGENT.md — Python/API uygulaması (`nora` paketi)

> Son doğrulama: 2026-12-08 · Sınıf: L · Paket kökü `server/src/nora`
> Bu dosya yalnızca `server/` için geçerlidir; paylaşılan güvenlik/karar kuralları ve riskler (R1–R15) [../AGENT.md](../AGENT.md)'dedir. Kod ile çelişirse kod doğrudur. Önceki sürümün İngilizce/Türkçe karışık anlatımı yeniden yazıldı; operatör kararları ve kota sayıları korundu, eskimiş olanlar düzeltildi (aşağıda "günlük").

## TL;DR

- Tek paket `nora`: `api/` (FastAPI) → `modules/<alan>/` (iş kuralları + SQLite store'ları) → `adapters/` (GAS, Claude, Gemini) + `platform/` (config, DB, kuyruk, kayıt). Başlatma: `uvicorn nora.api.app:app --app-dir src` ve ayrı `python -m nora.worker`.
- **İki süreç aynı SQLite'ı kullanır**: API lifespan'ında 5 arka plan görevi, worker'da kuyruk + hatırlatma (bkz. kök "Süreç modeli").
- Yollar/ayarlar yalnızca `nora.platform.config`'ten gelir (`settings`, `WORKSPACE_DIR`, `DATABASE_PATH`…); modülün `__file__`'ından yol üretme.
- **Tablolar iki yerde kurulur**: `platform/database/schema.py` (14 tablo) ve her store'un kendi `CREATE TABLE IF NOT EXISTS`'ı (~28 tablo). Sütun eklemek = geliştirme DB'sine elle `ALTER` (migration yok).
- Arka plan AI yalnızca Gemini; sohbet/posta Claude+Gemini. Tüm AI/GAS çağrıları `agent_runs`/`ai_exchanges`/`api_response_logs`'a tam içerikle yazılır (geçici operatör kararı; retention yok).
- Test: repo kökünden `venv\Scripts\python.exe -m pytest tests -q` (353 geçti, ~40 sn) — canlı sunucu ve gerçek DB gerekmez.

## Görev → bakılacak yer

| İş | Önce bak | Dikkat |
|---|---|---|
| Yeni HTTP ucu | `api/routes/<x>.py`, `api/routes/__init__.py` (`api_v1_router`), `api/schemas/` | Admin ise `Depends(require_admin)`; yanıt zarfı/hata biçimi `bootstrap.py` |
| Sohbet araç ekle/değiştir | `modules/conversations/agent_engine.py`: `chat()` içinde `function_declarations` (~2668–3231) ve `elif name == …` (~3321–4000) | `public_user` dalını unutma; `puantaj_tools.py` ayrı modül kalıbıdır |
| Kullanıcı tablo tanıtımı (röportör) | `modules/conversations/table_briefings.py`; `agent_engine.chat` içinde `BRIEFING_TOOLS` dalı | Araçlar e-postada kapalı; `record_table_briefing` metni trace/audit'te redakte; `find_registered_sources` + briefing aracı birlikte veri-okuma nudge'ını tetiklemez |
| Sistem promptu | `agent_engine.load_system_instruction` | `directives/` 3 dosya + `workspace/MEMORY_LOG.md` + etkin playbook'lar buraya girer |
| Yeni arka plan iş türü | `worker.py` (işleyici sözlüğü ~satır 361), `planning/discovery_session.py` (aralık/gün sınırı), `api/routes/admin.py` (~208 iş türü listeleri) | Gemini-only bağlam (`gemini_only`/`prefer_gemini`); yeni iş `ensure_ai_available()` çağırmalı |
| Keşif/profil kuralı | `monitoring/autonomous_discovery.py` (`_profile_plan`, kotalar), `monitoring/sheet_discovery.py` (state/snapshot), `monitoring/source_context_index.py` (profil/sütun/bağlam) | Ham değer saklanmaz; GAS limitleriyle eşleşen sabitler |
| Hassas veri maskeleme | `conversations/sensitive_mask.py` | Araç sonucu modele dönmeden TCKN/IBAN/telefon `[gizli:…]`; yeni araç eklerken ayrıca bir şey gerekmez |
| Bilgi notu / hafıza | `monitoring/knowledge_notes.py`, `note_quality.py`, `analysis_scripts.py` | Hint bütçesi: prompta kaynak başına son 8 hint, 600 karakter |
| Admin kayıt defteri/kişi | `administration/admin_registry.py`, `contacts/contact_store.py` | Allowlist tek kapı: GAS çağrısından önce kayıt/erişim geçmişi kontrolü |
| Posta (gelen/giden) | `mail/scheduled_mail.py` (`MorningMailWorker`, store), `mail/email_policy.py`, `agent_engine.process_inbound_email`/`draft_inbound_email_reply` | Mesai 08:30–19:00, bakım kapalı; iç alıcı doğrulaması |
| Hatırlatma / satır uyarısı | `work/reminder_scheduler.py`, `work/reminders.py`, `work/sheet_event_alerts.py` | Zamanlama Python; yalnızca kullanıcı isteğiyle |
| Fikir/gece değerlendirme | `planning/autonomous_jobs.py`, `planning/development_backlog.py` | Fikir dosyası adı deseni ↔ skill uyumsuzluğu (R2) |
| AI yönlendirme/model | `adapters/provider_model_router.py`, `adapters/claude/model_router.py`, `adapters/gemini/model_adapter.py`, `administration/ai_provider_settings.py` | `has_enabled_gemini_models` seçili model listesine bakar, `enabled` bayrağına değil |
| Kuyruk/worker | `platform/queue/work_queue.py`, `queue/worker.py` | Lease 300 sn, yenilenir; `max_attempts`, `priority` (küçük = önce) |
| Operasyon/AI kaydı | `platform/operation_log.py`, `platform/ai_exchange_log.py` | `operation_events`'e içerik yazma |
| Şema | `platform/database/schema.py` + ilgili store | Tablo envanteri aşağıda |

## Çalışma kuralları ve kullanıcı kararları

- Yol/ayar: `nora.platform.config` (`NORA_WORKSPACE_DIR`, `NORA_DATABASE_PATH`; göreli yol proje köküne çözülür). `static_dir`, `directives_dir`, `gas_project_dir` da oradan.
- Üretimdeki tüm store'lar `DATABASE_PATH`'i paylaşır; modül başına `*.sqlite3` açma. Veri taşıma gerekirse açık migration + doğrulama + sonra kaynak silme (2026-11-30 uzlaştırması).
- Testler geçici dizinde DB kullanır; canlı `workspace/` verisine erişmez/değiştirmez. Testler `.env` sırlarına bağımlı olmamalı (`tests/integrations/test_gas_contract.py` GAS log aramasını yamayla kapatır).
- Admin rotaları `api.dependencies.require_admin` (transport peer IP; yönlendirme başlıkları güvenilmez).
- Kişisel içerik, sır ve ham dış servis hatası loglara girmez. `operation_events` gizlilik-güvenli geçmiştir: yaşam döngüsü durumu, süre, güvenli hata sınıfı/kodu, opak korelasyon kimliği — **istek/yanıt gövdesi, prompt, posta içeriği, ham istisna metni yok**.
- **Geçici operatör kararı (2026-12-04, hassas veri incelemesine kadar):** tam Claude/Gemini istek+yanıt gövdeleri `ai_exchanges`'te (sistem promptu+araçlar `prompt_blobs`'ta tekilleştirilmiş), GAS isteği (`secret` hariç)+yanıtı `api_response_logs`'ta, posta/sohbet içeriği kendi tablolarında. `operation_events` payload taşımaz ama posta yanıt üretim hatalarında `metadata_json`'a kısa `error_message` yazar. Retention yok; veritabanını paylaşmadan veya admin erişimini genişletmeden önce redaksiyon/retention ve yalnızca-admin erişimini geri getir. Adminler `/admin/runs` ve `/admin/runs/{id}/exchanges` ile okur.
- Fikirlerin tek kaynağı `workspace/agentic_reviews/`: fikir başına tek `YYYY-MM-DD-NN-review.md` (kodun kabul ettiği ad; sıra gün içinde artar), durum ve değerlendirme aynı dosyada; fikir/rapor SQLite'a yazılmaz. `workspace/agentic_plans/` plan önerileri, `workspace/escalations/` GAS köprüsünün ticket kuyruğu (admin API okur; boş olsa da silme). Admin `/review-plan-feed` bunları ve `AgentPlans/`'ı birlikte gösterir. Plan = uygulama izni değildir. **⚠️ R2:** diskteki dosyalar `-adet` adında, kod yalnızca `-review` kabul eder.
- Dağıtım, dış yazma veya kod çalıştırma operatör onayı olmadan yapılmaz. Mevcut Sheet/Drive içeriğine yazılmaz.
- **Gmail:** polling 24/7 rastgele aralıkta (30 sn–23 dk); gelen posta *işleme* yalnızca 08:30–19:00 yerel ve bakım kapalıyken. Yalnızca kurum içi gönderene tek erteleme bildirimi. Otomatik yanıt yalnızca kuyruktaki `threadId`'yi çeker: ≤8 önceki ileti, her biri ≤2.000, toplam ≤12.000 karakter; güncel ileti bir kez. Geçmiş boş/erişilemezse güncel iletiyle devam edilir ve sonuç kaydedilir. Kurum içi gövdeler SQLite'ta 90 gün, sonra silinir; ham gövde audit/log/agentic plana kopyalanmaz. İç talepler mevcut sohbet araçlarıyla **normal (admin olmayan) kullanıcı** olarak işlenir; kayıtlı-kaynak allowlist'i ve salt-okuma korunur (Yusuf dahil). Yanıt orijinal thread'de; "tümünü yanıtla" yalnızca güncel başlıklar ve thread katılımcıları tamamen izinli iç alıcı ise ve Nora'nın kendi adresleri çıkarılırsa otomatik. Aksi halde inceleme. Dış posta admin inceleme yolunda, gövdesi saklanmaz. Yetenek açığı → sınırlı, gizlilik-güvenli plan (`agentic_plans/`).
- Arka plan AI giriş noktaları (`agent_engine.py`) `ensure_ai_available()` çağırır; yalnızca posta taslağı `ensure_claude_available()` ister. `AIModelRouter.has_enabled_gemini_models` seçili model listesine bakar: Gemini'yi kapatmak için listeyi boşalt.

## Mimari

### Süreçler ve görevler

- **API süreci** (`bootstrap.create_app`, lifespan): `NightlyImprovementWorker.run` (19:00 gece değerlendirmesi; `idea_mode_active`/`discovery_completed` bağlı), `ProactiveDataQualityMonitor.run`, `AutonomousSheetDiscoveryWorker.run`, `MorningMailWorker.run`, `DiscoverySessionScheduler.run` (kuyruğa iş atar). Ek: istek ID'si ara katmanı (`X-Request-ID`), ortak hata zarfı `{error:{code,message}, detail, requestId}`.
- **Worker süreci** (`worker.py`): `WorkWorker` (kuyruk) + `LocalReminderScheduler` + 60 sn'de bir `worker/heartbeat` olayı. İşleyiciler: `development_review`, `idea_generation`, `sheet_template_index`, `knowledge_deepen`, `knowledge_quality`, `knowledge_analysis`. `NightlyImprovementWorker` worker'da da kurulur (parametresi farklı: `idea_mode_active` yok) — çift kurulum, gereklilik doğrulanmadı.
- `AppServices` (`api/services.py`): `agent`, `work_queue`, `reminder_store`, `scheduled_mail_store`, `maintenance_store`, `client_usage_store` + yukarıdaki beş görev.

### İş türleri, aralıklar ve günlük sınırlar

| İş türü | Kim kuyruğa atar | Aralık / gün sınırı | Not |
|---|---|---|---|
| `idea_generation` | `DiscoverySessionScheduler`, admin "Şimdi fikir üret" | 5 dk / 12 | öncelik 5; çıktı `agentic_reviews/*.md` |
| `sheet_template_index` | scheduler, admin "Keşfi başlat", admin sohbeti | 2 sa / 4 | kayıtlı kaynakların profili; `modifiedAt`+sekme imzası+profil değişmediyse atlar; `fullRefresh` zorlar |
| `knowledge_deepen` | scheduler | 30 dk / 6 | öncelik 9, max 2 deneme; seviye 3→4 veya 7 günden eski/yeni admin hint'ten eski seviye-4 notu |
| `knowledge_quality` | indeks işi bitince | 4 | metadata-only kontrol, AI yok; şüpheli not → `quality_finding` (otomatik düzeltme yok) |
| `knowledge_analysis` | indeks işi bitince | 4 / ≤12 GAS çağrısı | profile göre betik seçer (tarih serisi→`matrix_summary`, ≥1000 satır→`long_table_summary`); `analysis:<betik>:<sheetId>` sistem notu; keşif incelemesi absürt başlıklı sekmeye `layout:<sekme>` yorum notu yazar (AI yok), ikisi de sohbette `measuredFacts` |
| `development_review` | admin ucu `POST /admin/work-items/development-review`, gece | — | açık fikirleri değerlendirir |
| `report_audit` | scheduler (keşif penceresi, 01:00 sonrası; Gemini gerekmez) | günde 1 / ≤40 GAS çağrısı | `modules/reports/audit_session.py`: Projects senkronu → etkin denetimler × uygun projeler → `process`/`project:<ad>`/`audit:<denetim>` notu (+ `cursor:<denetim>`) → yeni/kötüleşen anomali → `reminders` ile sabah özeti (idempotency: alıcı + denetim@parmak izi), en çok 20 mail; AI yok |

- Scheduler `tick` 60 sn; aralık **minimumdur**, gün sınırına ulaşınca kuyruğa atmayı bırakır. Tek worker işleri sırayla yürütür.
- Pencere: bakım (manuel + `idea`/`discovery` modları) **veya** 19:00–07:00 yerel (`off_hours`). Bilinen boşluk (R7): `off_hours` tek başına yeterli, bakım açık olmasa da keşif başlar; bakımı kapatmak gece penceresini durdurmaz.
- Gece değerlendirmesi: 19:00, en çok 2 deneme, 60 sn bekleme; yalnızca profil değişince veya kayıtlı not inceleme tarihine ulaşınca çalışır.
- `AutonomousSheetDiscoveryWorker` ayrı döngü: gecelik 20 kaynak, çevrim başına 3 tarama / 10 olay; AI bütçesi `NORA_DISCOVERY_MAX_AI_CALLS` (varsayılan **60**) ve `NORA_DISCOVERY_MAX_ESTIMATED_TOKENS` (varsayılan **300.000**) — eski notlardaki "10 çağrı / 50.000 token" eskidir. Boşta yoklama 300 sn, aktifte 60 sn. Her GAS çağrısından önce erişim yeniden doğrulanır; yalnızca SQLite'taki kayıtlı kaynaklar.
- Keşif ham satır değeri değil satır hash'i ve toplu sayım saklar. Claude/Gemini'ye yalnızca şema/değişiklik özeti ve toplu profil tabanlı kaynak/sekme/seçili sütun bağlamı gider; ham hücre gitmez. AI notları parmak izli, sınırlı ve **güvenilmeyen ipucu**dur. Admin çalıştırması AI incelemesini kapatabilir.
- Sheet keşfi mini planları repo kökündeki `AgentPlans/`'a yazılır (bekleyen dosyalar görünür/izlenmez). Plan uygulanıp doğrulanınca tam içeriği `AgentPlans/UygulananPlanlar.md`'ye eklenir, tekil dosya silinir; birleşik geçmiş normal commit edilebilir. Keşif worker'ı kaynak kodu değiştirmez.

### Profil planı (GAS ile eşleşen sabitler)

- `_profile_plan`: satır bloğu × sütun şeridi; çağrı başına en çok `GAS_PROFILE_BATCH_ROWS` satır (varsayılan 2500, en çok 5000) ve satır×sütun ≤ 250.000 hücre (GAS `PROFILE_BATCH_MAX_CELLS` ile **aynı olmalı**), sekme başına 2.000 sütuna kadar; profil en çok 100 sütun saklar. Ardışık ≥7 tarih başlığı tek `tarih sütunları` serisine iner (ilk/son tarih, sayı, son dolu gün); sekme adına değil başlık desenine bakar. **Sınırlar değişirse önce GAS, sonra Python deploy et.**
- Artımlı profil: değişen kaynakta yalnızca satır eklenmişse (aynı sütun/başlık, tarih serisi yok, son tam okuma <7 gün) yeni satırlar okunup `merge_profile_increment` ile birleştirilir; aksi halde veya `fullRefresh` ile tam okunur. Profil `fullProfiledAt` ve `growth` saklar (parmak izine dahil değil).
- Admin keşfi (`sheet_template_index`) aynı atlama kuralını uygular.

### Bilgi notları ve derinlik katmanları (Aşama 3)

- `knowledge_notes` (`monitoring/knowledge_notes.py`): `subject_type`/`subject_id`, serbest `kind`, `payload_json`, `origin` admin|ai|system. Aynı konu/tür/köken yeni notu öncekine `supersedes_id` ile bağlar.
- Derinlik hesaplanır, saklanmaz: 0 kayıtlı kaynak, 1 sekme profilleri, 2 sütun profilleri, 3 AI bağlam notları, 4 `relationships` AI notu.
- Admin ipuçları `POST /admin/hints` (`spreadsheetId`, `text`, isteğe bağlı `tab`) ile verilir; bağlam incelemesine ve ilişki analizine güvenilir `adminHints` olarak girer. `GET /admin/knowledge?spreadsheetId=` notları ve derinliği listeler.
- Keşif hataları `operation_events`'e `discovery.ai_review`/`discovery.source_index` olarak kısa `error_message` ile yazılır. `Puantaj ana veri` derinlik 0'da kalıyor; nedeni için `discovery.source_index` olaylarına bak (doğrulanmadı).
- Fikir üretimi `build_idea_discovery_context` ile `gasCapabilities` (betik kataloğu + kapsam sayıları, `capability_coverage`) ve `gas:*` sinyallerini alır; yalnızca sayı ve katalog metni (kaynak adı/kimliği, kaynak kodu gitmez).

### GAS köprüsü (`adapters/google_apps_script/mcp_bridge.py`)

- `GAS_ACTION_NAMES`: Python araç adı → GAS action (tam liste `gas_project/AGENT.md`). Zaman aşımı: varsayılan 60 sn; `GAS_LONG_ACTIONS` (metadata, analiz betikleri, puantaj) 180 sn; bağlantı 10 sn. `gmail_search_inbox` için tek `ReadTimeout` yeniden denemesi.
- Her çağrı `operation_events`'e güvenli metadata, `api_response_logs`'a tam yanıt yazar (60 gün). GAS tarafında `doPost` `GAS_Log` sayfasına metadata satırı yazar (script property `GAS_LOG_SPREADSHEET_ID`); okuma yalnızca `system.logs.read` + `GAS_LOG_SECRET_KEY` ile.
- `SPREADSHEET_ID_PATTERN` `^[A-Za-z0-9_-]{20,128}$`.

## Tablo envanteri (hangi dosya kurar)

- `platform/database/schema.py` (14): `work_items`, `source_contexts`, `sheet_tab_profiles`, `sheet_column_profiles`, `sheet_context_findings`, `drive_inventory_runs`, `drive_inventory_files`, `sheet_ai_context_notes`, `sheet_tab_access_observations`, `nightly_discovery_strategies`, `discovery_strategies`, `operation_events`, `operation_imports`, `api_response_logs`.
- `platform/ai_exchange_log.py`: `agent_runs`, `ai_exchanges`, `prompt_blobs`, `ai_provider_settings_history`. `adapters/claude/model_router.py`: `model_calls`.
- `administration/`: `assigned_plans`, `spreadsheet_sources`, `spreadsheet_access_history`, `spreadsheet_source_inventory` (`admin_registry`); `ai_provider_settings`; `client_usage`; `maintenance_settings`, `maintenance_windows`.
- `contacts/`: `contacts`, `contact_profiles`. `conversations/`: `conversation_messages`, `ip_memory_messages`, `agent_capabilities`, `table_briefings` (kullanıcı tablo beyanları: tablo/sekme, konu, metin ≤1500, `reporter`, `reporter_key` = `ip-sha256:` bellek anahtarı; ham IP yok; retention yok).
- `mail/scheduled_mail.py`: `inbound_mail`, `inbound_mail_processing`, `mail_job_runs`, `mail_scan_state`, `observed_mail_contacts`, `scheduled_mail_drafts`.
- `monitoring/`: `knowledge_notes`; `sheet_discovery_*` (`state`, `snapshots`, `events`, `findings`), `nightly_discovery_usage`; `monitor_findings|scopes|state|workbooks` (`system_monitor`).
- `work/reminder_scheduler.py`: `reminders`, `reminder_events`, `reminder_worker_state`.
- `reports/`: `project_sources` (proje × rol × ID, `accessible`, `is_test`, köken seed|registry), `report_checks` (denetim kataloğu: action + params/rule şablonu, `enabled`, `notify_contacts`, köken seed|admin|ai, `version`).
- Büyüme: hiçbir yerde retention yok. `ai_exchanges` en hızlı büyür (araç döngüsü konuşmayı yeniden gönderir, mail başına ~1 MB), sonra `api_response_logs`. `GAS_Log` sayfası en çok 5000 satır (sınırda en eski 1000 silinir). DB 2026-12-08'de ≈85 MB. Zamanlamayı genişletmeden önce tablo boyutlarını ölç.

## Tablo şekilleri: puantaj ve mesai matrisi (tam metin)

- Matris biçimi: başlık satırı 1; A–L personel özlük (statik); **M sütunundan itibaren tarih sütunları**. `Mesai_Puantaj` (mesai saati) ve `IdariKadro` (gün puantajı) aynı düzende; ~500 tarih sütunu, ~1.000'e büyüyecek (günler sağa eklenir); ~350 personel. `PUANTAJ` uzun tablosu ayrı rapordur (~35 bin satır × 10–15 sütun, iki yönde büyür).
- Düzen koda gömülmez: statik/tarih sınırı her keşifte başlık desenine göre yeniden bulunur (ardışık ≥7 tarih başlığı → tek `tarih sütunları` serisi). GAS `matrixLayout` (yalnızca iki ad, 12 sütun) ada bağlı eski metadata'dır; **profil kullanmaz ama sohbet ajanı tarih aralığı için kullanır — silme**. Matris sekmeleri her zaman tam okunur (artımlı okuma yalnızca tarih serisi olmayan, yalnızca satır eklenen uzun tablolarda). Hücre bütçesi (250.000) çağrı güvenliğidir; yoğun veride GAS içi analiz kullan. Ölçüm: `openById` ≈ 4–5 sn sabit; 2.500×18 ≈ 11 sn.
- Puantaj/mesai soruları: `puantaj_aggregate|person|describe` (GAS `sheets.attendance.*`) deterministik hesaplar, **yanıt metnini Python şablonu yazar** (`puantaj_tools.py`). `sheet_read_range` bu iki matriste 200 hücreyi aşan okumayı reddeder (`blocked_matrix_read`). Sonuçta yalnızca ad-soyad ve DFN dönebilir; T.C./sigorta vb. asla.

## Bilinen sorunlar / açık noktalar

Ayrıntı ve öncelik kök [../AGENT.md](../AGENT.md) "Riskli noktalar": R2 (fikir dosyası adı), R3 (GAS_Log), R4 (`AgentEngine`), R5 (şema), R6 (retention), R7 (gece keşfi), R8 (run kaydı/posta sayacı). Açık inceleme bulguları `docs/ponytail_review_2026-12-04.md`'de, henüz uygulanmadı (madde 1 = anonim çağıran `GAS_Log` satırı yazabilir). Aşama 4 (chat/mail `knowledge_notes` sorgusu) ve 5 (MVP denemesi) bekliyor.

## Geliştirme fikirleri (yapılmadı)

- [ ] `chat()` araç kayıt defteri (R4); araç başına modül.
- [ ] Store `CREATE TABLE`'larını `schema.py`'de toplamak ya da bu envanteri güncel tutmak (R5).
- [ ] `AIExchangeStore` şema betiğini her AI çağrısında çalıştırmak yerine router `__init__`'inde bir kez kurmak; boştaki keşif döngüsünün satır yazıp silmesini kaldırmak; `int(os.getenv(...))` ayrıştırma hatasında import düşmesini önlemek (ponytail #8).
- [ ] `ai_exchanges` yalnızca yeni mesajları sakla / 30 gün sil; `exchanges` ucuna `limit`.

## Doğrulama ve canlı test

- Birim testi: repo kökünden `pip install -r requirements.txt`; `python -m unittest discover -s tests -t .` veya `venv\Scripts\python.exe -m pytest tests -q`; odaklı: `tests.work.test_work_queue`, `tests.monitoring.test_sheet_discovery`. Mevcut sunucu sürecini geliştirme sırasında başlatma/durdurma/yeniden başlatma.
- **Canlı test (operatör onaylı, 2026-12-04):** `server/start_agent.ps1 all` / `stop_agent.ps1 all` (Görev Zamanlayıcı; API portu **7000**, `.env` `PORT`'u değil). Kod değişikliğinden sonra ikisini yeniden başlat. Canlı keşif/fikir testi: `MaintenanceStore.set_manual` + `set_mode("idea"|"discovery", True)`; `workspace/nora.sqlite3`'te `agent_runs`/`ai_exchanges`'i izle; sonunda hepsini kapat, bakım modunu eski haline getir.
- `start_agent.ps1`/`install_startup_task.ps1` görev adları `KurumsalAjanFastAPI` ve `KurumsalAjanWorker`'dır.

## Değişiklik günlüğü

- 2026-12-21 — `table_briefings` modülü/tablosu, `GET /briefing/welcome`, admin `/admin/briefings` + `/export`, `chat()` içine briefing araç dalı ve `BRIEFING_PROMPT`; kök günlüğe bakın. Konular: `table_briefings.TOPICS` (ilk dördü çekirdek: birincil sayfalar, amaç, istisna, çalışma prensibi).
- 2026-12-08 — belge kodla senkronlandı: tablo envanteri (şemanın dağınık olduğu), süreç modeli, iş türü tablosu ve kotalar yeniden yazıldı; keşif AI bütçesi 10/50.000 → 60/300.000 (kod: `sheet_discovery.py`) düzeltildi; adapter tanımına Gemini ve sağlayıcı yönlendirici eklendi; belge Türkçeleştirildi; R-numaraları bağlandı. Koda dokunulmadı.
- 2026-12-04 — canlı test izni, geçici tam-içerik kaydı kararı, `server/migrations/` kaldırıldı (şema `schema.py` + store'lar), keşif oturumu zamanlayıcısı, bilgi notları (aşama 0–3).

## Bu dosyayı ne zaman güncelle

Yeni iş türü/kota/tablo/store, süreç görevi, zamanlayıcı sabiti, AI yönlendirme veya GAS köprüsü değişince. Kozmetik/yeniden adlandırma etkilemez. Kodla çelişirse kodu doğru say ve günlüğe satır ekle.
