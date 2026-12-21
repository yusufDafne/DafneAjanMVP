# Kurumsal Hibrit AI Ajan — Birleşik Geliştirme Yol Haritası

Bu, projenin (eski adıyla `kurumsal-ajan-mvp`, şimdiki dizin `AGENT_workspace`) tek yetkili yol haritasıdır. Güncel durum, riskler ve geliştirme notları kök `AGENT.md`'dedir; bu dosya faz listesidir. Önceki üst dizin
yol haritasındaki ana fazları, buradaki güncel açık başlıkları ve geliştirme
fikirlerini bir araya getirir. Yol haritasındaki bir madde kendi başına geliştirme,
veri erişimi, commit, push veya dağıtım onayı değildir. Kod değişikliği için
operatörün açık isteği ve ilgili proje güvenlik kuralları geçerlidir.

## 1. Ana geliştirme fazları

### Faz 1: Çekirdek MVP ve salt-okunur gözlemci

- **Hedef:** Kurumsal Google Workspace verilerine kontrollü erişen ve sonuçları
  Komuta Merkezi'nde sunan ajan.
- **Temel bileşenler:** FastAPI sunucusu ve web arayüzü, Gemini/Claude sağlayıcı
  yönlendirmesi, GAS geçidi, MCP araçları, direktifler, yerel SQLite ve
  operasyon kayıtları.
- **Durum:** Temel sistem mevcut; kurulum/dağıtım ayrıntıları `README.md` içindeki
  güncel rehbere tabidir.

### Faz 2: Kontrollü yazma ve onaylı iletişim

- **Hedef:** Dış dünyaya etkisi olan işlemleri açık yetki ve insan kontrolüyle
  yürütmek.
- E-posta taslağı hazırlama ve onay kuyruğu; kullanıcı mevcut politikalarına göre
  açıkça talep ettiği izinli e-postaları gönderebilir.
- Sheet yazma araçları yalnızca ayrıca izin verilmiş kaynaklarda ve kapsamda
  değerlendirilsin.
- Onay, düzenleme ve ret durumları audit kaydına alınsın. Salt-okunur varsayılan
  korunmalı; mevcut kullanıcı dosyalarına yazma/silme yetkisi çıkarılmamalı.

### Faz 3: Mühendislik, CAD ve sözleşme analiz motoru

- **Hedef:** Teknik çizim ve dokümanları güvenli, ölçülebilir biçimde analiz etmek.
- Drive veya açıkça izin verilmiş yerel klasörlerden PDF/DXF okuma; `ezdxf` ile
  katman, mahal, antet ve blok/metraj verisi çıkarma.
- `pymupdf` ve gerektiğinde OCR ile teknik şartname/sözleşme maddelerini
  sorgulama.
- Dosya kapsamı, OCR doğruluğu, veri gizliliği ve kaynak gösterimi kabul
  kriterleriyle sınırlandırılsın.

### Faz 4: Kontrollü GAS geliştirme ve self-healing

- **Hedef:** Yeni GAS araçlarını güvenli biçimde hazırlama ve doğrulama.
- Yeni modülleri kalıcı olarak `gas_project/src/modules/` altında geliştir (geçici
  dinamik klasör yok); salt okuma sözleşmesi, test ve kapsam kontrollerini uygula.
- Çekirdek dosyaları değiştirme/silme, hata halinde otomatik geri alma veya
  canlıya alma varsayılan olarak kapalı kalsın.
- Her değişiklik izole ortamda test edilsin; `clasp push`/deploy ve geri alma
  operatör onayı gerektirsin.

### Faz 5: Departman/rol bazlı erişim ve hesap güvenliği

- **Hedef:** Kullanıcıların rolüne ve iş kapsamına göre erişim sınırları kurmak.
- Saha mühendisi, proje yöneticisi ve yönetim rolleri için kaynak/işlem
  yetkilendirmesi tasarla.
- Kullanıcı adı/parola eklenirse parolaları düz metin tutma; Argon2id benzeri
  güvenli parola türetme, korumalı oturum çerezi, başarısız deneme sınırı ve
  güvenli parola yenileme akışı kullan.
- Mevcut kaynak-IP tabanlı admin kontrolü ve en az ayrıcalık ilkesi korunmalı;
  yeni hesap sistemi bunun yerine güvenlik açığı oluşturmamalı.

### Faz 6: Ajanın Drive çalışma alanı ve kayıt yetkisi

- **Hedef:** Kullanıcı dosyalarından ayrı, isteğe bağlı ve denetlenebilir bir
  ajan çalışma alanı sağlamak.
- Ajanın oluşturduğu dosyalar yalnızca sabit ajan klasöründe tutulsun.
- Kalıcı kayıt öncesi amaç, dosya adı, veri türü ve paylaşım kapsamı gösterilip
  gerektiğinde açık onay alınsın.
- Mevcut dosyaları değiştirme/silme yerine yeni dosya oluştur; sahiplik,
  paylaşım, saklama, dışa aktarma ve silme işlemlerini audit et.

### Faz 7: Zamanlanmış işler ve kota yönetimi

- **Hedef:** Hatırlatmaları sohbeti bloke etmeden güvenilir biçimde yürütmek.
- **Mevcut temel:** Yerel SQLite scheduler, tek worker/process lock, beklenen
  vadeye kadar bekleme, durum/audit kaydı ve GAS üzerinden Gmail teslimi var;
  periyodik GAS trigger'ı kaldırıldı, eski `AGENT_SCHEDULER` Sheet tarihçe
  olarak korunuyor.
- Windows Task Scheduler/Service kurulumunu üretime hazırla; bilgisayar
  çevrimdışıyken kritik hatırlatmalar için uygun dış scheduler/fallback tasarla.
- Çoklu sunucu idempotency'si, gönderim sonucu teyidi, düzenleme/iptal/geçmiş ve
  `NEEDS_REVIEW` görevlerinin operatörce çözülmesini güvenli biçimde ele al.
- Uzun geliştirme/dağıtım işleri hatırlatma worker'ından ayrı tutulmalı.

### Faz 8: GitHub entegrasyonu ve kontrollü değişiklik akışı

- **Hedef:** Kod tabanında izole, test edilebilir iyileştirmeler hazırlamak.
- İlk aşamada en az yetkili GitHub App/token ile repo, branch, issue ve workflow
  verilerini salt-okunur incele.
- Sonraki aşama yalnızca ayrı feature branch'lerinde dosya düzenleme ve test
  çalıştırma; secret taraması ve değişiklik kapsamı kontrolü zorunlu.
- Ana dala doğrudan push, otomatik merge ve canlı deploy kapalı; commit/PR/
  deploy için ayrı insan onay sınırları kullanılmalı.

### Faz 9: Mesai sonu istek değerlendirmesi ve kontrollü öz-gelişim

- **Hedef:** Tamamlanmamış istekleri kapsam, risk, bağımlılık ve eforla
  sınıflandırıp operatöre inceleme için sunmak.
- Hassas içerikleri ayıklamadan audit kayıtlarını geliştirme girdisi olarak
  kullanma. Büyük, belirsiz veya dış sistem etkili işler plan olarak kalsın.
- Kod değişikliği ancak açıkça onaylanmış kapsamda, izole branch'te, test ve
  inceleme sonrasında hazırlanabilir; başarısız testte commit oluşturulmaz.
- Otomatik push, merge, GAS yayını veya canlı deploy yapılmaz.

### Faz 10: Üst akıl bildirimleri ve gözlemlenebilirlik

- **Hedef:** Worker, kota, görev gecikmesi, servis ve yetki sorunlarını
  operatöre zamanında ve hassas veri sızdırmadan göstermek.
- Scheduler, Python sunucusu, başarısız denemeler ve iş durumları yönetici
  panelinde görünür olsun.
- Bildirim alıcısı kişi defterinde doğrulanmalı; tekrar/cooldown ve teslimat
  sonucu kaydı tutulmalı.
- Üst akıl bildirimi, kod incelemesi, commit ve deploy birbirinden bağımsız
  onaylara tabi olmalı.

## 2. Güncel açık teknik başlıklar

### İzinli Google Drive kaynaklarının yapılandırılması

- **Şimdiki davranış:** Admin yalnızca belirli Spreadsheet ID ve açıklama
  vererek kaynağı ekler; geniş Drive/paylaşılan dosya keşfi varsayılan olarak
  çalışmaz.
- Böyle bir keşif gerekirse kapsam seçimi, dosya türü filtresi, sonuç/sayfa
  sınırı, süre/kota bütçesi, artımlı tarama ve kapatma/temizleme kontrolleri
  tasarlanmalı.
- Varsayılanı genişletmeden önce admin onayı, gizlilik etkisi ve Apps
  Script/Drive maliyeti ayrıca gözden geçirilmeli.

### Veri indeksi ve teknik araştırma

- Başlık/anlam indeksini kaynak revizyonuna göre geçersiz kıl; kolon
  değişikliğinde yenilemeyi hedefli testlerle doğrula.
- Güncel teknik bilgi için kaynaklı araştırma, düşük güven durumunda üst akla
  yükseltme ve yalnızca onaylanmış bilginin direktiflere eklenmesi akışını tasarla.

### Otonom kod akışı için güvenlik sınırları

- Üçüncü taraf modele kaynak dosyaları göndermeden; sınırlı dosya izin listesi,
  izole çalışma ağacı, test/güvenlik kontrolleri ve üst akıl onayı kullan.
- Commit/push hatalarını açıkça bildir; deploy yalnızca testleri geçen ve insan
  tarafından onaylanan değişikliklerde, kararlı deployment kimliğine yapılsın.
- Bu başlık Faz 4, Faz 8 ve Faz 9 ile birlikte değerlendirilir; ayrı ve
  denetimsiz bir kodlama yetkisi oluşturmaz.

## 3. Yerel geliştirme fikirleri

Detaylı açıklamalar `workspace/agentic_reviews/` altındaki Markdown fikir
dosyalarında tutulur (SQLite'ta değil; bkz. kök `AGENT.md` R2: dosya adı uyumsuzluğu
nedeniyle bu dosyalar şu an kod tarafından görülmüyor). Bu maddeler öncelik veya
uygulama onayı anlamına gelmez.

- Malzeme teslimat gecikme takibi ve kalite özeti modülü.
- Satın alma–irsaliye–fatura uyuşmazlığının izinli alanlarla salt-okunur
  eşleştirmesi.
- Açıkça izin verilmiş stok ve sarf kaynaklarıyla varsayım/güven düzeyi gösteren
  stok tahmini.
- Onaylı baz program ve gerçekleşen miktarları karşılaştıran iş programı/metraj
  sapması.
- Tedarikçi/alt yüklenici uygunluk takibi ve belge bitişi hatırlatmaları.
- İSG/kalite düzeltici faaliyetlerinin kanıta dayalı takip modülü.

## 4. Geliştirici talep ve otomatik fazlandırma protokolü

### Kullanım

Yeni bir özellik talebini aşağıdaki **Yeni özellik talep havuzu** bölümüne ekle.
Yapay zekâ geliştirme ajanına şu yönerge verilebilir:

> `roadmap_phases.md` dosyasındaki “Yeni Özellik Talep Havuzu” bölümünü incele.
> Talepleri teknik bağımlılık, güvenlik riski ve mevcut mimariye göre atomik,
> test edilebilir alt fazlara ayır; değişikliği kaydetmeden önce onay iste.

### Fazlandırma kuralları

1. Ham talepleri atomik ve test edilebilir iş paketlerine ayır.
2. Salt-okunur işlemleri yazma/silme işlemlerinden önce konumlandır.
3. Her alt faz için etkilenecek dosyaları, riskleri ve kabul kriterlerini belirt.
4. Planı güncelledikten sonra uygulamaya başlamadan önce operatör onayı iste.

## 5. Yeni özellik talep havuzu

- **Örnek talep:** Her Pazartesi 08:30'da izinli şantiye tablolarındaki geciken
  işleri tarayıp Proje Müdürüne özet e-posta taslağı oluştur.
- **UI iyileştirmesi — kısmen tamamlandı:** Sohbet yanıtlarındaki `**kalın**`
  işaretleri güvenli, HTML oluşturmayan satır içi işleyiciyle gösteriliyor.
  Listeler, kod blokları, bağlantılar ve tablo desteği ayrıca test edilerek
  genişletilecek.
- **Gelecek geliştirme — kullanıcı hesabı:** Komuta Merkezi'ne güvenli kullanıcı
  adı/parola ve oturum yönetimi ekle; parola güvenliği ve RBAC için Faz 5'i
  temel al. API anahtarı gibi tekrar okunması gereken sırları parola alanında
  tutma; gerekiyorsa işletim sistemi gizli bilgi deposu veya DPAPI kullan.
- **Yeni talep:** ...

## 6. Çalışma sınırları

- Arka plan worker'ları yerel FastAPI sürecine bağlıdır.
- Otomatik kontrol salt-okunur veri toplar.
- Öneri veya değerlendirme raporu uygulama yetkisi değildir.
- Ajanın doğrudan kod, commit, push veya GAS dağıtımı yetkisi yoktur; bunlar
  için açık operatör onayı ve proje güvenlik kontrolleri gerekir.
