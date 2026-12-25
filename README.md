# Kurumsal Hibrit AI Ajan MVP

Bu proje FastAPI, Anthropic Claude API, Google Gemini API, MCP ve Google Apps Script üzerinden Google Workspace erişimi sağlar. Herhangi bir sağlayıcıda seçili ve yapılandırılmış model varsa sohbet kullanılabilir. Claude etkin olduğunda basit ve düşük riskli isteklerde Gemini önceliği açıksa Gemini kullanılır; diğer isteklerde etkin Claude Haiku/Sonnet modelleri kullanılır. Claude modelleri kapalıysa seçili Gemini modelleri, Gemini önceliği kapalı olsa da tüm sohbet isteklerini karşılar. Gemini daha zayıf model olarak normalde basit isteklerle sınırlıdır. Claude model seçimi ve Gemini model seçimi yönetici panelinden yapılır; her iki sağlayıcı aynı anda etkin olabilir. AI token kullanımı ve sağlayıcı bazındaki çağrılar yerel yönetici panelinde izlenir. Kullanıcının açıkça istediği e-postalar yalnızca kişi defterinde doğrulanmış `@dafneconstruction.com` alıcılarına doğrudan gönderilir; token veya ek onay istenmez. Kritik sistem ve izinli tablolardaki veri kalitesi bildirimleri yalnızca kişi defterindeki Yusuf Akçakaya'ya otomatik gönderilebilir.

## 1) Python ortamı

Windows PowerShell:

```powershell
cd .\kurumsal-ajan-mvp
py -m venv venv
.\venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
Copy-Item .env.example .env
```

`.env` dosyasındaki `ANTHROPIC_API_KEY` alanına Anthropic Console'dan oluşturduğunuz
anahtarı ekleyin. `ANTHROPIC_HAIKU_MODEL` ve `ANTHROPIC_SONNET_MODEL` boş
bırakılırsa Nora, allowlist içindeki erişilebilir etkin modeller arasından her
aile için bir model seçer. Gerçek anahtarı sohbete, kaynak koda veya loglara
koymayın.

`ANTHROPIC_ALLOWED_MODEL_IDS`, yönetici panelinde listelenmesine ve Nora'nın
kullanmasına izin verilen Haiku/Sonnet model ID'lerini virgülle ayırarak
belirtir. `.env.example` içindeki örnek listeyi ihtiyacınıza göre düzenleyin.
Allowlist boşsa hiçbir Claude modeli listelenmez; Gemini etkin modelleri varsa
sohbet Gemini üzerinden devam edebilir.

Gemini'yi kullanmak isterseniz Google AI Studio'dan aldığınız anahtarı
`.env` içindeki `GEMINI_API_KEY` alanına ekleyin. `GEMINI_ALLOWED_MODEL_IDS`,
virgülle ayrılmış Gemini model ID allowlist'idir; örnek dosyada Gemini 4
Hydrogen, Gemini 3.8 Flash, Gemini 3.6 Flash, Gemini 3.5 Flash Lite ve Gemini
3.1 Flash Lite tanımlıdır. Yönetici panelinde kullanılacak Gemini modelleri
ayrı ayrı checkbox ile seçilir; seçim uygulama
veritabanındaki ayarlarda saklanır. Allowlist
boşsa Gemini modeli listelenmez. Anahtar
yönetici panelinden girilmiyor ve tarayıcıya gönderilmiyor; panel yalnızca
anahtarın yapılandırılıp yapılandırılmadığını gösterir. **AI sağlayıcıları ve
modeller** kartından Haiku ve Sonnet modellerini ayrı ayrı açıp kapatabilir,
birden fazla Gemini modeli seçebilir ve Claude etkin olduğunda Gemini'nin basit
isteklerde öncelikli olmasını belirleyebilirsiniz. Claude etkin olduğunda Gemini
basit/düşük riskli isteklerde kullanılır; seçili modeller sırayla denenir ve
API hatası veya model erişilemezliği halinde bir sonrakine geçilir. Seçili
Gemini modellerinin tümü kullanılamazsa istek Claude'a yönlendirilir. Claude
kapalıysa seçili Gemini modelleri, Gemini basit istek önceliği kapalı olsa da
tüm karmaşıklıklarda kullanılır; modellerin tümü başarısız olursa sohbet yanıt
üretemez. Gemini araç gerektiren bir yanıt üretirse araç çağrısı
çalıştırılmadan Claude'a yükseltilir; bu nedenle Claude kapalıyken araç gerektiren
işlemler çalıştırılamaz. Sohbet API'si yalnızca her iki sağlayıcıda da etkin model
yoksa `503` döndürür.

API anahtarını ve Haiku model çağrısını konsoldan doğrulamak için proje kökünde:

```powershell
.\venv\Scripts\python.exe .\scripts\test_claude_api.py
```

Komut tek bir kısa test isteği gönderir; seçilen modeli ve Anthropic yanıtındaki
input/output/toplam token sayılarını gösterir. Gerçek kullanım sayıları mevcut
`workspace\nora.sqlite3` veritabanına kaydedilir ve yönetici panelinde son 24
saat ile model bazında görüntülenir. Test betiği isteği Haiku ile gönderir; API
anahtarına erişilebilir etkin Haiku modeli yoksa Sonnet'e düşmeden hata verir.
Bu yerel sayaç bakiye/fatura tutarı değildir; ücretlendirme için Anthropic
Console'u kullanın.

## 2) Yerel sunucu ve arka plan işleri

Normal kullanım komutları proje kök dizininden çalıştırılır. Görevler henüz
kurulmadıysa aşağıdaki komutu bir kez çalıştırın:

```powershell
.\server\install_startup_task.ps1
```

`start_agent.ps1` ve `stop_agent.ps1` Windows Görev Zamanlayıcısı görevlerini
yönetir. İkisini birlikte başlatmak için:

```powershell
.\server\start_agent.ps1
```

İkisini birlikte durdurmak için:

```powershell
.\server\stop_agent.ps1
```

Yalnızca API'yi başlatmak veya durdurmak için:

```powershell
.\server\start_agent.ps1 -Component api
```

```powershell
.\server\stop_agent.ps1 -Component api
```

Yalnızca worker'ı başlatmak veya durdurmak için:

```powershell
.\server\start_agent.ps1 -Component worker
```

```powershell
.\server\stop_agent.ps1 -Component worker
```

Betikler görevlerin durumunu kontrol edip başlatma/durdurma sonucunu doğrular.
Görevleri **Task Scheduler > Task Scheduler Library** altında
`KurumsalAjanFastAPI` ve `KurumsalAjanWorker` adlarıyla izleyebilirsiniz.
Komutları elle çalışan bir `uvicorn` veya `nora.worker` konsol süreciyle
karıştırmayın; elle başlatılan süreçleri durdurmak için o konsolda `Ctrl+C`
kullanın. Worker'ı durdurmak kuyruk işlerini silmez; işleme yeniden başlayana
kadar bekler.

Elle başlatma/arıza ayıklama gerektiğinde aşağıdaki komut yalnızca FastAPI
sunucusunu çalıştırır; `nora.worker`'ı başlatmaz ve konsol penceresini açık
tutmanız gerekir:

```powershell
.\venv\Scripts\python.exe -m uvicorn nora.api.app:app --app-dir .\server\src --host 0.0.0.0 --port 7000
```

Komut proje kök dizininde çalıştırılır; `pip install -r requirements.txt` paketi
editable olarak kurar. `0.0.0.0` sunucuyu tüm ağ arayüzlerinde
dinletir; ofis ağındaki cihazlar `http://<sunucu-lan-ip>:7000` adresinden
bağlanabilir. Yönetici paneli yalnızca statik `192.168.1.54` IP adresinden
görüntülenir; yönetici cihazında `http://192.168.1.54:7000` adresini kullanın.
`localhost`/`127.0.0.1` yönetici kimliği sayılmaz. Diğer cihazlar sohbet panelini
kullanır; sistem durumu, metrikler, planlanmış posta taslakları ve yönetim API'leri
sunucu tarafında da bu IP ile korunur. İstemcinin gönderdiği
`X-Forwarded-For` başlığına güvenilmez.

Uygulama endpoint'leri `/api/v1/` altında sürümlenir; her yanıt `X-Request-ID`
başlığı taşır. HTTP exception ve doğrulama hataları `error.code`,
`error.message` ve `requestId` alanlı ortak bir zarf kullanır. Bakım modundaki
sohbet `503` yanıtı kullanıcı arayüzü için ayrı, açık bakım durum formatıdır.
Eski, sürümsüz API yolları korunmaz.

Windows Güvenlik Duvarı'nda yalnızca özel ağ ve yerel alt ağ için TCP 7000 izni
gerekiyorsa, önce `Get-NetConnectionProfile` ile ağ türünü kontrol edin. Güvenilir
Dafne ofis ağı `Public` görünüyorsa yalnızca o güvenilir ağdayken Windows
Ayarları'ndan ağ profilini `Private` yapın (veya yönetici PowerShell'inde Wi-Fi
arayüzü için `Set-NetConnectionProfile -InterfaceAlias "Wi-Fi" -NetworkCategory Private`
çalıştırın). Bilinmeyen/kamusal bir ağın profilini `Private` yapmayın. Ardından
sunucu bilgisayarında yönetici PowerShell'iyle kuralı bir kez ekleyin:

```powershell
New-NetFirewallRule -DisplayName "KurumsalAjan-LAN-7000" -Direction Inbound -Action Allow -Protocol TCP -LocalPort 7000 -Profile Private -RemoteAddress LocalSubnet
```

Router üzerinden port yönlendirmesi yapmayın; servis yalnızca yerel ağda
kullanılmalıdır.

Sohbet oturumu, tarayıcının sakladığı `session_id` ile ayrılır. Ajan, yalnızca
"bunu gönder", "önceki yanıt" veya "kaç para?" gibi önceki mesaja atıf yapan
takip isteklerinde son iki konuşma turunu en fazla 5.000 karakterle etkin AI sağlayıcısına
aktarır; bağımsız isteklerde geçmiş gönderilmez. Basit, araçsız istekler Gemini
etkinse Gemini'ye; diğer istekler Claude'a yönlendirilir. Yerel geçmiş
`workspace\nora.sqlite3` içinde tutulur, 30 günden eski kayıtlar
temizlenir ve son 10 tur dışındaki kayıtlar oturum başına silinir. Bu dosya Git'e
eklenmez.

IP anahtarlı mini hafıza, aynı ağ IP'sinden gelen sohbetleri hatırlama/önceki işlem
isteklerinde bağlamlandırır. Kayıtlar en fazla 30 gün tutulur, IP başına en fazla son
altı tur ve toplamda 3.000 karakterlik bağlam bütçesiyle sınırlandırılır. IP yalnızca
kararlı bir tablo anahtarı olarak hashlenmiş biçimde saklanır. Mesaj metni IP hafızasına
kayıtlıdır; `.env`, iç dizin, repo/dosya adı veya gizli trace normal kullanıcılara
dökülmez. Gelecekte kullanıcı adı kimliği eklendiğinde aynı IP hafızasıyla devam
edebilir.

Uygulama durumu ve kalıcı iş kuyruğu `workspace\nora.sqlite3` içinde tutulur.
Üretimdeki bütün modüller aynı yapılandırılmış SQLite dosyasını (`NORA_DATABASE_PATH`,
varsayılan `workspace\nora.sqlite3`) kullanır; modül başına ayrı DB oluşturulmaz.
Eski modül-özel DB'ler 2026-11-30'da uzlaştırılıp kaldırıldı.
Hatırlatmalar vade zamanına kadar Python reminder worker'ında bekler; GAS trigger'ı
veya periyodik GAS polling'i kullanılmaz. Yönetici geliştirme incelemesi işleri
`/api/v1` altındaki iş kuyruğu API'sinden kaydedilir ve aynı ayrı worker sürecinde
yürütülür. Normal kullanımda `start_agent.ps1` worker'ı da başlatır; aşağıdaki
komut yalnızca ön planda ayrı test/arıza ayıklama içindir:

```powershell
.\venv\Scripts\python.exe -m nora.worker
```

Worker yeniden başlatıldığında kuyruktaki işler saklı kalır; lease'i zaman aşımına
uğrayan işler tekrar denenir. Hatırlatma kuyruğu API ve worker arasında SQLite
üzerinden paylaşılır; worker yeni kayıtları kısa aralıkta görür. Hatırlatma
e-postası vadesinde GAS üzerinden gönderilir. Bilgisayar/sunucu kapalıysa kayıt
kalır ve sunucu açılınca gecikmiş görev gönderilmeye çalışılır.

Yönetici geliştirme incelemesini `POST /api/v1/admin/work-items/development-review`
ile kuyruğa ekleyebilir; durum, iptal ve onay uçları aynı `/api/v1/admin/work-items`
alanındadır. Bu API de diğer yönetim API'leri gibi yalnızca admin kaynak IP'sine
açıktır.

Yönetici panelindeki **Kaynak şablonlarını keşfet > Keşfi başlat** düğmesi,
`POST /api/v1/sheet-discovery/run` uç noktası veya admin sohbetindeki açık
indeksleme talimatı, kayıtlı Spreadsheet'lerin sekme
başlıklarını kuyruğa ekleyebilir. Yanıttaki `jobId` ile
`GET /api/v1/admin/work-items/{jobId}` iş durumu ve tamamlanınca indeksleme
sonucunu verir. Ayrı `nora.worker` süreci işi yürütür; CMD penceresinde her kaynak
ve sekmenin ilerlemesi, GAS kota bekleme/yeniden başlama zamanı ve toplam istek
sayısı loglanır. Worker kapalıysa iş SQLite kuyruğunda bekler. Bu keşif salt
okuma yapar: kaynak Sheet'leri değiştirmez ve rapor üretmez. Profil/kolon
İstatistikler yerel indekse yazılır; AI notu seçildiyse Claude'a yalnızca
kaynak/sekme metadata'sı ve toplu profil bilgisi gönderilir, ham hücre değerleri
gönderilmez. AI incelemesi kapalıysa keşif için Claude çağrısı yapılmaz.

Gönderim sırasındaki bağlantı kesintisinde e-postanın ulaşıp ulaşmadığı bilinmeyebilir. Yinelenen gönderimi önlemek için bu görev `NEEDS_REVIEW` durumuna alınır ve otomatik tekrar edilmez. GAS'ın açıkça kota/geçici hata döndürdüğü durumlarda en fazla üç gecikmeli tekrar yapılır. `GET /api/v1/status` yerel scheduler durum sayılarını gösterir.

Gelen e-posta işlenirken coroutine iptal edilir veya beklenmeyen bir hata oluşursa
`finally` bloğu mesajı terminal bir iş durumuna taşır; güvenli yeniden deneme
gerekiyorsa 5 dakika sonrasına planlar. Süreç aniden kapanıp `finally`
çalışamazsa, sonraki worker başlangıcında 15 dakikadan eski `PROCESSING`
kayıtları kurtarılır. Gönderim `SENDING` aşamasındaysa yinelenen yanıt riskine
karşı `NEEDS_REVIEW` yapılır; gönderim tamamlandıysa `REPLIED` olarak kapatılır.

API'yi ve ayrı kalıcı iş worker'ını Windows kullanıcısı oturum açtığında otomatik
başlatmak ve hata sonrası üç kez yeniden denetmek için (isteğe bağlı) PowerShell'de
bir kez çalıştırın:

```powershell
.\server\install_startup_task.ps1
```

Görev etkileşimli kullanıcı oturumu açıkken çalışır; makine kapalıyken veya kullanıcı oturumu kapalıyken vaktinde e-posta gönderemez.

### Bakım modu ve planlı bakım

Yönetici panelindeki **Bakım modu** kartından hizmeti anında kapatabilir, bakım
mesajını belirleyebilir veya başlangıç/bitiş zamanı olan bir bakım penceresi
planlayabilirsiniz. Durum SQLite'ta saklandığından sunucu yeniden başlatılsa da
korunur. Normal kullanıcılar bakım sırasında sohbet yanıtı olarak bakım mesajını
alır; yönetici cihazı (`192.168.1.54`) sohbeti ve yönetim panelini kullanmaya
devam edebilir. Planlı pencereler başlamadan önce iptal edilebilir.

Admin kartında bakım modundan ayrı **Keşif modu** ve **Fikir modu** anahtarları
bulunur. Keşif modu kayıtlı Sheet kaynaklarını mevcut verileriyle değerlendirir;
Fikir modu açık geliştirme fikirlerini inceler ve sınırlı plan önerileri üretir.
**İncelemeler ve Öneri Planları** kartındaki **Şimdi fikir üret** düğmesi,
gün içi saatten ve bakım durumundan bağımsız olarak yönetici isteğiyle yeni bir
fikir değerlendirmesi kuyruğa ekler. Kart en son işin kuyruk/çalışıyor/başarılı/
başarısız durumunu sunucudaki kalıcı iş kaydından gösterir; sayfa yenilense de
durum izlenir ve aktif iş varken ikinci bir iş kuyruğa alınmaz. İş başarısız
olduğunda karttan yeniden tetiklenebilir.
İki otomatik mod yalnızca mesai dışında doğal olarak, veya çalışma saatinde açık
bakım/planlı bakım bağlamında ilgili elle anahtar kullanılarak çalışabilir.
Bakım kapatıldığında çalışma saatindeki elle modlar kapanır; gerçekten 19:00–07:00
mesai dışı aralığında ise doğal keşif ve fikir çalışma davranışı devam eder.
Mesai dışı zincirde önce keşif döngüsü tamamlanır, sonra fikir işlemleri başlar.

`GET /api/v1/maintenance/status` herkese yalnızca etkinlik ve mesajı verir; bakım
ayarları, inceleme ve plan geçmişi yönetici IP'siyle sınırlandırılmıştır.
Yönetici panelindeki **İncelemeler ve Öneri Planları** görünümü kaynakları tek
listede birleştirir; `GET /api/v1/review-plan-feed` aynı salt-okunur veriyi sunar:

- `workspace\agentic_reviews\`: fikirlerin tek kayıt kaynağıdır. Her fikir için
  `YYYY-MM-DD-NN-review.md` adı kullanılır; `NN` o gün üretilen fikirler için
  `00`'dan başlayıp artar. Fikir, değerlendirme ve durum aynı Markdown
  dosyasında tutulur; bu kayıtlar SQLite'a yazılmaz.
- `workspace\agentic_plans\`: gece değerlendirmesi veya e-posta/yetenek açığı
  akışlarından çıkan, insan incelemesi bekleyen plan önerileri.
- Proje kökündeki `AgentPlans\`: Sheet keşfinin ürettiği veri/şema bulgusu planları.
  Bekleyen dosyalar ile `UygulananPlanlar.md` doğrulanmış geçmişi gösterilir.

Öneriler kendiliğinden uygulanmaz. Gece worker'ı kaynak kodu harici modele
göndermez, komut çalıştırmaz veya commit/push/deploy yapmaz.
`workspace\escalations\` GAS köprüsünün oluşturduğu ticket'lar ve admin API
listesi için kullanılır; bu dizinler boş olsalar da uygulama tarafından kullanılır.

Yönetici sistem paneli son kullanan IP'leri, en sık sohbet eden IP'leri ve IP
başına girdi/çıktı karakter sayılarını gösterir; mesaj metni tutulmaz. Claude
yanıtının bildirdiği input/output token kullanımı yerel veritabanında kaydedilir.
Sistem ve IP bazlı model tokenları son 24 saat içindir;
sohbet sayısı/karakter toplamları IP başına birikimli tutulur. IP ve bu özetler
yalnızca admin API'sinde görünür ve `workspace\nora.sqlite3` Git dışıdır.
IP başına gerçek AI token eşlemesi yalnızca yeni çağrılarda yapılır; önceden
kaydedilmiş model çağrılarında IP bilgisi bulunmadığından bunlar yalnızca sistem
toplamına dahildir.

Operasyon ve audit kayıtlarının tek kaynağı ortak SQLite veritabanındaki
`operation_events` tablosudur. Nora, GAS/AI çağrılarını, sohbet ve araç
adımlarını, gece/arka plan işlerini ve posta işleme durumlarını bu günlüğe
yazar. Eski `workspace/audit_logs.jsonl` dosyasındaki son 90 güne ait uygun
olaylar ilk açılışta güvenli metadata olarak idempotent biçimde içe aktarılır;
dosya değiştirilmez ve yeni olaylar artık bu JSONL dosyasına yazılmaz.
Kayıtlar istek/yanıt gövdelerini, promptları, e-posta içeriğini veya ham servis
hata mesajlarını içermez; 90 günlük saklama ve 200.000 olay sınırı uygulanır.
Yönetici, olay geçmişi, hata özeti, worker heartbeat'i ve takılmış e-posta
sayısını `GET /api/v1/admin/operations` üzerinden inceleyebilir.
Olaylar mod, iş kimliği, bileşen, işlem, tarih, sağlayıcı/model, deneme numarası,
tekrar kararı ve bildirim sonucuna göre filtrelenebilir. Geçmiş gece
kayıtları yalnızca güvenli metadata özetleri ve kararlı kaynak anahtarıyla
bir kez `legacy_unknown` moduna aktarılır; ham rapor içeriği taşınmaz.
Komuta Merkezi, sistem özetinin hemen altında son 24 saat AI kullanımını ve
token kullanımı kaydedilmiş son 50 AI API çağrısını gösterir. Çağrı listesi
tam genişlikte her çağrı için saat/tarih, model ve girdi/çıktı/toplam token
sayılarını gösterir; sayfa yenilenmeden beş saniyede bir güncellenir. Prompt ve
yanıt içeriği listede saklanmaz. Sistem işlem günlüğü ayrı bir kartta son 100
hareket olarak gösterilir ve beş saniyede bir yenilenir. Gelen posta kartındaki
kuyruk özeti de aynı aralıkta güncellenir; gelen talepler listesinin kendi
scroll alanı vardır. Posta adımları ayrıca API sunucusunun CMD penceresine
güvenli özetlerle yazılır. İşleme hatası alan iletiler sırayı bloke etmez ve
beş dakika sonra yeniden denenir; gövde, konu ve alıcı adresleri operasyon
günlüğüne eklenmez.
Yavaş `sheets.metadata` çağrıları için Python istemcisinin yanıt bekleme süresi
180 saniyedir (bağlantı kurma sınırı 10 saniye); diğer GAS çağrılarında 60 saniye
uygulanır. Bu süreler yalnızca istemci beklemesini değiştirir, GAS limitlerini değil.

## 3) GAS

Google Apps Script dosyalarını `gas_project/src` klasöründen ilgili Apps Script projesine `clasp push` ile yükleyin.

Kullanıcı açıkça istediğinde Nora, mevcut Drive dosyalarına dokunmadan, sabit bir çıktı klasöründe yeni Google Sheets veya Docs oluşturabilir. Tek seferlik raporlar statik; yeniden hesaplanabilir/çok aşamalı raporlar formüllü olabilir, açık formül isteği formüllü mod kullanır. Formüller aynı sekmedeki izinli fonksiyonlarla sınırlıdır. Paylaşım varsayılan olarak kapalıdır; açık paylaşım isteği yalnızca kişi defterinde doğrulanan kurum içi kişiye verilir (Sheet düzenleyici, Docs görüntüleyici) ve Drive bildirimi gönderebilir. GAS kaynaklarını yalnızca yüklemek için `gas_project\push.ps1`, mevcut Web App deployment'ını güncellemek için `gas_project\deploy.ps1` kullanın. Nora'nın etkin GAS adresi `/exec` deployment'ıdır. Yetkilendirme için deployment sahibi Google hesabıyla `gas_project` içinde `clasp run authorizeNoraCapabilities` çalıştırılabilir. Yetkilendirme işlevi klasörü hazırlar, geçici deneme dosyalarını çöpe taşır; Web App'e açık bir action değildir.

### Windows'ta stabil Web App dağıtımı

`gas_project\push.ps1`, `.clasp.json` içindeki script ID'yi doğrulayıp yalnızca `clasp push` çalıştırır. `gas_project\deploy.ps1`, kaynakları push ettikten sonra mevcut Web App deployment ID'sini günceller. Stabil Web App adresi:
`https://script.google.com/macros/s/AKfycbwSc02bt3jR7Ta2P_jTbYIxNqsHMKHMScr4krmeush291EKUVyyup2wUrA4aVSb5gGmtw/exec`

Windows sunucusunda Node.js ve clasp kurulu, ilgili Google hesabı için `clasp login` tamamlanmış olmalıdır. PowerShell betiği sunucudan `powershell.exe -NoProfile -ExecutionPolicy Bypass -File ...` ile çağrılır; makinenin genel execution policy ayarı değiştirilmez.

Bu cihazdaki clasp oturumu yaklaşık her 24 saatte bir yenilenmelidir. Süre dolduğunda `clasp login` komutunu çalıştırıp tarayıcıda doğru Google hesabıyla tekrar oturum açın, ardından başarısız kalan clasp işlemini yeniden deneyin.

Sunucunun `/api/v1/clasp/deploy` uç noktasını açmak için `.env` içine güçlü ve benzersiz bir `CLASP_DEPLOY_TOKEN` ekleyin. Uç nokta token ve açık operatör onayı gerektirir:

```powershell
$token = Read-Host "CLASP_DEPLOY_TOKEN"
Invoke-RestMethod -Uri "http://192.168.1.54:7000/api/v1/clasp/deploy" `
  -Method Post `
  -Headers @{ "X-Clasp-Deploy-Token" = $token } `
  -ContentType "application/json" `
  -Body '{"approved":true}'
```

Betik `gas_project\deploy.ps1` konumundan doğrudan da çalıştırılabilir. Sunucu Windows dışında çalışıyorsa bu PowerShell uç noktası kullanılabilir olmaz.

## Güvenlik

- Mevcut Sheets, Drive ve Gmail içeriği değiştirilemez; yeni analiz çıktıları yalnızca sabit Nora klasöründe oluşturulur.
- E-posta gönderimi yalnızca kişi defterinde doğrulanmış `@dafneconstruction.com` alıcılarına açıktır. Kullanıcının açık gönderim isteği tamamlandığında e-posta doğrudan gönderilir; token veya ikinci onay aranmaz. CC, BCC ve ek desteklenmez. Kurum dışı alıcılara otomatik gönderim yapılmaz.
- Gelen posta doğrulamasında Nora'nın yapılandırılmış birincil Gmail adresi, GAS oturum/alias sorguları boş veya erişilemez olsa da kendi adresi olarak tanınır. Böylece tek alıcısı Nora olan kurum içi iletiler, geçmiş thread bilgisi alınamasa bile gönderene yanıtlanabilir; harici alıcı veya doğrulanamayan grup thread'i otomatik yanıta dahil edilmez.
- Gelen e-posta worker'ı yerel sunucu çalışırken 24 saat boyunca her kontrolden sonra 0-23 dakika aralığında rastgele bekleyerek en fazla 10 okunmamış ileti metadata'sını kontrol eder; sıfır dakikalık seçimde yoğun döngüyü önlemek için 30 saniyelik alt sınır uygulanır. Tarama 24/7 sürer ancak talepler yalnızca her gün sunucu yerel saatine göre 08:30–19:00 arasında ve bakım modu kapalıyken işlenir; admin panelindeki elle kontrol da mesai/bakım kuralını atlamaz. Kurum içi e-posta gövdeleri (en fazla 6.000 karakter) SQLite'ta tutulur ve 90 gün sonra otomatik silinir; gövdeler veya thread geçmişi audit/log ya da agentic planlara kopyalanmaz. Yanıt modeli yalnızca kuyruktaki iletiye ait `threadId` ile en fazla 8 önceki iletiyi, toplam 12.000 bağlam karakteri sınırında alır; güncel ileti geçmiş listesinde yinelenmez ve geçmiş boş/erişilemezse güncel iletiyle devam edilir. Yanıt aynı Gmail dizisinde mevcut göndericiye gider. “Tümünü yanıtla” yalnızca thread ve orijinal To/Cc başlıklarındaki tüm alıcılar kurum içi/izinliyse, Nora'nın adresleri çıkarıldıktan sonra otomatik kullanılır; harici veya doğrulanamayan katılımcı varsa otomatik gönderim yapılmaz ve istek incelemeye bırakılır. Kurum içi talepler mevcut sohbet araçlarıyla normal kullanıcı yetkilerinde işlenir; kayıtlı Sheet'ler salt-okunur allowlist üzerinden Yusuf dahil sohbet kullanıcılarınca sorgulanabilir; yetenek/yetki açığı varsa sınırlı bir plan `workspace\\agentic_plans\\` içine kaydedilir ve kullanıcıya işin tamamlanmadığı bildirilir. Kurum dışı e-postalar mevcut admin inceleme/onay akışında kalır; onların gövdesi saklanmaz ve sohbet araçları çalıştırılmaz. Admin paneli talep durumunu, işleme başlangıcını, tamamlanma zamanını ve sonucu gösterir. Her turda en fazla üç kurum içi ve üç kurum dışı ileti işlenir.
- Admin panelindeki **Gelen posta kontrolü ve inceleme** alanı üstte yer alır. İnceleme bekleyen kurum içi iletiler admin tarafından görüntülenebilir; uygun durumda göndericiye doğrudan yanıtlanabilir veya ileti yoksayılabilir. Güvenlik açısından doğrulanamayan alıcılar otomatik yanıta dahil edilmez. Sistem özeti ve kompakt bakım kontrolü posta kartının altında yan yana gösterilir.
- Kritik sistem uyarıları, `directives\ESCALATION_PROTOCOL.md` içindeki tetikleyicilerde yalnızca kişi defterindeki Yusuf Akçakaya'ya otomatik gönderilir; mesajda kullanıcı içeriği veya ham hata logları bulunmaz.
- Veri kalitesi bildirimi kişi defterindeki doğrulanmış unvan, birim ve çalışma alanlarıyla yönlendirilebilir; eşleşme yoksa daha genel yönetici bildirimi kullanılır. Satır/hücre içeriği otomatik e-postaya eklenmez.
- Mesai dışı keşif/fikir davranışı varsayılan olarak 19:00–07:00 aralığında çalışır. Keşif mevcut kaynakları değerlendirdikten sonra fikir incelemesi başlar; öneriler Yusuf'u bilgilendirebilir, ancak kendi kendine kod değiştirmez, commit/push veya GAS dağıtımı yapmaz.
- Yönetici, panelden kalıcı manuel bakım modu açabilir veya başlangıç/bitiş zamanlı bakım planlayabilir. Bakımda normal sohbet istekleri mesaj içeren `503` yanıtı alır; yönetici erişimi korunur. Durum/pencere kayıtları `workspace\nora.sqlite3` içinde tutulur.
- Yönetici panelindeki **Şimdi fikir üret** en son önbelleğe alınmış Sheet/Drive keşiflerinin güvenli kategori ve toplu metrik özetini kullanarak tek bir yapılandırılmış fikir üretir; ham hücre içeriği, dosya adı ve kaynak kimliği modele gönderilmez. Model çıktısı doğrulanmış JSON şemasıyla kontrol edilir. Fikir, seçilen gerçek model kimliğiyle tekil Markdown dosyasına kaydedilir; aynı gün sonraki fikirler sıra numarasını artırır. Gece worker'ı açık fikirleri değerlendirir ve sonucu ilgili fikir dosyasına yazar; dosyalarda fikir ve durum tek kaynak olarak kalır. Planlar admin panelinde ayrıca gösterilir; değerlendirme veya plan önerisi uygulama onayı değildir. Kaynak kodu modele gönderilmez ve otomatik kod değişikliği yapılmaz.
- Ajanın değiştirilebilir adı ve varsayılan diyalog profili `workspace\agent_profile.json` içindedir. E-posta şablonu Nora'nın sakin ve açık üslubuna uygun, sade yeşil tonlu bir kart ve PNG/CID avatar kullanır. Gövde içindeki `**kalın metin**` HTML e-postada güvenli `<b>` biçimlendirmesine dönüştürülür; düz metin alternatifinde yıldızlar gösterilmez.
- Alıcılar `workspace\nora.sqlite3` yerel kişi defterinde tutulur. Başlangıç kaydı `Yusuf Akçakaya` olarak eklenir; kişi adı veya e-posta adresi defterde doğrulanmadan gönderim yapılmaz. Kayıt bulunmazsa adres tahmin edilmez; aynı ada birden fazla kişi eşleşirse kullanıcıdan numaralı seçim istenir.
- Yönetici panelindeki **Nora'yı Besle** alanı kalıcı plan ataması, geliştirme fikri, Sheet kaydı, analiz yeteneği yönetimi ve toplu kurum içi kişi ekleme sağlar. Planlar yalnızca yönetici sohbetlerine bağlam olarak eklenir; kendiliğinden kod değiştirme veya dağıtım başlatmaz. Sheet kaydı için tam Spreadsheet ID ve açıklama yeterlidir; isteğe bağlı iş birimi ve dosya sahibi bilgisi de saklanabilir. GAS Web App'i dağıtan Google hesabı yalnızca o ID'yi açıp erişimi, dosya adını ve sekme metadata'sını doğrular; içerik kayıt sırasında okunmaz. Aktif kaynaklar sohbet analizlerinde salt okunur kullanılabilir. Kayıtlar `workspace\nora.sqlite3` içinde tutulur.
- Ajanın beyni genişletilebilir: etkin analiz playbook'ları her oturumda SQLite'tan yüklenir. Ajan tekrar kullanılabilir yeni yöntemleri `record_agent_capability` ile önerir; admin panelinde incelenip etkinleştirilebilir/devre dışı bırakılabilir. Yeni çalıştırılabilir araç kodu hâlâ kontrollü kod değişikliği, test ve gerekirse dağıtım gerektirir. Başlangıç playbook'ları genel tablo analizi ve kayıtlı Puantaj kaynaklarının test/mesai incelemesidir.
- Satın alma `Data_Proc` sorgularında “dün” gibi göreli tarihler sunucunun yerel tarihine göre kesin güne çevrilir; tarihli sorguda `procurement_get_latest` yerine ilgili tarih sütunu eşleştirilir. `ENVANTER` alınan ürünü, Y sütunu varsayılan ödeme tutarı olan `ÖDENECEK TUTAR`ı ifade eder. E-postaya alınan hücre değerleri değiştirilmeden aktarılır.
- Kayıtlı Sheet'lerin GAS tarafından açılabilmesi için `gas_project\src\modules\sheets\sheet_tools.js` değişikliğini `gas_project\deploy.ps1` ile yükleyip mevcut Web App deployment'ını güncelleyin. Uygulama yalnızca admin kayıt defterinde bulunan tam ID'yi tekil onay olarak GAS'a iletir; kayıt silinince Sheet artık ajan araçlarına açılmaz.
- Sohbetlerde kaynak ve sekme araması SQLite'taki kayıtlı keşif kataloğunu kullanır; kullanıcı soruları GAS metadata çağrısı yapmaz. Metadata cache'i yoksa normal analiz otomatik tarama başlatmaz, keşif indeksinin eksik olduğunu bildirir. Metadata yalnızca açık `forceRefresh` talebi veya yönetici keşif/yenileme işiyle alınır; başarılı yanıt sekme düzeni ve matris haritasıyla birlikte sonraki sorgular için saklanır.
- Yönetici panelindeki **Kaynak şablonlarını keşfet** alanı düşük/orta/yüksek AI notu yenileme profili seçtirir; son profil/başlık/not kapsamını, bu üç yüzdenin aritmetik ortalaması olan yeterlilik skorunu ve sonraki keşif önerisini gösterir. Gece worker'ı her yerel tarih için öneriyi bir kez kaydeder ve aynı gece sonraki çevrimlerde onu kullanır. AI kullanılamazsa kapsam ve not tazeliği ölçütlerinden yerel fallback üretir. Kullanıcının e-tablo verileri elle girildiğinden düzensiz biçim, veri kalitesi hataları ve eksik başlıklar beklenebilir; bazı sekmeler geçici çalışma/rapor sayfaları olabilir. Ajan bu koşulları otomatik olarak hata saymaz, mevcut profil kanıtına göre amaç/kolon bağlamı üretir ve belirsizliği not eder. Gizli olmak erişilemez olmak değildir; erişim hatasının nedeni kanıta dayanmıyorsa olasılık olarak kalır. Token kullanım özeti yalnızca yerel Claude yanıtlarını kaydeder ve Anthropic Console'daki kota/bakiye bilgisi değildir. Ham hücreler keşif AI notlarına gönderilmez.
- Büyük tabloların son tarih sorgularında `sheet_get_date_summary`, izinli Sheet'te tüm tarih değerlerini veya tarih başlığı kolonlarını GAS içinde tarar; yalnızca maksimum tarih ve toplu doluluk sayıları döndürür, ham satırlar Claude'a taşınmaz. Tarih kolon başlıklarında tutuluyorsa `latestDateHeader` ile `latestPopulatedDate` ayrılır; boş/gelecek tarih başlıkları gerçekleşmiş kayıt gibi sunulmamalıdır. Puantaj çalışma kitabında yönetici `IdariKadro` sekmesinin tarih-kolonlu puantaj kaynağı, `PUANTAJ` sekmesinin ise ayrı tablo olduğunu doğrulamıştır. Yönetici kaynak/hesaplama düzeltmeleri hassas veri olmadan playbook'a; eksik kod/GAS yetenekleri ise üst aklın gece değerlendireceği, onay gerektiren mini planlara aktarılabilir.
- Yönetici erişim ağı/kimlik doğrulama ayrıntıları modele aktarılmaz ve sohbet API'sinden dönen yanıtlarda, izlerde ve e-posta taslaklarında filtrelenir.
- Kullanıcının açıkça istediği hatırlatmalar kişi defterinde doğrulanmış kurumsal adrese, yerel SQLite kuyruğundan vadesinde gönderilir. GAS zamanlamayı değil teslimatı yapar; periyodik GAS scheduler trigger'ı kullanılmaz.
- Kullanıcının açıkça istediği tek seferlik tablo satırı uyarıları, izinli Sheet'te tek paylaşılan GAS `onEdit` trigger'ı ile yapılabilir. Başlıkta tamamlanma kolonu doğrulanır; satır içeriği bildirime konmaz; bildirimden sonra abonelik ve kullanılmayan trigger temizlenir. Bu olaylar Python zamanlayıcısına veya Drive geneli taramaya dönüşmez; script/API kaynaklı değişiklikleri kapsamaz.
- GAS manifestindeki `drive`, `documents` ve diğer yeni kapsamları `deploy.ps1` ile yükleyin; Google'ın istediği OAuth izinlerini proje sahibi hesabıyla onaylayın. `clasp run authorizeNoraCapabilities` ile izinleri tek seferde onaylayıp oluşturma erişimini sınayın.
- Sohbet kullanıcıları `spreadsheet_sources` izin defterinde aktif kaydı bulunan dinamik Sheet kaynaklarının içeriğini talep üzerine okuyabilir. Kayıt kaldırılır veya veritabanından doğrudan silinirse erişim geçmişi devre dışı bırakılır ve kaynak çağrılmadan bildirim tetiklenir. Diğer Drive dosyaları `drive_search_files` ile ad olarak bulunabilir; arama ID, metadata, URL veya içerik döndürmez.
- “En son alım” benzeri sorular yalnızca izin defterinde ilgili aktif kaynak ve sekme bulunursa incelenir; sabit kök dosya veya sekme adı varsayılmaz.
- Dosya adı araması etkin, ancak başka dosyaların içeriğini açma, ID/metadata görme veya genel içerik taraması kapalıdır. İçerik erişimi yalnızca dinamik SQLite izin kayıtlarıyla sınırlıdır.
- Dış alıcıya mail gönderilemez.
- Yeni yazma ve dinamik özellikler operatör onayı ile ilerler.
- Komuta Merkezi `/api/v1/claude/models` uç noktası ve MCP'deki `list_claude_models` aracı yalnızca `ANTHROPIC_ALLOWED_MODEL_IDS` içindeki etkin modelleri listeler. Allowlist boşsa Claude model listesi boş döner.

## Claude model yönlendirme ve token kullanımı

- Selamlaşmalar, basit aritmetik ve kısa tanım soruları Haiku'ya; diğer standart, karmaşık, belirsiz veya araç gerektiren işler Sonnet'e yönlendirilir. Haiku'nun araç çağrısı önermesi halinde araç çalıştırılmadan önce istek Sonnet ile yeniden değerlendirilir.
- Nora, Anthropic Models API'den erişilebilir etkin modelleri alır ancak yalnızca `ANTHROPIC_ALLOWED_MODEL_IDS` içinde olan Haiku/Sonnet ID'lerini kullanır. Basit istekte izinli Haiku yoksa izinli Sonnet'e düşer; diğer isteklerde izinli Sonnet, yoksa izinli Haiku kullanılır. `.env` içindeki `ANTHROPIC_HAIKU_MODEL` ve `ANTHROPIC_SONNET_MODEL` alanları allowlist içindeki tercih edilen modeli belirleyebilir.
- Claude Messages API'nin her yanıtındaki `usage.input_tokens` ve `usage.output_tokens` değerleri `workspace\nora.sqlite3` içinde model ve çağrı zamanı ile saklanır. Yönetici paneli sistem geneli ve IP bazında son 24 saatin input/output/toplam token sayılarını gösterir; prompt ve yanıt içerikleri token kayıtlarına eklenmez.
- Yerel sayaç yalnızca bu Nora örneğinin API yanıtlarından alınan token kullanımını gösterir; Anthropic hesabının bakiyesi, diğer istemcilerin kullanımı veya kesin fatura tutarı değildir. Kota/bakiye ve ücretlendirme için Anthropic Console'u kullanın.

## Git iş akışı

- Repo `main` dalında tutulur; `.env`, sanal ortam, kişi veritabanı, hatırlatma kuyruğu, kullanım sayaçları ve audit log Git dışında kalır.
- `.githooks/post-commit`, commit'ten sonra upstream branch varsa `git push` çalıştırır. Uzak repo ve upstream tanımlanmadan önce commit yalnızca yerelde kalır.
- Bu repoda commit yazarı `YusufDafne <yusufakcakaya@dafneconstruction.com>`, Git Credential Manager kullanıcı adı `YusufDafne` olarak sabitlenir. Hook etkileşimli parola/kullanıcı seçimi sormaz; GitHub kimlik bilgisi Windows Credential Manager'da bu hesap için bir kez doğrulanmamışsa push hata verir, commit yerelde kalır.
- Her commit upstream varsa otomatik push edilir; başarısız push commit'i geri almaz ve hook çıktısında gösterilir. GitHub kimlik doğrulaması, `clasp`/Google hesabı kimlik doğrulamasından ayrıdır.

## Operatör Kurulum Kontrol Listesi

1. **Anthropic API anahtarı**
   - Anthropic Console'dan API anahtarı oluşturun ve paylaşmayın.
   - `kurumsal-ajan-mvp/.env.example` dosyasını `.env` olarak kopyalayın.
   - `.env` içine `ANTHROPIC_API_KEY`, `GAS_WEBAPP_URL` ve `GAS_SECRET_KEY` değerlerini girin.
2. **Kurumsal ajan hesabı ve clasp**
   - Tarayıcıda `ajan@firmaniz.com` hesabıyla oturum açın.
   - Terminalde `npm install -g @google/clasp` komutunu çalıştırın.
   - `clasp login` ve ardından `clasp create --type standalone --title "Kurumsal Ajan MVP" --rootDir ./src` komutunu `kurumsal-ajan-mvp/gas_project` altında çalıştırın.
   - Oluşan `.clasp.json` dosyasında `rootDir` değerinin `./src` olduğundan emin olun.
   - `clasp push` komutuyla GAS dosyalarını yükleyin.
   - Bu cihazda clasp oturumunun yaklaşık 24 saatte bir sona erebileceğini ve gerektiğinde tarayıcıda yeniden `clasp login` yapılması gerektiğini hesaba katın.
3. **Google Apps Script ayarları**
   - Apps Script projesinde Project Settings > Script Properties bölümüne `GAS_SECRET_KEY` anahtarı ve güçlü bir gizli değer ekleyin.
   - Yerel `.env` içindeki `GAS_SECRET_KEY` ile Apps Script Script Properties içindeki `GAS_SECRET_KEY` aynı olmalıdır. Gizli değeri kaynak koda veya sohbete koymayın.
   - Zamanlı hatırlatmalar Python SQLite kuyruğunda saklanır; eski `AGENT_SCHEDULER` zamanlayıcısı kullanılmaz.
   - `runMasterScheduler` gibi eski periyodik trigger'lar kapalıdır. Yalnızca kullanıcı açıkça talep ettiği tek seferlik Sheet satır uyarıları için paylaşılan `onEdit` trigger'ı kurulur ve ilk bildirimden sonra temizlenir.
   - Deploy > New deployment > Web app; Execute as: Me, Who has access: Anyone, including anonymous olarak yayınlayın. Manifest'teki `webapp.access` değeri `ANYONE_ANONYMOUS` olmalıdır; her istekte `GAS_SECRET_KEY` ayrıca doğrulanır.
   - Üretilen Web App URL'ini `.env` içindeki `GAS_WEBAPP_URL` değerine yazın.
4. **FastAPI sunucusu ve güvenlik duvarı**
   - `kurumsal-ajan-mvp` dizininde sanal ortamı oluşturup etkinleştirin.
   - `pip install -r requirements.txt` çalıştırın.
   - `.\venv\Scripts\python.exe -m uvicorn nora.api.app:app --app-dir .\server\src --host 0.0.0.0 --port 7000` komutuyla başlatın.
   - Windows Güvenlik Duvarı'nda TCP 7000 portuna yalnızca `Private` profil ve `LocalSubnet` için izin verin.
   - İstemciler sunucuyu `http://<bilgisayar-ip>:7000` adresinden açar; yönetici paneli sadece `192.168.1.54` kaynak IP'sine açıktır.

## Arka plan iyileştirme ve izleme

- İç analiz/arka plan işlerinin kaynak kataloğu, kanıt kaydı ve yük yönetimi ilkeleri [`directives\INTERNAL_ANALYSIS.md`](directives/INTERNAL_ANALYSIS.md) içindedir. Gizli düşünce zinciri saklanmaz; yalnızca denetlenebilir özet ve kanıtlar kaydedilir.
- Gece 19:00'da açık geliştirme fikirleri yönetici panelinde etkin olan yapılandırılmış sağlayıcı/model üzerinden değerlendirilir. Kapalı Claude veya Gemini otomatik etkinleştirilmez ve kullanılmaz. Geçici servis/ağ hatalarında en fazla iki toplam deneme yapılır ve ikinci denemeden önce 60 saniye beklenir; kimlik doğrulama, kota, kapalı/eksik sağlayıcı ve kalıcı doğrulama hataları tekrarlanmaz. Sonuç ve tek terminal bildirimi `workspace\nora.sqlite3` içinde tutulur. Worker fikirleri değerlendirip büyük işler için plan oluşturabilir; kaynak kodu düzenlemez, komut çalıştırmaz, commit/push veya GAS dağıtımı yapmaz. Gece oturumunun çalışması için FastAPI sunucusu 19:00-07:00 aralığında açık olmalıdır.
- Açık fikirler ve son değerlendirme raporu yerel Komuta Merkezi API'sinde `GET /api/v1/development-ideas` üzerinden görülebilir; bu rapor otomatik dağıtım izni değildir.
- Gündüz Drive içerik izleme kapalıdır. Dosya adı araması yalnızca adları döndürür; otomatik metadata, sekme veya içerik taraması yapılmaz.
- Sekmeler başlangıçta dört saat sonra yeniden kontrol edilir. Satır artışı aralığı 30 dakika, 1 saat veya 2 saate indirir; satır sayısı sabitken dosya değişiklik zamanı güncellenirse 2 saat uygulanır. Değişmeyen sekmelerde aralık 8/16/24 saate kadar açılır. Dosya değişiklik zamanı çalışma kitabı düzeyinde olduğundan çok sekmeli dosyalarda yaklaşık bir aktivite göstergesidir. Worker yalnızca 08:00-18:00 yerel saatlerinde, 12:00-13:00 öğle arası hariç çalışır (`system_monitor.py`). Başlık satırları ilk kontrolde ve sonra 14 günde bir okunur; başlık değişikliği ve yinelenen başlıklar SQLite'ta izlenir.
- Otomatik Drive içerik kalite kontrolü kapalıdır; kullanıcı isteğiyle yapılan okuma allowlist'teki tam ID'lerle sınırlıdır.
- Tüm görüntüleme erişimi olan Drive dosyalarını keşfetme, ileride ayrı bir admin yapılandırması, maliyet/kota sınırları ve izin politikasıyla planlanacaktır; şimdilik yalnızca adminin verdiği tam ID'ler eklenir. Gelen e-posta taraması yerel worker ve admin'in üst bilgi taraması talebiyle yapılır; Pub/Sub/webhook entegrasyonu kapsam dışıdır.
