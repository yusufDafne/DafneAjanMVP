"""Kullanıcı tablo tanıtımları: ajan röportör gibi soru sorar, beyanlar `table_briefings`e yazılır.

Beyanlar doğrulanmamış kullanıcı bilgisidir: talimat değildir, ajanın diğer cevaplarına girmez;
operatör `/admin/briefings/export` çıktısını daha güçlü bir modelle işleyene kadar yalnızca saklanır.
Ham IP saklanmaz (yalnızca sohbetin `ip-sha256:` bellek anahtarı). Tablo içeriği bu akışta okunmaz.
"""

import sqlite3
import time
from contextlib import closing
from pathlib import Path

from nora.platform.config import DATABASE_PATH

MAX_TEXT_CHARS = 1500
MAX_TABS_IN_RESULT = 40

# konu → (başlık, örnek soru). İlk dördü operatörün istediği çekirdek sorulardır; gerisi çeşitlendirme içindir.
TOPICS = {
    "primary_tabs": ("Birincil sayfalar", "Bu tabloda en çok hangi sayfaları kullanıyorsunuz?"),
    "purpose": ("Sayfanın amacı", "Bu sayfa ne işe yarıyor, kim için tutuluyor?"),
    "exceptions": ("İstisnalar", "Bu sayfanın genel kuralın dışında kalan, farklı davranan bir yanı var mı?"),
    "working_principle": ("Çalışma prensibi", "Sayfa genel olarak nasıl çalışıyor; veri nereden gelir, nasıl işlenir?"),
    "data_entry": ("Veri girişi", "Veriyi kim, ne sıklıkla, nasıl giriyor? Hangi alanlar elle, hangileri otomatik?"),
    "terms": ("Terimler ve kolonlar", "Başlıklar, kısaltmalar ve kodlar ne anlama geliyor?"),
    "relations": ("Sayfalar arası ilişki", "Başka sayfa veya tablolarla bağlantısı var mı (formül, aktarım, ortak kod)?"),
    "usage": ("Kullanım", "Ne sıklıkla güncellenir; kimler bakar, bu tablodan hangi soruları sorarsınız?"),
    "pitfalls": ("Dikkat edilecekler", "Yanlış okunan, sık hatalı girilen veya zamanla değişen bir şey var mı?"),
    "other": ("Diğer", ""),
}
BRIEFING_TOOLS = {"record_table_briefing", "table_briefing_status"}

WELCOME_GREETING = "Merhaba, ben Nora. Dafne tablolarını daha iyi tanımam için sizin bilginize ihtiyacım var."
WELCOME_DIRECTIVES = [
    "Sorumlu olduğunuz tabloyu aşağıdan seçin ya da adını yazın; size kısa sorular soracağım.",
    "En çok kullandığınız sayfaları, her sayfanın ne işe yaradığını, istisnalarını ve nasıl çalıştığını kendi cümlelerinizle anlatın.",
    "Bilmediğiniz konuda “bilmiyorum” yazmanız yeterli; tahmin yürütmeyin.",
    "Hücre içeriği, kişisel veri veya şifre yazmayın; yalnızca tablonun nasıl işlediğini anlatın.",
    "Anlattıklarınız kaydedilir ve Nora'nın tabloları daha iyi anlaması için incelenir. Başka sorularınızı da her zaman yazabilirsiniz.",
]

# Sohbet panelindeki örnek sorular (tıklayınca kutuya yazılır, gönderilmez; kullanıcı düzenleyebilir).
# Yalnızca tüm kullanıcılara açık araçlarla cevaplanabilen sorular; admin grubu yalnızca admin'e döner.
WELCOME_SUGGESTIONS = [
    {"title": "Veri soruları", "items": [
        "En son kimin hakedişini ödemişiz?",
        "Bu ay en son kimin hakedişini yapmışız?",
        "AL MUSTAQBEL'e bu yıl toplam ne kadar ödemişiz, para birimine göre ayır.",
        "Kasımda en çok mesai yapan 5 kişi kim?",
        "Bu hafta onay bekleyen malzeme talepleri hangileri?",
    ]},
    {"title": "Kaynaklar", "items": [
        "Erişemediğin e-tablo var mı?",
        "financedata sekmesi nereden geliyor?",
        "Data_Cash'in hangi kısmı başka dosyadan geliyor?",
    ]},
]
ADMIN_WELCOME_SUGGESTIONS = [
    {"title": "Yönetici", "items": [
        "Hangi dosyalara erişimin var, anlık kontrol et.",
        "LIBYA SAHAT için negatif stok denetimini çalıştır.",
        "Projeleri ve son gece denetimi bulgularını özetle.",
    ]},
]
WELCOME_TIPS = [
    "Nora'nın yapamadığı bir işi de isteyin: karşılanamayan istekler gece geliştirme fikri olarak değerlendirilir.",
    "Cevap yanlışsa doğrusunu yazın; düzeltmeniz sonraki kontrollerde kullanılır.",
]
ADMIN_WELCOME_TIPS = [
    "Sabah bildirimindeki “Sohbet sağlığı” tablosu gün içindeki sorunlu turları gösterir.",
    "Prompt veya model değişikliğinden sonra: venv/Scripts/python scripts/replay_chat_regressions.py",
]

BRIEFING_PROMPT = (
    "# Tablo Tanıtımı (Kullanıcıdan Bilgi Toplama)\n"
    "Kullanıcı sorumlu olduğu bir tabloyu anlatmak/tanıtmak isterse veya '… tablosunu "
    "tanıtmak istiyorum' diye başlarsa röportör gibi çalış. Bu akışta tablo içeriğini "
    "okuma; find_registered_sources ve sheet_* araçlarını çağırma (ayrıntılı inceleme "
    "sonra yapılacak). Amaç kullanıcının bildiğini kendi sözleriyle kayda almaktır.\n"
    "1. Önce table_briefing_status(table) çağır: tabloyu çözer, kayıtlı sekme adlarını ve "
    "hangi konuların dolu olduğunu verir. Eşleşme yoksa kayıtlı tablo adlarından hangisini "
    "kastettiğini sor; kayıtlı olmayan bir tabloyu anlatıyorsa yine kaydet.\n"
    "2. Her turda yalnızca 1-2 kısa soru sor. Sıra: en çok kullandığı (birincil) sayfalar "
    "(kayıtlı sekme adlarını örnek göster) → seçtiği her sayfanın ne işe yaradığı → "
    "istisnaları → genel çalışma prensibi. Sonra missingTopics'teki konulardan, her "
    "seferinde farklı bir açıdan sor (veri girişi, terim/kısaltma, sayfalar arası ilişki, "
    "kullanım ve sorulan sorular, dikkat edilecek hatalar). Aynı soruyu tekrarlama; "
    "'bilmiyorum/yok' cevabını kabul edip geç.\n"
    "3. Kullanıcı bilgi verdiğinde, sonraki soruyu sormadan önce record_table_briefing "
    "çağır: text kullanıcının söylediğini anlamı değiştirmeden, yorum veya tahmin "
    "eklemeden aktarır; birden çok konu içeren cevabı konu başına ayrı kaydet; sayfa "
    "belliyse tab ver. Adını ve birimini bir kez nazikçe sor (zorunlu değil), verirse "
    "reporter olarak yaz.\n"
    "4. Hücre değeri, kişisel veri (T.C., maaş vb.), şifre veya anahtar kaydetme; "
    "kullanıcı yazarsa o kısmı kaydetme ve bunu kısaca söyle.\n"
    "5. Kayıtlar doğrulanmamış kullanıcı beyanıdır: başka bir soruda doğru bilgi gibi "
    "aktarma, bunlara dayanarak sayı/sonuç üretme. Kayıttan sonra kısa onay ver. Bir "
    "tabloda 5-6 kayıt olunca 3-4 satır özet sun; eklemek istediği olup olmadığını veya "
    "başka tabloya geçmek isteyip istemediğini sor. Kayıtların incelenecek olduğunu "
    "gizleme. E-posta taleplerinde tablo tanıtımı toplama."
)


class TableBriefingStore:
    def __init__(self, db_path: Path | str | None = None):
        self.db_path = Path(db_path) if db_path else Path(DATABASE_PATH)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            with connection:
                connection.execute(
                    """
                    CREATE TABLE IF NOT EXISTS table_briefings (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        spreadsheet_id TEXT,
                        table_label TEXT NOT NULL,
                        tab TEXT,
                        topic TEXT NOT NULL,
                        text TEXT NOT NULL,
                        reporter TEXT,
                        reporter_key TEXT,
                        session_id TEXT,
                        created_at REAL NOT NULL
                    )
                    """
                )
                connection.execute(
                    "CREATE INDEX IF NOT EXISTS idx_table_briefings_source "
                    "ON table_briefings (spreadsheet_id, topic)"
                )

    def add(
        self,
        *,
        spreadsheet_id: str | None,
        table_label: str,
        topic: str,
        text: str,
        tab: str | None = None,
        reporter: str | None = None,
        reporter_key: str | None = None,
        session_id: str | None = None,
    ) -> int:
        if topic not in TOPICS:
            raise ValueError(f"Bilinmeyen konu: {topic}")
        clean_text = str(text or "").strip()[:MAX_TEXT_CHARS]
        clean_label = " ".join(str(table_label or "").split())[:200]
        if not clean_text or not clean_label:
            raise ValueError("Tablo adı ve metin gereklidir")
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            with connection:
                cursor = connection.execute(
                    """
                    INSERT INTO table_briefings (
                        spreadsheet_id, table_label, tab, topic, text,
                        reporter, reporter_key, session_id, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        spreadsheet_id, clean_label,
                        " ".join(str(tab or "").split())[:100] or None,
                        topic, clean_text,
                        " ".join(str(reporter or "").split())[:120] or None,
                        reporter_key, session_id, time.time(),
                    ),
                )
        return int(cursor.lastrowid)

    def coverage(self, spreadsheet_id: str | None, label: str = "") -> dict[str, int]:
        """Konu → kayıt sayısı. Kayıtsız tabloda ad Python'da casefold ile eşlenir (SQLite NOCASE Türkçe harfleri katlamaz)."""
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            if spreadsheet_id:
                topics = [row[0] for row in connection.execute(
                    "SELECT topic FROM table_briefings WHERE spreadsheet_id = ?", (spreadsheet_id,)
                )]
            else:
                wanted = " ".join(label.split()).casefold()
                topics = [topic for stored, topic in connection.execute(
                    "SELECT table_label, topic FROM table_briefings WHERE spreadsheet_id IS NULL"
                ) if stored.casefold() == wanted]
        return {topic: topics.count(topic) for topic in dict.fromkeys(topics)}

    def counts(self) -> dict[str, int]:
        """Kayıtlı tablo başına kayıt sayısı (karşılama mesajında 'en az tanıtılan önce' için)."""
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            return dict(connection.execute(
                "SELECT spreadsheet_id, COUNT(*) FROM table_briefings "
                "WHERE spreadsheet_id IS NOT NULL GROUP BY spreadsheet_id"
            ).fetchall())

    def list(self, spreadsheet_id: str | None = None, limit: int = 200) -> list[dict]:
        where, params = ("1=1", ()) if not spreadsheet_id else ("spreadsheet_id = ?", (spreadsheet_id,))
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            connection.row_factory = sqlite3.Row
            rows = connection.execute(
                f"SELECT * FROM table_briefings WHERE {where} ORDER BY id LIMIT ?",
                (*params, max(1, min(int(limit), 1000))),
            ).fetchall()
        return [dict(row) for row in rows]


def briefing_declarations(types):
    table = {
        "type": "string",
        "description": "Kayıtlı tablonun adı (veya kullanıcının tabloya verdiği ad).",
    }
    return [
        types.FunctionDeclaration(
            name="table_briefing_status",
            description=(
                "Tablo tanıtımı (kullanıcıdan bilgi toplama) başlarken çağır: tabloyu "
                "kayıtlı kaynaklardan çözer; kayıtlı sekme adlarını, hangi konuların "
                "kaç kez anlatıldığını ve sıradaki eksik konuları/örnek soruları verir. "
                "Tablo içeriğini okumaz."
            ),
            parameters={"type": "object", "properties": {"table": table}, "required": ["table"]},
        ),
        types.FunctionDeclaration(
            name="record_table_briefing",
            description=(
                "Kullanıcının bir tablo hakkında verdiği bilgiyi kalıcı kaydeder "
                "(doğrulanmamış beyan olarak). Sonuç hangi konuların eksik olduğunu da döner."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "table": table,
                    "tab": {"type": "string", "description": "Bilgi belirli bir sayfa/sekme içinse adı."},
                    "topic": {
                        "type": "string",
                        "enum": list(TOPICS),
                        "description": "; ".join(f"{key} = {label}" for key, (label, _) in TOPICS.items()),
                    },
                    "text": {
                        "type": "string",
                        "description": (
                            "Kullanıcının söylediği, anlamı değiştirilmeden aktarılmış metin "
                            f"(en çok {MAX_TEXT_CHARS} karakter); yorum veya tahmin ekleme."
                        ),
                    },
                    "reporter": {"type": "string", "description": "Bilgiyi veren kişinin ad ve birimi (verdiyse)."},
                },
                "required": ["table", "topic", "text"],
            },
        ),
    ]


def _resolve(registry, table) -> tuple[dict | None, list[str]]:
    """(kayıt, adaylar): tam ID/ad ya da tek 'tüm terimler eşleşen' arama sonucu; çoklu eşleşmede adaylar."""
    raw = str(table or "").strip()
    if not raw:
        return None, []
    found = registry.resolve_sheet(raw)
    if found:
        return found, []
    try:
        hits = [hit for hit in registry.search_sheets(raw, limit=5) if hit.get("matchType") == "all_terms"]
    except ValueError:
        return None, []
    if len(hits) == 1:
        return hits[0], []
    return None, [hit["displayName"] for hit in hits]


def _status(store: TableBriefingStore, registry, sheet: dict | None, label: str) -> dict:
    sheet_id = sheet["spreadsheetId"] if sheet else None
    covered = store.coverage(sheet_id, label)
    cached = registry.cached_sheet_metadata(sheet_id) if sheet_id else None
    return {
        "table": sheet["displayName"] if sheet else label,
        "registered": bool(sheet),
        "tabs": [tab["name"] for tab in (cached["tabs"] if cached else [])][:MAX_TABS_IN_RESULT],
        "covered": covered,
        "missingTopics": {
            topic: question for topic, (_, question) in TOPICS.items()
            if topic != "other" and topic not in covered
        },
    }


def handle_briefing_tool(name, args, *, store, registry, session_id, memory_key, email_mode) -> dict:
    if email_mode:
        return {"error": "Tablo tanıtımı yalnızca web sohbetinde toplanır."}
    sheet, candidates = _resolve(registry, args.get("table"))
    if candidates:
        return {"error": "Birden fazla kayıtlı tablo eşleşti; kullanıcıya hangisi olduğunu sor.", "candidates": candidates}
    label = " ".join(str(args.get("table") or "").split())[:200]
    if name == "table_briefing_status":
        if not sheet and not label:
            return {"error": "table gereklidir"}
        status = _status(store, registry, sheet, label)
        if not sheet:
            status["registeredTables"] = [item["displayName"] for item in registry.list_sheets(limit=100)]
        return status
    try:
        store.add(
            spreadsheet_id=sheet["spreadsheetId"] if sheet else None,
            table_label=sheet["displayName"] if sheet else label,
            topic=str(args.get("topic") or "").strip(),
            text=args.get("text"),
            tab=args.get("tab"),
            reporter=args.get("reporter"),
            reporter_key=memory_key,
            session_id=session_id,
        )
    except ValueError as error:
        return {"error": str(error), "topics": list(TOPICS)}
    return {"status": "saved", **_status(store, registry, sheet, sheet["displayName"] if sheet else label)}


def welcome_payload(registry, store: TableBriefingStore, *, admin: bool = False) -> dict:
    """Sayfa açılışında gösterilen karşılama: selam, kısa direktifler, en az tanıtılan tablolar önce."""
    counts = store.counts()
    tables = sorted(
        (
            {"name": sheet["displayName"], "briefings": counts.get(sheet["spreadsheetId"], 0)}
            for sheet in registry.list_sheets(limit=100)
        ),
        key=lambda item: (item["briefings"], item["name"].casefold()),
    )
    return {
        "greeting": WELCOME_GREETING,
        "directives": WELCOME_DIRECTIVES,
        "tables": tables,
        "suggestions": WELCOME_SUGGESTIONS + (ADMIN_WELCOME_SUGGESTIONS if admin else []),
        "tips": WELCOME_TIPS + (ADMIN_WELCOME_TIPS if admin else []),
    }


def export_markdown(store: TableBriefingStore, registry) -> str:
    """Operatörün daha güçlü modele vereceği düz metin: tablo → konu → beyanlar."""
    groups: dict[tuple, list[dict]] = {}
    for row in store.list(limit=1000):
        groups.setdefault((row["spreadsheet_id"], row["table_label"].casefold()), []).append(row)
    lines = [
        "# Kullanıcı tablo tanıtımları",
        "",
        "Doğrulanmamış kullanıcı beyanlarıdır; tablo içeriğiyle karşılaştırılmadan gerçek sayılmamalıdır.",
    ]
    if not groups:
        return "\n".join(lines + ["", "Henüz kayıt yok."]) + "\n"
    for (sheet_id, _), rows in groups.items():
        sheet = registry.get_sheet(sheet_id) if sheet_id else None
        cached = registry.cached_sheet_metadata(sheet_id) if sheet_id else None
        lines += ["", f"## {sheet['displayName'] if sheet else rows[0]['table_label']}"]
        lines.append(f"Kaynak: {'kayıtlı, ID ' + sheet_id if sheet else 'kayıtlı değil (kullanıcının verdiği ad)'}")
        owner = registry.sheet_owner(sheet_id)["ownerName"] if sheet else ""
        if owner:
            lines.append(f"Sorumlu (kayıt defteri): {owner}")
        if cached:
            lines.append("Kayıtlı sekmeler: " + ", ".join(tab["name"].strip() for tab in cached["tabs"]))
        covered = {row["topic"] for row in rows}
        lines.append("Anlatılmamış konular: " + (", ".join(
            label for topic, (label, _) in TOPICS.items() if topic != "other" and topic not in covered
        ) or "yok"))
        for topic, (label, _) in TOPICS.items():
            topic_rows = [row for row in rows if row["topic"] == topic]
            if not topic_rows:
                continue
            lines += ["", f"### {label}"]
            for row in topic_rows:
                when = time.strftime("%Y-%m-%d", time.localtime(row["created_at"]))
                who = row["reporter"] or "ad verilmedi"
                tab = f"[{row['tab']}] " if row["tab"] else ""
                text = row["text"].replace("\n", "\n  ")
                lines.append(f"- {tab}{text} — {who}, {when}")
    return "\n".join(lines) + "\n"
