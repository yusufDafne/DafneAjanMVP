# Birleşik plan — İleri tarihli fatura kaydı

**Tarih:** 2026-12-22 · **Durum:** Uygulandı (izleme denetime devredildi) · **Birleşen plan:** 3

## Bulgu
Satın alma kaynaklarının `Data_Proc` sekmesinde fatura tarihi bugünden ileri olan kayıt(lar) — olası veri giriş hatası. Keşfin özel rapor sayımı (`futureDateRecordCount`) üç ayrı planda aynı bulguyu raporlamıştı.

## Uygulanan karşılık
- Denetim kataloğuna `future_dated_invoices` eklendi (kod değil, veri satırı): `sheet_table_query`, `{role:satinalma}` / `Data_Proc`, `FATURA TARİHİ gt {today}`; talep no, envanter, firma, fatura tarihi/no ve hücre linkiyle. Gece denetimi her proje için çalıştırır; yalnızca yeni/kötüleşen bulgu sabah özetine girer.
- GAS `sheets.table.query` tarih sınırlı filtrelerde (gt/lt/between ISO tarih) yalnızca gerçek tarih hücrelerini kıyaslar; "bekleniyor" gibi metin ileri tarih sayılmaz.
- Verinin düzeltilmesi kullanıcı/sahip işidir; Nora kaynak tabloya yazmaz.
- İlgili keşif bulguları `RESOLVED` durumuna çekildi (izleme denetimde).

## Birleşen bulgular
| Kaynak | Sekme | Önem | Tarih | Bulgu özeti |
|---|---|---|---|---|
| Satın Alma POG | Data_Proc | warning | 2026-12-05 | Data_Proc sekmesinde yapılan incelemede, fatura tarihleri arasında günümüzden ileri bir tarihe ait olduğu tespit edilen bir kayıt bulunmaktadır. |
| Satın Alma POG | Data_Proc | warning | 2026-12-07 | Data_Proc sekmesindeki özel rapor analizinde, fatura grubunda gelecek tarihli kayıt (futureDateRecordCount: 1) tespit edilmiştir. |
| Satın Alma POG | Data_Proc | warning | 2026-12-08 | Data_Proc sekmesinde yapılan içerik değişikliği taramasında, özel rapor modülü tarafından fatura verileri arasında 1 adet ileri tarihli kayıt (future date recor |

Bu plan yalnızca kayıttır; kendiliğinden kod değişikliği, e-posta gönderimi, commit veya dağıtım yetkisi vermez.
