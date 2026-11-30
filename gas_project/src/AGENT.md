# GAS kaynak notları

Bu rehber yalnızca `gas_project/src/` içindir; üst rehber: [../AGENT.md](../AGENT.md).

- `appsscript.json` OAuth kapsamı ve anonim Web App erişiminin güvenlik sınırıdır; kapsamı genişletmeden önce gerekçeyi ve operatör onayını al.
- `core_gateway.gs`, `core_tools.gs` ve `core_scheduler.gs` arasında işlem akışı/araç sözleşmesi vardır. Çağrı adını, argüman biçimini veya yanıt biçimini değiştirirken FastAPI'deki `server/mcp_bridge.py` çağrılarıyla birlikte güncelle.
- `gmail_tools.test.js` ve `procurement_latest.test.js` GAS tarafı için hedefli doğrulamalardır; mümkünse ilgili davranışta çalıştır.
- Yeni canlı yazma, harici alıcıya posta veya ek veri kaynağı erişimi ekleme. `src/` değişikliği tek başına dağıtım izni değildir.
