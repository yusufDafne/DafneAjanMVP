# GAS kaynak notları

Bu rehber yalnızca `gas_project/src/` içindir; üst rehber: [../AGENT.md](../AGENT.md).

- `appsscript.json` OAuth kapsamı ve anonim Web App erişiminin güvenlik sınırıdır; kapsamı genişletmeden önce gerekçeyi ve operatör onayını al.
- `entrypoints/web_app.js`, `modules/sheets/`, `modules/drive/`, `modules/gmail/` ve `modules/scheduler/` aynı Apps Script global scope'unu paylaşır. Clasp alt dizinleri `SERVER_JS` olarak yükler. Çağrı adını, argüman biçimini veya yanıt biçimini değiştirirken FastAPI'deki `server/src/nora/adapters/google_apps_script/mcp_bridge.py` çağrılarıyla birlikte güncelle.
- `tests/helpers/load_gas_sources.js` tüm iç içe `.js` kaynakları tek global VM bağlamına yükler. `npm test` GAS global scope ve sözleşmelerini doğrular.
- En kritik kural: Nora kendi oluşturduğu dosyalar dışında kullanıcı Sheet'lerine asla yazmaz; ayrıntı [../AGENT.md](../AGENT.md)'dedir.
- Yeni canlı yazma, harici alıcıya posta veya ek veri kaynağı erişimi ekleme. `src/` değişikliği tek başına dağıtım izni değildir.
