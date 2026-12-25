"""İnsana giden e-postanın yazım ölçütü ve gönderim öncesi biçim kontrolü (2026-12-25).

Olay: "Yusuf'a kendini tanıtan bir mail at" isteğine model, isteği tarif eden bir görev notu yazdı
(Alıcı/Konu/Açıklama tablosu, "… gönderilmesini talep etmiştir"). Kontrol yalnızca yapıya bakar,
konuya bakmaz: alan:değer tablosu, düz metnin hiç olmaması ve isteği üçüncü şahıs ağzından tarif etmek.
"""
import re

from nora.modules.conversations.html_presenter import html_to_text, looks_html

WRITING_GUIDE = (
    "E-posta gövdesi, alıcıya hitaben Nora'nın birinci ağızdan yazdığı mesajın kendisidir: kısa bir "
    "selamlama (ör. 'Merhaba Yusuf Bey,'), doğal Türkçe paragraflar ve kısa bir kapanış. İsteği tarif etme "
    "ya da raporlama ('X … gönderilmesini talep etmiştir' yazma); kullanıcı 'şunu anlatan bir mail at' "
    "dediyse o içeriği alıcıya doğrudan anlat. Konu satırı mesajın konusudur ('Merhaba, ben Nora'), "
    "gönderim işlemi değil. Tablo yalnızca birden çok kaydın aynı alanlarını gösteren gerçek veri için "
    "(başlık satırıyla); tanıtım, açıklama ve tek bir şeyin bilgileri düz cümleyle yazılır. İmza şablonca "
    "eklenir, imza yazma."
)

_TABLE = re.compile(r"<table\b.*?</table>", re.I | re.S)
_ROW = re.compile(r"<tr\b.*?</tr>", re.I | re.S)
_CELL = re.compile(r"<t([hd])\b[^>]*>(.*?)</t[hd]>", re.I | re.S)
_TAG = re.compile(r"<[^>]+>")
_NUMERIC = re.compile(r"^[-+]?[\d.,]+\s*(%|[A-Za-z]{2,4})?$")
# İsteği anlatan üçüncü şahıs kalıpları ve gönderim işlemini konu yapan başlıklar.
_REQUEST_NARRATION = re.compile(
    r"(gönderilmesini|iletilmesini|yazılmasını|hazırlanmasını|atılmasını)\s+(talep|rica|iste)\w*"
    r"|talep etmiştir|istemiştir",
    re.I,
)
_META_SUBJECT = re.compile(r"(e-?posta|mail)\s+(gönderimi|iletimi|talebi)|@[\w-]+\.\w+", re.I)
MIN_PROSE_CHARS = 40


def _key_value_tables(body: str) -> bool:
    """Başlıksız, iki sütunlu ve değerleri sayı olmayan tablo: bir kaydın alan:değer dökümü."""
    for table in _TABLE.findall(body):
        rows = [_CELL.findall(row) for row in _ROW.findall(table)]
        rows = [row for row in rows if row]
        if not rows or any(kind.lower() == "th" for row in rows for kind, _ in row):
            continue
        if all(len(row) == 2 for row in rows):
            values = [_TAG.sub("", row[1][1]).strip() for row in rows]
            if sum(not _NUMERIC.match(value) for value in values) * 2 >= len(values):
                return True
    return False


def review_letter(subject: str, body: str) -> list[str]:
    """Gönderimi durduran biçim sorunları (boşsa gönderilebilir)."""
    body = str(body or "")
    problems = []
    if looks_html(body) and _key_value_tables(body):
        problems.append("tek bir konunun bilgileri alan:değer tablosuna dökülmüş; düz cümlelerle yaz")
    prose = html_to_text(_TABLE.sub(" ", body)) if looks_html(body) else body
    if len(" ".join(prose.split())) < MIN_PROSE_CHARS:
        problems.append("mesaj metni yok; selamlama ve paragraflarla alıcıya yaz")
    if _REQUEST_NARRATION.search(html_to_text(body) if looks_html(body) else body):
        problems.append("e-posta isteği üçüncü şahıs ağzından tarif ediyor; mesajın kendisini alıcıya doğrudan yaz")
    if _META_SUBJECT.search(str(subject or "")):
        problems.append("konu satırı gönderim işlemini anlatıyor; mesajın konusunu yaz")
    return problems
