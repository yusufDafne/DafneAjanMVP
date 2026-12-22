# Düzensiz Başlık Yapısı ve Veri Kalitesi Riski

**Tarih:** 2026-12-21

**Kaynak:** TDF_DATABASE
**Sekme:** TR-LİBYA Kıyas İcmali

## Bulgu
TR-LİBYA Kıyas İcmali sekmesinde başlıkların büyük çoğunluğu boş bırakılmış ve veri satırları ile özet bilgileri (toplamlar, kur bilgileri) aynı düzlemde karıştırılmıştır.

## Gerekçe
17 sütundan 10'unun başlığı boştur. Ayrıca 'GENEL TOPLAM' ve 'Kur Bilgileri' gibi raporlama özetleri, veri satırları ile aynı sütun yapısı içerisinde yer almaktadır. Bu durum, tablonun bir veri tabanı kaydı olmaktan ziyade geçici bir rapor/özet sayfası olduğunu ve otomatik işleme uygun olmadığını göstermektedir.

## Sınırlı kapsam
TR-LİBYA Kıyas İcmali sekmesi

## Kabul ölçütleri
- [ ] Başlık satırlarının netleştirilmesi ve boş başlıkların tanımlanması.
- [ ] Özet verilerin (toplamlar, kur bilgileri) ana veri setinden ayrıştırılması.
- [ ] Tekrarlı satırların (126 adet) veri giriş hatası mı yoksa raporlama mantığı mı olduğunun doğrulanması.
- [ ] Veri tiplerinin (sayısal/metin) sütun bazında standartlaştırılması.
- [ ] Boş hücre oranının (5514) yüksekliği nedeniyle veri bütünlüğü kontrolü.
- [ ] Yönetici onayı ile bu sekmenin 'geçici rapor' olarak işaretlenip işleme dahil edilmemesi.
- [ ] Otomatik veri çekme süreçlerinde bu sekmenin hariç tutulması.
- [ ] Veri giriş şablonunun yeniden tasarlanması.

Bu plan yalnızca öneridir; kendiliğinden kod değişikliği, e-posta gönderimi, commit veya dağıtım yetkisi vermez.
