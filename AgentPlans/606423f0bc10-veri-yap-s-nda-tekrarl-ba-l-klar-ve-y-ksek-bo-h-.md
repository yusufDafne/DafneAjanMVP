# Veri Yapısında Tekrarlı Başlıklar ve Yüksek Boş Hücre Oranı

**Tarih:** 2026-12-21

**Kaynak:** Shahat Kat Bazlı İlerleme
**Sekme:** İlerleme Shahat (Eski)

## Bulgu
İlerleme Shahat (Eski) sekmesinde 9 adet tekrarlı başlık, 2 adet boş başlık ve 4637 adet boş hücre tespit edilmiştir.

## Gerekçe
Başlıkların tekrarlanması ve boş bırakılması, veri setinin yapısal bütünlüğünü zayıflatmaktadır. Özellikle aynı isimli sütunların (Genel %, Temel % vb.) mükerrer olması, raporlama süreçlerinde veri karmaşasına ve hatalı hesaplamalara yol açabilir.

## Sınırlı kapsam
İlerleme Shahat (Eski) sekmesi

## Kabul ölçütleri
- [ ] Tekrarlı başlıkların benzersiz isimlerle yeniden adlandırılması.
- [ ] Boş başlıkların içeriğinin tanımlanması veya sütunların kaldırılması.
- [ ] Mükerrer satırların (75 adet) veri giriş hatası olup olmadığının kontrolü.
- [ ] Boş hücrelerin veri eksikliği mi yoksa hesaplama alanı mı olduğunun doğrulanması.
- [ ] Veri giriş şablonunun standartlaştırılması.
- [ ] Yönetici onayı ile sütun eşleme tablosunun güncellenmesi.
- [ ] Veri temizleme işlemi öncesi mevcut durumun yedeklenmesi.
- [ ] İlgili birim tarafından veri giriş kurallarının yeniden tanımlanması.

Bu plan yalnızca öneridir; kendiliğinden kod değişikliği, e-posta gönderimi, commit veya dağıtım yetkisi vermez.
