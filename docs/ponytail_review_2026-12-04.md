# Ponytail incelemesi — 4 Aralık 2026 değişiklik paketi

Kapsam: Aşama 0–2 (hata kaydı, merkezi kayıt, GAS log, Gemini-only arka plan, keşif oturumu zamanlayıcısı).
Durum: **Bulgular henüz uygulanmadı.** Önce aşamaların canlı doğrulaması yapılacak, sonra bu liste ele alınacak.
Varsayılan yük: bir operatör + birkaç e-posta kullanıcısı. GAS Web App herkese açık (`ANYONE_ANONYMOUS`).

## Değişiklik özeti
Her AI çağrısı, GAS çağrısı ve çalıştırma kaydediliyor; `GAS_Log` sayfası ve `system.logs.read` eklendi; arka plan işleri yalnızca Gemini; bakım/gece penceresinde kuyruğa idea/index işi ekleyen zamanlayıcı; tekrar eden mail hatasında 2 denemeden sonra durdurma; Gmail inbox okuması için tek `ReadTimeout` yeniden denemesi.

## Must fix
1. **GAS log sayfasına yetkisiz yazma** — `gas_project/src/entrypoints/web_app.js` (`writeGasLog_` çağrısı, `finally`), `gas_project/src/modules/system/gas_log.js:writeGasLog_`.
   - Sorun: Yanlış secret'lı istekler dahil her `doPost` satır yazıyor. Anonim biri URL'yi bilirse sayfayı doldurur; 5000 satırdan sonra en eski 1000 silindiği için gerçek geçmiş silinir. `action`/`requestId` sınırsız uzunlukta yazılıyor.
   - Düzeltme: Yalnızca yetki geçtikten sonra yaz (context'e `authorized` bayrağı). Yetkisiz için sadece `console.error`. `action`/`requestId` 80 karakterle sınırla.

## Should fix
2. **Yeniden denenen iş ilk hatayı siler; çökme "running" bırakır** — `server/src/nora/platform/queue/worker.py` (`run_ledger.start`, `_finish_run`), `platform/ai_exchange_log.py` (`INSERT OR REPLACE INTO agent_runs`).
   - Aynı `item.id` ile REPLACE ilk denemenin "failed" kaydını ezer. `_finish_run` lease kontrolünden önce çağrılıyor (lease kaybedilen iş "ran" görünür). Süreç ölürse satır sonsuza dek `running`.
   - Düzeltme: `run_id = f"{item.id}:{item.attempts}"`; `_finish_run`'ı lease kontrolünden sonra çağır; 1 saati geçen `running` satırlarını okurken `failed` say.
3. **Gece incelemesinde AI çağrıları run'a bağlanmıyor** — `modules/planning/autonomous_jobs.py` (`OPERATION_CONTEXT.set((run_id, "nightly"))`).
   - İç bağlam `nightly-<uuid>` ile ledger run_id'sini ezer; `/admin/runs/{id}/exchanges` nightly için boş döner.
   - Düzeltme: Ledger run_id'sini döngüye geçir veya iç id'yi `detail_json`'a yaz.
4. **`ai_exchanges` sınırsız büyüyor** — `platform/ai_exchange_log.py` (`record_exchange`, `exchanges()`).
   - Araç döngüsü her turda tüm konuşmayı yeniden gönderiyor (tur başına 30–88k token); mail başına ~1 MB. Retention yok; exchanges endpoint'i tüm satırları tek yanıtta döndürüyor.
   - Düzeltme: Yalnızca önceki çağrıdan sonra eklenen mesajları sakla veya boyut sınırı + 30 gün silme; endpoint'e `limit`.
5. **Mail 2 hatada kalıcı "NEEDS_REVIEW"a düşüyor** — `modules/mail/scheduled_mail.py` (`MAX_REPLY_GENERATION_FAILURES`, `reply_generation_failure_count`).
   - Sayım tüm zamanı kapsıyor, zaman penceresi yok. 4 Aralık'ta sağlayıcı değişince düzelen mail bu kuralla insan müdahalesi beklerdi.
   - Düzeltme: Yalnızca son 30 dakikadaki hataları say veya sağlayıcı ayarı değişince sıfırla. `NEEDS_REVIEW` mailleri admin panelinde görünüyor mu kontrol et.
6. **Gece otomatik keşif başlıyor** — `modules/planning/discovery_session.py` (`ideaEnabled`/`discoveryEnabled` kontrolü).
   - Bu bayraklar 19:00–07:00 arası (`off_hours`) kendiliğinden true; Gemini açıksa günde 12 fikir + 4 Drive indeks işi (her biri ~33 GAS sayfası) kimse istemeden başlar. İstenen: yalnızca bakım modunda.
   - Düzeltme: İki koşula `status.get("active")` ekle.
7. **Boş yanıt yeniden denemesinin testi yok** — `modules/conversations/agent_engine.py` (`if not answer:` bloğu).
   - Yeniden denemede model yine araç çağırırsa hata mesajı "gösterilebilir metin yok" der ve nedeni gizler.
   - Düzeltme: Sahte router ile iki test (ilk boş/ikinci dolu; iki boş); araç çağrısı durumunda ayrı hata mesajı.

## Nice to have
8. **Küçük israf** — `ai_exchange_log.py`, `provider_model_router.py`, `modules/monitoring/autonomous_discovery.py`, `modules/monitoring/sheet_discovery.py`.
   - Her AI çağrısında yeni `AIExchangeStore` şema betiği çalıştırıyor (router `__init__`'inde bir kez oluştur).
   - Keşif döngüsü her boşta turda satır yazıp siliyor (yalnızca iş varsa yaz).
   - `int(os.getenv("NORA_DISCOVERY_MAX_..."))` sayı olmayan değerde import'u düşürür.

## Verdict
Önce 1; sonra 2, 3, 5, 6. Lean: yaklaşık −15 satır (madde 8).

## Kontrol edilmeyenler
`NEEDS_REVIEW` maillerinin admin panelinde görünürlüğü; yalnızca Gemini yapılandırıldığında `Anthropic(api_key="")` davranışı; GAS e-tablo yazma kotasının gerçek istek hacmindeki etkisi.
