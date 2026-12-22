# Eksik Başlık Tanımlamaları ve Veri Kalitesi Riski

**Tarih:** 2026-12-21

**Kaynak:** Shahat Kat Bazlı İlerleme
**Sekme:** Yeni Yönerge (taslak)

## Bulgu
Yeni eklenen 'Yeni Yönerge (taslak)' sekmesinde tüm kolon başlıkları boştur ve yüksek oranda boş hücre bulunmaktadır.

## Gerekçe
Sekme içerisinde 5 kolonun tamamının başlığı boştur ve 115 olası hücreden 86'sı (%75) boştur. Bu durum, verinin yapısal bir şemadan yoksun olduğunu ve geçici bir çalışma alanı veya hatalı veri girişi olabileceğini göstermektedir.

## Sınırlı kapsam
Yeni Yönerge (taslak) sekmesi

## Kabul ölçütleri
- [ ] Sekmenin kullanım amacı Teknik Ofis tarafından doğrulanmalıdır.
- [ ] Eğer kalıcı bir kayıt tablosu ise, anlamlı kolon başlıkları atanmalıdır.
- [ ] Boş hücrelerin veri girişi eksikliği mi yoksa yapısal bir hata mı olduğu netleştirilmelidir.
- [ ] Veri girişi tamamlanana kadar bu sekme raporlama süreçlerine dahil edilmemelidir.
- [ ] Yönetici onayı olmadan bu sekme üzerinde herhangi bir veri temizleme işlemi yapılmamalıdır.

Bu plan yalnızca öneridir; kendiliğinden kod değişikliği, e-posta gönderimi, commit veya dağıtım yetkisi vermez.
