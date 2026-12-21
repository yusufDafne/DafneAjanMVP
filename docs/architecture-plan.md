# Nora server ve Apps Script mimarisi

## Gerçekleşen durum (2026-12-08, kodla doğrulandı)

Bu belge **hedef planı** ve alınan kararların gerekçesini anlatır; aşağıdaki bölümler planlanan ağacı gösterir, fiili ağaç değildir. Güncel yerleşim ve kurallar için kök [AGENT.md](../AGENT.md), [server/AGENT.md](../server/AGENT.md), [gas_project/AGENT.md](../gas_project/AGENT.md) esas alınır. Kod ile bu belge çelişirse kod doğrudur.

| Planlanan | Fiili durum |
|---|---|
| `modules/sources/`, `modules/reports/` | **Yok.** Kaynak kataloğu işi `administration/admin_registry.py` (`spreadsheet_sources`) + `monitoring/` içinde; rapor/analiz çıktısı GAS `drive/outputs.js` + sohbet araçları. `reports/` rapor/bildirim hedefi için açılabilir |
| `adapters/windows/` | Yok; Windows entegrasyonu `server/*.ps1` (Görev Zamanlayıcı görevleri `KurumsalAjanFastAPI`, `KurumsalAjanWorker`) |
| `adapters/claude/` yalnız | Bunun yanında `adapters/gemini/` ve `adapters/provider_model_router.py` (çok sağlayıcı yönlendirme); arka plan Gemini-only |
| `platform/auth/`, `platform/observability/` | Neredeyse boş (`auth/request_context.py` 7 satır, `observability/` boş); yetki `api/dependencies.py` + `administration/admin_access.py` (sabit admin IP); günlük `platform/operation_log.py` + `platform/ai_exchange_log.py` |
| "Tek şema/sürümlü migration" | Migration dizini kaldırıldı (2026-12-04); tablolar `platform/database/schema.py` (14) **ve** store'ların kendi `CREATE TABLE IF NOT EXISTS`'ında (~28) kurulur |
| `tests/unit|integration|contract|end_to_end` | Modül dizinleri: `tests/api|administration|contacts|conversations|mail|monitoring|planning|work|integrations` (pytest 353 geçer) |
| "Modüller birbirinin iç fonksiyonlarına erişmez" | Uygulanmıyor: `agent_engine.py` (4145 sat.) çoğu modülün store'unu doğrudan içe aktarır; sohbet+posta+keşif incelemesi+fikir üretimi tek sınıfta (kök R4) |
| API/scheduler/worker ayrı süreçler | Kısmen: iki süreç var — API (lifespan'da 5 arka plan görevi) ve worker (kuyruk + hatırlatma); ikisi aynı SQLite'ı paylaşır |
| GAS `platform/` (authentication/response/validation) | **Yok**; doğrulama/zarf `entrypoints/web_app.js` içinde satır içi; ek olarak `modules/system/gas_log.js` var |
| GAS `tests/unit|contract` | `gas_project/tests/drive|gmail|sheets|scheduler|system` + `helpers/` |
| Kuyruk: öncelik, lease, idempotency, iptal, onay | Öncelik/lease/deneme/iptal/onay var; idempotency anahtarı ve "etkileşimli sohbet ayrı kapasite sınıfı" belgedeki gibi değil (doğrulanmadı) |

Planın "geriye dönük uyumluluk yok / üretim öncesi" varsayımı artık **kısmen geçersiz**: `workspace/nora.sqlite3` gerçek kullanım verisi (posta gövdeleri, AI kayıtları, kayıt defteri) içeriyor; şema değişiklikleri için kök `AGENT.md` R5/R6'ya bak.

## Mimari kararı

Bu çalışma üretim öncesi mimari yenileme olarak ele alınacaktır. Plan, veritabanı
şemaları, modül sınırları, Python import yolları, HTTP API'leri ve GAS action
sözleşmelerinde geriye dönük uyumluluk gerektirmez. Varsayım, şu ana kadar yalnızca
örnek/test verisinin üretilmiş olduğu ve korunması gereken üretim verisi
bulunmadığıdır. Gerçek kullanıcı verisi veya aktif entegrasyon tespit edilirse
yeniden yapılandırmadan önce ayrıca envanter ve yedekleme kararı alınmalıdır.

Hedef; tek bir **modüler monolit** ile başlamak, işleri API'den bağımsız ve kalıcı
bir iş kuyruğunda yürütmek, servisler ve veri kaynakları çoğaldığında aynı modül
sınırlarını ayrı süreçlere/altyapıya taşıyabilmektir. İlk aşamada mikroservis
dağıtımı, gereksiz soyutlama veya henüz bağlı olmayan servisler için boş adapter
oluşturulmayacaktır.

## Hedef Python yapısı

Uygulama, `server/src/nora/` altında gerçek bir Python paketi olur. Repo kökünde
uygulama bağımlılıkları, test yapılandırması ve çalışma/deploy komutları
tanımlanır. Mevcut `server/main.py` merkezli düzen ve eski import yolları yeni
yapıya taşınırken kaldırılır; Uvicorn başlatma komutu ve test importları yeni
paket yoluna göre birlikte güncellenir.

```text
server/
  src/
    nora/
      __init__.py
      bootstrap.py             # Uygulama kurma ve dependency wiring
      api/
        app.py                 # HTTP uygulaması ve middleware
        routes/                # versioned HTTP routes
        schemas/               # İstek/yanıt DTO'ları
        dependencies.py        # Auth ve request-scoped bağımlılıklar
      modules/
        conversations/         # Sohbet oturumu ve bağlam politikası
        work/                  # İş kaydı, durum geçişleri ve öncelik
        planning/              # Planlama, kapasite ve takvim politikası
        sources/               # Kaynak kataloğu, izinler ve freshness
        contacts/              # Kişi, rol ve alıcı doğrulama
        mail/                  # Gelen kutusu, taslak/yanıt ve posta politikası
        reports/               # Analiz çıktıları ve paylaşım kuralları
        monitoring/            # Kontroller, bulgular ve tekilleştirme
        administration/        # Admin kayıtları ve manuel tetikleyiciler
      platform/
        config.py              # Ortam ayarları ve doğrulama
        database/              # Bağlantı, transaction ve sürümlü şema
        auth/                  # Taşıma/kimlik doğrulama ortak altyapısı
        queue/                 # Kalıcı iş kuyruğu ve worker protokolü
        observability/         # Yapılandırılmış log, metric ve tracing
      adapters/
        google_apps_script/    # GAS HTTP client ve sözleşme eşlemesi
        claude/                # Anthropic adapter'ı, model yönlendirme ve token kullanımı
        windows/                # Yerel servis/scheduler entegrasyonları gerekirse
      web/                     # Statik arayüz ve template'ler
  (migrations kaldırıldı 2026-12-04; şema platform/database/schema.py)
  tests/
    unit/
    integration/
    contract/
    end_to_end/
```

Her `modules/<alan>/` kendi iş kurallarına, use-case'lerine ve repository
arayüzlerine sahip olur. Modüller birbirlerinin tablolarına veya iç fonksiyonlarına
doğrudan erişmez; gereken iş akışları açık application service veya tanımlı
port/event sözleşmeleri üzerinden kurulur. API katmanı doğrulama ve HTTP
eşlemesinden, adapter'lar dış servis protokollerinden sorumludur. `bootstrap.py`
somut implementasyonları bağlar. Bağımlılık yönü dış katmanlardan içe doğrudur;
domain kuralları FastAPI, SQLite, GAS veya Anthropic SDK'sına bağımlı olmaz.

### Veri ve iş yürütme

- Başlangıçta tek bir SQLite veritabanı, WAL ve açık transaction sınırları
  kullanılabilir. Modüller tablolarının/repository'lerinin sahibi olur; başka
  modülün tablosuna doğrudan SQL yazılmaz. Dosya konumu ve bağlantı ayarları
  konfigürasyondan gelir, kaynak koda sabitlenmez.
- Şema sürümlenir. Üretim öncesinde mevcut örnek DB'leri migrate etmeye çalışmak
  yerine yeni şema sıfırdan kurulur ve gerekiyorsa açıkça tanımlanmış seed verisi
  yüklenir. Gerçek veri oluştuğunda tüm sonraki değişiklikler kontrollü migration
  ile yapılır.
- Kalıcı `work_item` kuyruğu; öncelik, durum, deneme sayısı, lease/timeout,
  idempotency anahtarı, iptal ve onay bekleme durumlarını saklar. Worker yeniden
  başladığında yarım işi güvenli biçimde sürdürebilir veya tekrar kuyruğa alabilir.
- Etkileşimli sohbet en yüksek öncelikte kalır. Ağır analiz ve periyodik
  kontroller kuyrukta sınırlı eşzamanlılıkla çalışır; scheduler zamanı ve kapasite
  politikasını deterministik uygular. Model plan önerebilir, ancak keyfi zamanda
  çalışma veya kaynak kotasını aşma yetkisi olmaz.
- İlk dağıtım tek Windows makinesinde API, scheduler ve worker'ı ayrı komut/
  süreçler olarak çalıştırabilecek şekilde tasarlanır. Düşük yükte süreçler aynı
  hostta kalır. Kuyruk veya SQLite çoklu yazma sınırına yaklaşınca repository/
  queue adapter'ı PostgreSQL ve harici kuyruğa taşımak için açık genişleme
  noktası olur; bugünden mikroservislere bölünmez.

### Ajan ve entegrasyon sınırları

Her araç kabiliyeti kayıtlı bir capability sözleşmesi taşır: ad, açıklama,
parametre şeması, yetki seviyesi, veri sınıfı, kota/zaman sınırı, yan etki
sınıfı ve doğrulama adımları. Model yalnızca bu kayıtlı araçları çağırabilir;
serbest Python/shell çalıştırma veya rastgele URL çağırma kabiliyeti verilmez.

Her veri kaynağı katalogda amaç, owner, sınıflandırma, izinli operasyonlar,
şema sürümü/alan anlamı, güncellik hedefi, satır sınırı ve maliyet bilgisiyle
tanımlanır. Ham tabloyu kalıcı katalog veya modele kopyalamak yerine iş için
gereken dar aralık okunur. Kaynak adapter'ı doğrulanmış sözleşmenin dışına
çıkamaz.

İç analiz kaydı ham düşünce zinciri değil; kısa plan, kanıt referansları,
varsayımlar, güven seviyesi, maliyet, sonuç ve takip durumudur. Ham posta gövdesi,
kimlik bilgisi, mesaj içeriği veya gereksiz kişisel veri loglanmaz. Üretilecek
Drive dosyası, e-posta gönderimi/paylaşımı ve deployment gibi dış etkili işlemler
belirlenmiş kullanıcı isteği veya operatör onayı kapısından geçer. İlgili kişi
listesi doğrulanana kadar otomatik bildirim alıcısı tahmin edilmez.

## HTTP API ve uygulama sözleşmeleri

Üretim öncesinde endpoint'ler yeni sözleşmeyle düzenlenebilir. Dışarıya açılan
sunucu API'si ilk yayından itibaren `/api/v1/` altında şemalı request/response,
ortak hata biçimi, request ID, sayfalama/sonuç sınırı ve açık auth kuralları
kullanır. Bu, mevcut yayımlanmamış endpoint'leri koruma yükümlülüğü değildir;
ilk canlı sürümden itibaren verilen sözleşmenin bilinçli sürümlenmesidir.

GAS action zarfı da Python client ve GAS birlikte güncellenerek netleştirilir:

```json
{
  "version": 1,
  "action": "sheets.procurement.latest",
  "requestId": "generated-id",
  "params": {}
}
```

Başarı ve hata yanıtları ayrı, tipli alanlar taşır; hata yanıtı başarı gibi
görünmez. Her action parametre doğrulaması, allowlist, erişim kontrolü, yanıt
boyutu/süre sınırı ve idempotency gereksinimini tanımlar. Python GAS adapter'ı
bu sözleşmeyi tek noktada uygular.

## GAS proje mimarisi

GAS tarafında yerel kaynak klasörleri organizasyon sağlar; güvenlik veya modül
izolasyonu sağlamaz. Bir Apps Script projesi tek `scriptId`, tek
`appsscript.json`, tek global çalışma zamanı, tek OAuth scope listesi ve tek Web
App deployment olarak kalır. Global fonksiyon/değişken adları çakışabilir.
Mevcut sabit Web App URL'sinin korunması için yayın sırasında var olan deployment
ID güncellenir; klasör bazında proje veya deployment açılmaz.

```text
gas_project/
  .clasp.json               # Tek scriptId ve tek src rootDir
  deploy.ps1                # Onaylı, sabit deployment ID'yi güncelleyen akış
  push.ps1                  # Yalnızca kaynak yükleyen akış
  src/
    appsscript.json         # Tek ortak scope listesi
    entrypoints/
      web_app.js            # Tek doPost / Web App girişi, clasp ile SERVER_JS
    platform/
      authentication.js
      response.js
      validation.js
    modules/
      sheets/               # Okuma, procurement, izleme
      drive/                # Arama ve sınırlandırılmış çıktı oluşturma
      gmail/                # Okuma ve onaylı yazma
      scheduler/            # Proje tetikleyicileri
  tests/
    unit/
    contract/
```

Bu ağaç uygulanmadan önce clasp'in `src/` altındaki iç içe dosyaları aynı Apps
Script projesine yüklemesi, var olan test harness'inin bunları ortak global
bağlamda çalıştırması doğrulanır. Klasör yükleme desteği güvenilir değilse aynı
modül sınırları `sheets_`, `drive_`, `gmail_` gibi dosya/fonksiyon önekleriyle
`src/` altında düz biçimde uygulanır. Kaynakları tek dosyaya yığmak veya her
modüle ayrı `.clasp.json` açmak çözüm değildir.

Tek gateway action'ı allowlist üzerinden yönlendirir. Yardımcı fonksiyonlar
modül öneki kullanır; action adı, request/response şeması ve hata kodları Node
contract testleriyle doğrulanır. Tüm GAS kaynakları aynı proje global scope'unu
taklit eden test bağlamında birlikte yüklenir; OAuth kapsam değişiklikleri
yalnızca ilgili ürün izni ve operatör onayıyla yapılır.

## Uygulama ve geçiş sırası

1. **Üretim öncesi envanter:** Çalışan servisleri, `.env` anahtar adlarını,
   GAS script/deployment ID'lerini ve mevcut örnek veritabanlarını kaydet. Secret
   değerlerini veya runtime verisini repoya alma. Gerçek veri olup olmadığını
   kullanıcıyla teyit et; bu plan örnek verinin yeniden üretilebilir olduğunu
   varsayar.
2. **Yeni iskelet:** Python `src` package, app bootstrap, API schema, module
   boundaries, repository/adapter protocols, test config ve Windows start
   komutlarını tek seferde kur. Eski modüller için forwarding shim veya
   compatibility export bırakma.
3. **Domain/data model:** Work item, source catalog, contact, approval, report,
   notification ve audit/evidence referanslarının minimal şemasını belirle.
   Migration v1 ve yalnızca anonim/sentetik seed verisi oluştur.
4. **Çekirdek çalışma yolu:** API'den iş kaydı oluşturma, policy ile planlama,
   durable queue, worker execution, doğrulama ve sonuç teslimini uçtan uca kur.
   Etkileşimli sohbet ve arka plan işleri ayrı öncelik/capacity sınıfları kullanır.
5. **Adapter'lar ve yetenekler:** Var olan GAS/Claude çağrılarını typed
   adapter sözleşmesine geçir. Önce read-only, sınırlı operasyonlar; sonra açık
   onay gerektiren yazma/oluşturma ve bildirim kabiliyetleri.
6. **GAS kaynak düzeni:** Tek script içinde tek modül kümesini taşı ve test et;
   aynı global scope, tek manifest, tek deployment ile tam uyum sağlandıktan sonra
   kalan dosyaları böl. GAS ve Python API sözleşmesini eşzamanlı güncelle.
7. **Temiz cut-over:** Geliştirme servislerini durdur, yalnızca gerekli
   konfigürasyon/secret'leri güvenli biçimde aktar, örnek DB'leri yeni migration
   ile yeniden oluştur ve yeni start komutunu kullan. Eski örnek şemaları/import
   yollarını sil; geriye dönük compatibility layer tutulmaz.
8. **Canlı öncesi kabul:** Yetki matrisini, dış etkili onayları, kuyrukta restart
   davranışını, kota/timeout/idempotency'yi, GAS contract'ını, log redaksiyonunu ve
   yedekten geri yüklemeyi test et. İlk production deploy ayrı operatör onayıdır;
   sabit GAS Web App URL'si korunur.

## Kabul ölçütleri

- Paket sınırları her domain'in verisini ve davranışını sahiplenir; API/worker
  yalnızca uygulama use-case'lerini çağırır, sağlayıcı ayrıntısını bilmez.
- Bir iş yeniden başlatma, timeout ve tekrar denemede çift yan etki üretmez;
  sohbet kapasitesi ağır analiz kuyruğuyla tüketilmez.
- Üretim öncesi örnek veriler yeni şemayla temiz kurulabilir; import/HTTP
  geriye dönük uyumluluğu hedeflenmez.
- GAS'ta tek script, tek global scope, tek manifest ve tek deployment vardır;
  yerel klasörler izin sınırı olarak kullanılmaz.
- Testler domain, repository, API, sağlayıcı sözleşmesi, kuyruk lifecycle'ı ve GAS
  ortak global scope'unu kapsar. Loglarda secret, ham mesaj veya gereksiz kişisel
  veri bulunmaz.
