# Başlık Yapısında Düzensizlik ve Belirsizlik

**Tarih:** 2026-12-21

**Kaynak:** Shahat Kat Bazlı İlerleme
**Sekme:** İlerleme

## Bulgu
İlerleme sekmesinde 5 boş başlık, 9 tekrarlı başlık ve anlamsal olarak örtüşen (GENEL, TEMEL, KAT isimleri gibi) mükerrer kolon grupları tespit edilmiştir.

## Gerekçe
Başlıkların mükerrer olması ve boş bırakılması, veri setinin raporlama veya analiz süreçlerinde yanlış eşleşmelere yol açabileceğini göstermektedir. Özellikle aynı isimli kolonların (GENEL, TEMEL vb.) iki farklı blokta yer alması, verinin hangi bağlamda (planlanan/gerçekleşen veya farklı maliyet kırılımları) ayrıştırıldığının belirsiz olduğunu ortaya koymaktadır.

## Sınırlı kapsam
İlerleme sekmesi başlık satırı (1. satır).

## Kabul ölçütleri
- [ ] Tekrarlı başlıkların benzersiz hale getirilmesi (örn: GENEL_1, GENEL_2).
- [ ] Boş başlıkların içerik analizi ile isimlendirilmesi.
- [ ] Mükerrer kolon gruplarının işlevsel ayrımının netleştirilmesi.
- [ ] Veri giriş şablonunun standartlaştırılması.
- [ ] Yönetici onayı ile başlık hiyerarşisinin yeniden tanımlanması.
- [ ] Otomatik veri çekme süreçleri için başlıkların temizlenmesi.
- [ ] Eksik başlıkların veri sözlüğü ile uyumlu hale getirilmesi.
- [ ] İnsan denetimi ile kolon rollerinin doğrulanması.

Bu plan yalnızca öneridir; kendiliğinden kod değişikliği, e-posta gönderimi, commit veya dağıtım yetkisi vermez.
