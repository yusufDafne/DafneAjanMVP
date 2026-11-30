# Server ve Google Apps Script mimari planı

## Amaç ve kapsam

Bu belge hedef yapıyı ve güvenli taşıma sırasını tanımlar; mevcut dosyaları şimdi
taşımaz. Her taşıma adımı mevcut API sözleşmesini, veri erişim sınırlarını ve
dağıtım davranışını koruyarak ayrı ayrı test edilmelidir.

## Mevcut durum

- FastAPI uygulaması ve worker'ların oluşturulması `server/main.py` içinde
  birleşmiştir. Mevcut başlatma komutu `uvicorn main:app --app-dir .\server`
  olduğundan bu modül geriye uyumlu giriş noktası olarak kalmalıdır.
- Ajan, kişi/iletişim, posta, bakım, hatırlatma, izleme, kullanım ve geliştirme
  kayıtlarına ait kodlar `server/` kökünde yan yana durur. API rotaları, uygulama
  kurulumu ve bazı kalıcı store'lar aynı modüller arasında sıkı bağ oluşturur.
- GAS'ta `.clasp.json` tek `scriptId` ve `src/` kökünü gösterir; `src/appsscript.json`
  tek manifesttir. `core_gateway.gs` tek `doPost` ve action-handler tablosunu taşır.
  `deploy.ps1` aynı mevcut Web App deployment'ını günceller.
- `workspace/` veritabanları, raporlar ve planlar çalışma zamanı verisidir; kaynak
  kodu veya dağıtım paketi olarak Git'e eklenmemelidir.

## Python hedef yapısı

```text
server/
  main.py                    # Uvicorn için geriye uyumlu giriş noktası
  app.py                     # create_app, lifespan ve bağımlılıkların kurulumu
  api/
    dependencies.py          # Kimlik/yetki bağımlılıkları
    routers/                 # HTTP uçları; ince yönlendirme ve doğrulama
    schemas/                 # İstek/yanıt tipleri
  core/
    settings.py              # Ortam yapılandırması
    access.py                # Admin erişimi ve ortak güvenlik kuralları
    errors.py                # Ortak hata sözleşmeleri
  features/
    agent/                   # Sohbet akışı, kimlik ve konuşma belleği
    contacts/                # Kişi kaydı, çözümleme ve profiller
    development/             # Fikir kuyruğu, planlar ve gece değerlendirmesi
    mail/                    # Politika, şablon, posta servisi ve worker
    maintenance/              # Bakım durumu ve zamanlaması
    monitoring/               # Veri kalitesi ve izleme
    reminders/                # Hatırlatma servisi ve worker
    usage/                    # Kullanım ölçümleri
  integrations/
    gas/                      # GAS HTTP adapter'ı ve action sözleşmeleri
    gemini/                   # Model kataloğu ve model router
    clasp/                    # Onaylı yerel dağıtım adapter'ı
  static/                     # Web arayüzü ve görsel varlıklar
```

Her `features/<alan>/` paketi yalnızca gerçekten gereken `router.py`, `service.py`,
`repository.py` ve `worker.py` dosyalarını içermelidir; boş/şablon katmanlar
oluşturulmamalıdır. Bir alanın testleri aynı alanı izlemeli, API ve entegrasyon
testleri ayrıca ayrılmalıdır.

Bağımlılık yönü `api → feature service → domain/repository veya integration
protocol` olmalıdır. `app.py` somut adapter ve worker'ları bağlar. Domain kodu
FastAPI `Request` nesnesi, route modülleri veya global uygulama durumunu doğrudan
ithal etmemelidir. Worker'lar HTTP rotalarını çağırmak yerine aynı service
fonksiyonlarını kullanmalıdır. SQLite şeması ve geçiş sorumluluğu ilgili feature
repository'sinde kalmalıdır.

## Google Apps Script hedef yapısı ve çalışma zamanı sınırı

GAS klasörleri yalnızca yerel kaynak organizasyonudur; ayrı çalışma zamanı,
erişim sınırı veya OAuth kapsamı değildir. Proje tek `scriptId`, tek
`appsscript.json`, tek global Apps Script çalışma zamanı ve tek Web App
deployment'ı olarak kalır. Manifestteki `oauthScopes` proje genelindedir; bir
dosyayı veya klasörü ayırmak onun izinlerini daraltmaz. Global fonksiyon ve
değişken adları tüm `.gs` dosyalarında çakışabilir.

Planlanan yerel kaynak bölümleri:

```text
gas_project/
  .clasp.json              # Tek scriptId; rootDir ./src
  deploy.ps1               # Aynı deployment ID'sini günceller
  src/
    appsscript.json        # Tek ve ortak kapsam listesi
    gateway/               # Tek doPost ve action dispatch
    core/                  # Kimlik doğrulama, ortak doğrulama/yanıt
    sheets/                # Okuma, allowlist, procurement ve izleme
    drive/                 # Salt-okunur arama ve sınırlandırılmış çıktılar
    mail/                  # Gmail okuma ve onaylı gönderim action'ları
    scheduler/             # Yalnızca kullanılan ortak tetikleyici işleri
  tests/                   # Action/domain testleri
```

Taşıma başlamadan önce clasp'in `src/` altındaki iç içe dosyaları aynı Apps Script
projesine nasıl yüklediği doğrulanmalıdır. Araç klasör hiyerarşisini güvenilir
biçimde korumuyorsa dosyalar `src/` altında kalır ve `sheets_read.gs`,
`mail_send.gs` gibi ad önekleriyle gruplanır. Hangi yerel biçim seçilirse seçilsin,
ikinci `.clasp.json`, ikinci deployment veya klasör başına manifest/kapsam
oluşturulmaz.

`doPost` tek giriş kapısı olarak kalır. Yeni action önce doğrulanmış parametre,
yetki kapsamı, satır/yanıt boyutu sınırı ve hata sözleşmesiyle tanımlanır; sonra
dispatch tablosuna eklenir. Yardımcı global adları alan öneki kullanmalı ve
birbirinden bağımsız test dosyaları dahi aynı proje global kapsamını taklit eden
Node VM bağlamında birlikte yüklenerek isim çakışması açısından doğrulanmalıdır.
Dinamik veri kaynağı kaydı yeni Apps Script projesi veya ek OAuth scope anlamına
gelmez; mevcut sunucu kayıt defteri ve mevcut gateway'den geçen izinli bir çağrıdır.

## Aşamalı taşıma planı

1. **Sözleşmeleri sabitle:** Başlatma komutu, HTTP endpoint'leri, worker yaşam
   döngüsü, SQLite dosyaları/şemaları, GAS action isimleri ve `.clasp.json`
   deployment bağını kısa bir envanter ve regresyon testleriyle koru.
2. **Paket iskeleti:** `api`, `core`, `features` ve `integrations` için paketleri
   aç; mevcut kodu henüz taşımadan `main.py` girişini koru. Yeni modüller için
   bağımlılık yönü ve test yerleşimini uygula.
3. **API ve uygulama kurulumu:** Her feature router'ını birer birer `main.py`'den
   çıkar; `app.py` worker'ları/adapter'ları kurar, `main.py` eski import ve Uvicorn
   sözleşmesini geçici olarak dışa aktarır. Her adımda admin/public erişim testleri
   ve worker lifecycle testleri çalıştırılır.
4. **Feature kümeleri:** Önce düşük riskli store'lar, sonra kişiler/posta/planlama,
   ardından agent orchestration ve izleme taşınır. İçe aktarımları güncelle; testler
   ve arama artık eski modülü kullanmadığını kanıtlamadan uyumluluk katmanını kaldırma.
5. **GAS alanları:** Önce tek bir action kümesini yerel klasöre veya dosya
   öneklerine taşı; aynı global VM altında tüm GAS testlerini çalıştır. Manifest
   kapsamlarını yalnızca gerçek bir yeni API gerektiriyorsa, açık gerekçe ve
   operatör onayıyla değiştir.
6. **Kapatma ve yayın:** Tam Python/GAS testlerinden, `clasp status` ve diff
   incelemesinden sonra eski uyumluluk sarmalayıcılarını kaldır. Canlıya çıkış
   ayrı bir operatör onayıdır; mevcut deployment ID'si ve URL'si korunur.

## Değişiklik kabul ölçütleri

- Mevcut Uvicorn komutu, public/admin erişim ayrımı, posta/hatırlatma worker'ları
  ve API yanıtları değişmeden çalışır.
- Her feature kendi veri erişimini ve testlerini sahiplenir; route'lar veritabanı
  veya GAS ayrıntılarını doğrudan yönetmez.
- GAS'ta tek script, tek manifest, tek izin kapsamı ve tek gateway/deployment
  vardır; yerel dosya ayrımı yanlışlıkla güvenlik sınırı olarak sunulmaz.
- `workspace/` runtime verisi commit'e girmez. Her taşımada önce ilgili dar testler,
  sonra tam Python ve Node test takımları geçer.
