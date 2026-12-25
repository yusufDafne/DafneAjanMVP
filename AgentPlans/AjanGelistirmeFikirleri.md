# Ajan geliştirme fikirleri

> 2026-12-23: Bu ilkelerin üzerine kurulan kök planlar (kullanıcı ve yetki, izin temelli kaynak edinimi ve çapraz kontrol, katalog, alan raporları, bilgi tabanı, proaktif asistan, değerlendirme v2, gece döngüsü, yönetişim, sistem şemasıyla keşif; temel işleyiş: Nora bağımsız, yalnızca paylaşılan dosyalar) → [KokluPlanlar.md](KokluPlanlar.md).

Başka oturumlarda planlanacak ajan ilkeleri ve fikirleri bu tek dosyada tutulur. Her madde dört bölümden oluşur: başlık, neden (somut örnek), kısa öneri ve durum. Bir fikir plana dönüşüp uygulanınca durumu güncellenir, ayrıntısı `UygulananPlanlar.md`'ye taşınır.

Durum değerleri: `fikir` · `planlandı` · `uygulandı`

Önerilen uygulama sırası: 02 → 01 → 05 → 06 → 07 → 03 → 04 → 08 (ölçüm ve geri bildirim önce; davranışı değiştiren adımlar ölçümden sonra).

---

## 1. Önce ölç, sonra değiştir
- **Neden:** 2026-12-23'te "veriyi oku" dürtmesinin metni değiştirildi. Model yeni metni kullanıcı talimatı sandı ve alakasız bir cevap verdi. Bunu yakalayacak sabit bir değerlendirme seti yoktu.
- **Öneri:** Prompt, model ya da araç değişikliğinden önce ve sonra sabit bir gerileme seti koşulsun. Setin temeli sohbet sinyallerinden çıkan turlardır (plan Faz 3.4). Sonuçlar karşılaştırma tablosuyla kaydedilsin.
- **Durum:** uygulandı (2026-12-23) → [UygulananPlanlar.md](UygulananPlanlar.md)

## 2. Gözlemlenebilirlik
- **Neden:** Servis stdout'u dosyaya yazılmıyor. Keşifteki AI hatalarının nedeni kayboldu; %77 reddedilme ancak model yanıtları tek tek incelenerek bulundu.
- **Öneri:** API ve worker için dönen yapılandırılmış log dosyası. Her tur için iz, model, token ve sonuç kaydı; plan Faz 3.1'deki `chat_turn_signals` bunun başlangıcıdır.
- **Durum:** uygulandı (2026-12-23) → [UygulananPlanlar.md](UygulananPlanlar.md)

## 3. Planla, yap, doğrula döngüsü
- **Neden:** Model aracın "başarılı" sonucunu ya da şablon cevabı, ihtiyacın karşılanıp karşılanmadığına bakmadan kullanıcıya iletiyor.
- **Öneri:** Nihai cevaptan önce "soru → hangi araç sonucu cevaplıyor" kontrolü yapılsın (plan Faz 5). Zor işlerde önce kısa bir plan çıkarılıp sonra araçlar çağrılsın.
- **Durum:** uygulandı, açık mod (2026-12-23) → [UygulananPlanlar.md](UygulananPlanlar.md)

## 4. Model yönlendirme
- **Neden:** gemini-3.1-flash-lite talimatı (`scope`) görmezden geliyor, dürtme metnini yankılıyor, araç çağırmadan veri uyduruyor.
- **Öneri:** Biçimlendirme ve özet için ucuz model; planlama, belirsiz soru ve başarısızlık sonrası deneme için güçlü model (plan Faz 3.5). Maliyet ölçülerek açılsın.
- **Durum:** uygulandı, yükseltme gemini-3.6-flash (2026-12-23) → [UygulananPlanlar.md](UygulananPlanlar.md)

## 5. Kullanıcı geri bildirimi
- **Neden:** Yanlış cevaplar ancak operatör fark edip bildirince bulunuyor.
- **Öneri:** Sohbet arayüzüne 👍/👎 ve "yanlış cevap" düğmesi. Geri bildirim, sohbet sinyallerinin en güvenilir kaynağı olarak gece fikir üretimine girsin.
- **Durum:** uygulandı (2026-12-23) → [UygulananPlanlar.md](UygulananPlanlar.md)

## 6. Hafıza hijyeni
- **Neden:** Bir notta sütun adı yanlış yazıldı ("ŞİRKET"; gerçek ad "ŞİRKET (Seçimli)"), cevaptan firma adı düştü. "ISPARTA HASTANE" ifadesi prompt'tan cevaplara sızdı.
- **Öneri:** Her notun kaynağı, tarihi ve geçerlilik süresi olsun. Notlardaki sütun ve sekme adları gece GAS metadata'sıyla karşılaştırılıp uyuşmayanlar işaretlensin.
- **Durum:** uygulandı (2026-12-23) → [UygulananPlanlar.md](UygulananPlanlar.md)

## 7. Zarif bozulma ve bütçe
- **Neden:** Keşif AI bütçesi her gece doluyor ("budget_exhausted"); kota ve sınır durumları kullanıcıya açık mesajla dönmüyor.
- **Öneri:** Kota/limit aşımında açık mesaj ve kuyruk. Ajan kendi token ve çağrı bütçesini bilsin, işleri önceliğe göre sıralasın.
- **Durum:** uygulandı (2026-12-23) → [UygulananPlanlar.md](UygulananPlanlar.md)

## 8. En az yetki, açık istisnalar
- **Neden:** Pilot dönemde okuma yetkisi esnetildi (kayıtlı olmayan kimlik ad ve durum düzeyinde kontrol ediliyor); yazma kapalı.
- **Öneri:** Esnetilen ve kapalı tutulan yetkiler kodda tek bir politika modülünde tutulsun ve belgelensin. Pilot bitince tek yerden daraltılabilsin.
- **Durum:** uygulandı (2026-12-24; kalan `allowed_tools` adımı Kök 01 ile) → [UygulananPlanlar.md](UygulananPlanlar.md)
