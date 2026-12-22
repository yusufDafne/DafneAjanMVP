# Birleşik plan — Başlık yapısı bulguları (rapor/form ekranı yorumu)

**Tarih:** 2026-12-22 · **Durum:** Kapatıldı (operatör ilkesi) · **Birleşen plan:** 13

## Karar
Operatör ilkesi (2026-12-08, 2026-12-22): başlık zayıflığı sistem genelinde olağandır; e-tablolar saf veri değil, rapor ve form ekranları da içerir. Boş/tekrarlı/anlamsız başlık **hata veya düzeltme planı konusu değildir**. Bu yüzden aşağıdaki planlardaki "başlıkları standartlaştır, boş başlıkları tanımla" kabul ölçütleri uygulanmaz.

## Uygulanan karşılık
- Keşif kanıt kapısı boş/tekrarlı başlık sayısını tek başına bulgu kanıtı saymaz; bu tür yeni plan açılmaz.
- Başlıkları absürt derecede zayıf sekme (≥10 sütun ve sütunların ≥%50'si boş/tekrarlı başlık) hafızaya `layout:<sekme>` notuyla "muhtemelen rapor/form ekranı; sorguda sütun harfi ve içerik kullan" olarak yorumlanır (AI çağrısı yok, mail yok). Sohbet bu notu kaynak aramasında `measuredFacts` olarak görür.
- İlgili keşif bulguları `DISMISSED` durumuna çekildi.

## Birleşen bulgular
| Kaynak | Sekme | Önem | Tarih | Bulgu özeti |
|---|---|---|---|---|
| Satın Alma POG | Hatalı Kasa Kodları | warning | 2026-12-01 | Satın Alma POG kaynağına ait 'Hatalı Kasa Kodları' sekmesinde eksik (boş) kolon başlıkları ve başlık alanına yazılmış rapor tarihi bilgisi tespit edilmiştir. |
| Shahat Kat Bazlı İlerleme | İlerleme Shahat | warning | 2026-12-21 | İlerleme Shahat sekmesinde 171 kolonluk geniş bir yapı bulunmakta olup, başlıklar hiyerarşik bir düzenden ziyade tekrarlı ve anlamsız (A.1, 1, 2 vb.) etiketlerd |
| Shahat Kat Bazlı İlerleme | İlerleme Shahat (Eski) | warning | 2026-12-21 | İlerleme Shahat (Eski) sekmesinde 9 adet tekrarlı başlık, 2 adet boş başlık ve 4637 adet boş hücre tespit edilmiştir. |
| Shahat Kat Bazlı İlerleme | Duvar İlerleme For PM | warning | 2026-12-21 | Duvar İlerleme For PM sekmesinde 16 kolondan 7'sinin başlığı boştur ve veri yapısı düzensizdir. |
| Shahat Kat Bazlı İlerleme | Yeni Yönerge (taslak) | warning | 2026-12-21 | Yeni eklenen 'Yeni Yönerge (taslak)' sekmesinde tüm kolon başlıkları boştur ve yüksek oranda boş hücre bulunmaktadır. |
| Shahat Kat Bazlı İlerleme | Yönerge | warning | 2026-12-21 | Yönerge sekmesindeki tüm kolon başlıkları boştur ve yüksek oranda boş hücre bulunmaktadır. |
| Shahat Kat Bazlı İlerleme | Geçmiş_İzleme (taslak) | critical | 2026-12-21 | İlgili sekmede 79 kolonun tamamı başlık bilgisinden yoksundur ve yüksek oranda boş hücre bulunmaktadır. |
| Shahat Kat Bazlı İlerleme | Gaz Blok Duvar (Eski) | critical | 2026-12-21 | İlgili sekmede 33 sütunun tamamı boş başlık içermektedir ve yüksek oranda boş hücre bulunmaktadır. |
| Shahat Kat Bazlı İlerleme | Sayfa19 | warning | 2026-12-21 | Shahat Kat Bazlı İlerleme dosyasındaki 'Sayfa19' sekmesi, tek bir boş başlık ve veri içermeyen yapısıyla tanımlanmış olup, veri girişi için uygun bir şemaya sah |
| Shahat Kat Bazlı İlerleme | İlerleme | warning | 2026-12-21 | İlerleme sekmesinde 5 boş başlık, 9 tekrarlı başlık ve anlamsal olarak örtüşen (GENEL, TEMEL, KAT isimleri gibi) mükerrer kolon grupları tespit edilmiştir. |
| Shahat Kat Bazlı İlerleme | Duvar İlerleme | warning | 2026-12-21 | Duvar İlerleme sekmesinde 14 kolondan 12'sinin başlığı boştur ve yüksek oranda boş hücre (491) bulunmaktadır. |
| TDF_DATABASE | TR-LİBYA Kıyas İcmali | warning | 2026-12-21 | TR-LİBYA Kıyas İcmali sekmesinde başlıkların büyük çoğunluğu boş bırakılmış ve veri satırları ile özet bilgileri (toplamlar, kur bilgileri) aynı düzlemde karışt |
| Shahat Kat Bazlı İlerleme | Betonarme İlerleme | warning | 2026-12-21 | Shahat Kat Bazlı İlerleme kaynağındaki 'Betonarme İlerleme' sekmesinde 34 kolondan 30'unun başlığı boş bırakılmış ve toplam 1690 boş hücre ile 18 mükerrer satır |

Bu plan yalnızca kayıttır; kendiliğinden kod değişikliği, e-posta gönderimi, commit veya dağıtım yetkisi vermez.
