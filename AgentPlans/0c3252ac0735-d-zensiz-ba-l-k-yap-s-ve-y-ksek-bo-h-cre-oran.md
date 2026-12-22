# Düzensiz Başlık Yapısı ve Yüksek Boş Hücre Oranı

**Tarih:** 2026-12-21

**Kaynak:** Shahat Kat Bazlı İlerleme
**Sekme:** İlerleme Shahat

## Bulgu
İlerleme Shahat sekmesinde 171 kolonluk geniş bir yapı bulunmakta olup, başlıklar hiyerarşik bir düzenden ziyade tekrarlı ve anlamsız (A.1, 1, 2 vb.) etiketlerden oluşmaktadır. Ayrıca 8 adet boş başlık ve 21.112 adet boş hücre tespit edilmiştir.

## Gerekçe
Başlıkların standart bir isimlendirme kuralına sahip olmaması ve çok sayıda boş hücre, verinin otomatik işlenmesini veya raporlanmasını zorlaştırmaktadır. Bu yapı, verinin bir analiz tablosundan ziyade manuel bir takip formu olduğunu düşündürmektedir.

## Sınırlı kapsam
İlerleme Shahat sekmesi

## Kabul ölçütleri
- [ ] Başlıkların anlamlı ve benzersiz isimlerle güncellenmesi.
- [ ] Boş başlıkların tanımlanması veya kaldırılması.
- [ ] Veri girişindeki boş hücrelerin nedeninin (eksik veri mi, formül hatası mı) araştırılması.
- [ ] Tekrarlı satırların (5 adet) veri bütünlüğü açısından incelenmesi.
- [ ] Yönetici onayı ile şema standardizasyonu planının oluşturulması.
- [ ] Otomatik veri çekme süreçleri için şemanın sadeleştirilmesi.
- [ ] Veri giriş formunun doğrulanması.
- [ ] İnsan müdahalesi gerektiren düzeltmelerin Teknik Ofis tarafından onaylanması.

Bu plan yalnızca öneridir; kendiliğinden kod değişikliği, e-posta gönderimi, commit veya dağıtım yetkisi vermez.
