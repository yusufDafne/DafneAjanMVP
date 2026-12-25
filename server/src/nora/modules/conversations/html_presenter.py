"""Biçimli yanıt aracı (`html_yanit`): sohbet ve e-postada tablo/liste verisini güvenli, basit HTML'e çevirir.

Model basit HTML (tablo, liste, başlık, kalın) ya da alışkanlıkla markdown yazabilir; ikisi de beyaz
listeyle temizlenmiş HTML'e döner. Bu, güven sınırıdır: etiket beyaz listede değilse atılır, içerik
kaçışlanır; öznitelik yalnızca a[href=https], td/th[colspan|rowspan|align]. Stil, sınıf ve olay
öznitelikleri hiçbir zaman geçmez (e-posta stilleri sunucudan eklenir).
"""
import html
import re
from html.parser import HTMLParser

TOOL_NAME = "html_yanit"  # gece geliştirme takviminde (tool_cadence) çabuk doyan araç
PROMPT = (
    "Biçim: sohbet ekranı ve e-postalar HTML gösterir. Tablo yalnızca birden çok kaydın aynı alanlarını "
    "gösteren gerçek veri içindir (ör. para birimine göre toplamlar, son beş alım): başlık satırıyla "
    "<table><tr><th>Başlık</th>…</tr><tr><td>değer</td>…</tr></table>. Anlatım, tanıtım, mektup, açıklama ve "
    "tek bir şeyin bilgileri düz cümleyle yazılır; alan:değer tablosu yapılmaz. Liste için <ul><li>, vurgu "
    "için <b>, ara başlık için <h4>. Markdown tablosu (| … |) yazma. style, class, script, resim kullanma; "
    "sistem yalnızca bu basit etiketleri gösterir. Kısa, tek cümlelik cevapta HTML gerekmez."
)
ALLOWED = {
    "p", "br", "strong", "em", "u", "s", "del", "code", "pre", "h3", "h4", "h5", "ul", "ol", "li",
    "table", "caption", "thead", "tbody", "tr", "th", "td", "a", "hr",
}
ALIASES = {"b": "strong", "i": "em", "h1": "h3", "h2": "h3", "h6": "h5", "strike": "s"}
VOID = {"br", "hr"}
DROP_CONTENT = {
    "script", "style", "iframe", "object", "embed", "noscript", "template", "svg", "math",
    "textarea", "select", "head", "title",
}
CONTAINERS = {"table", "thead", "tbody", "tr", "ul", "ol"}  # doğrudan metin taşımayan etiketler
HTML_BLOCK = re.compile(r"<\s*(table|ul|ol|p|h[1-6]|pre)\b", re.I)
HTML_INLINE = re.compile(r"<\s*/?\s*(b|strong|i|em|br|code)\s*/?>", re.I)
MD_TABLE_SEPARATOR = re.compile(r"^\s*\|?\s*:?-{3,}:?\s*\|", re.M)
_INLINE = re.compile(r"\*\*(.+?)\*\*|__(.+?)__|`([^`]+)`|(?<!\*)\*([^*\n]+)\*(?!\*)")
_NUMERIC_CELL = re.compile(r"<td>(\s*[-+]?[\d.,]+\s*(?:%|[A-Z]{2,4})?\s*)</td>")  # 1.250,50 LYD da sayı
_BLOCK = r"(?:table|ul|ol|p|h3|h4|h5|pre|hr|caption)"
_CELL = r"(?:td|th|li|p|h3|h4|h5|caption)"


def looks_html(text: str) -> bool:
    """Blok HTML varsa HTML; yalnızca satır içi etiket varsa ve markdown tablosu yoksa HTML."""
    text = str(text or "")
    if HTML_BLOCK.search(text):
        return True
    return bool(HTML_INLINE.search(text)) and not MD_TABLE_SEPARATOR.search(text)


def _inline_markdown(text: str) -> str:
    parts, position = [], 0
    for match in _INLINE.finditer(text):
        parts.append(html.escape(text[position:match.start()], quote=False))
        if match.group(3) is not None:
            parts.append(f"<code>{html.escape(match.group(3), quote=False)}</code>")
        elif match.group(4) is not None:
            parts.append(f"<em>{_inline_markdown(match.group(4))}</em>")  # içinde `kod` olabilir
        else:
            parts.append(f"<strong>{html.escape(match.group(1) or match.group(2), quote=False)}</strong>")
        position = match.end()
    parts.append(html.escape(text[position:], quote=False))
    return "".join(parts)


class _Sanitizer(HTMLParser):
    def __init__(self, styles: dict | None, model_text: bool):
        super().__init__(convert_charrefs=True)
        self.out: list[str] = []
        self.stack: list[str] = []
        self.skip = 0
        self.styles = styles or {}
        self.model_text = model_text  # modelin ham metni: satır sonu → <br>, **kalın** → <strong>

    def handle_starttag(self, tag, attrs):
        if tag in DROP_CONTENT:
            self.skip += 1
            return
        tag = ALIASES.get(tag, tag)
        if self.skip or tag not in ALLOWED:
            return
        kept = []
        for name, value in attrs:
            value = (value or "").strip()
            if tag == "a" and name == "href" and value.lower().startswith("https://"):
                kept.append((name, value))
            elif tag in ("td", "th") and name in ("colspan", "rowspan") and value.isdigit() and 0 < int(value) <= 50:
                kept.append((name, value))
            elif tag in ("td", "th") and name == "align" and value.lower() in ("left", "right", "center"):
                kept.append((name, value.lower()))
        if tag == "a" and kept:
            kept +=[("target", "_blank"), ("rel", "noopener noreferrer")]
        if self.styles.get(tag):
            kept.append(("style", self.styles[tag]))
        self.out.append(f"<{tag}" + "".join(f' {n}="{html.escape(v, quote=True)}"' for n, v in kept) + ">")
        if tag not in VOID:
            self.stack.append(tag)

    def handle_endtag(self, tag):
        if tag in DROP_CONTENT:
            self.skip = max(0, self.skip - 1)
            return
        tag = ALIASES.get(tag, tag)
        if self.skip or tag not in self.stack:
            return  # açılmamış kapanış etiketi atılır
        while self.stack:  # arada kapanmamış etiketleri de kapatır
            top = self.stack.pop()
            self.out.append(f"</{top}>")
            if top == tag:
                break

    def handle_data(self, data):
        if self.skip:
            return
        parent = self.stack[-1] if self.stack else None
        if parent in CONTAINERS and not data.strip():
            return
        if parent == "pre" or not self.model_text:
            self.out.append(html.escape(data, quote=False))
            return
        self.out.append(_inline_markdown(data).replace("\n", "<br>"))

    def finish(self) -> str:
        self.close()
        while self.stack:
            self.out.append(f"</{self.stack.pop()}>")
        return "".join(self.out)


def _tidy(markup: str) -> str:
    markup = re.sub(rf"(?:\s*<br>)+\s*(?=<{_BLOCK}\b)", "", markup)
    markup = re.sub(rf"(</{_BLOCK}>|<hr>)(?:\s*<br>)+", r"\1", markup)
    markup = re.sub(rf"(<{_CELL}\b[^>]*>)(?:\s*<br>)+", r"\1", markup)
    markup = re.sub(rf"(?:<br>\s*)+(?=</{_CELL}>)", "", markup)
    markup = re.sub(r"^(?:\s*<br>)+|(?:<br>\s*)+$", "", markup.strip())
    return _NUMERIC_CELL.sub(r'<td align="right">\1</td>', markup)


def to_html(text: str, styles: dict | None = None) -> str:
    """Model metnini (HTML ya da markdown) güvenli HTML'e çevirir; styles e-posta için etiket→inline stil."""
    text = str(text or "").strip()
    if looks_html(text):
        source, model_text = text, True
    else:
        from nora.modules.mail.email_templates import _render_markdown_html  # döngüsel içe aktarmayı önler

        source, model_text = _render_markdown_html(text), False
    parser = _Sanitizer(styles, model_text)
    parser.feed(source)
    return _tidy(parser.finish())


class _TextExtractor(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.skip = 0

    def handle_starttag(self, tag, attrs):
        if tag in DROP_CONTENT:
            self.skip += 1
        elif tag == "br":
            self.parts.append("\n")
        elif tag == "li":
            self.parts.append("\n- ")
        elif tag == "tr":
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in DROP_CONTENT:
            self.skip = max(0, self.skip - 1)
        elif tag in ("td", "th"):
            self.parts.append(" | ")
        elif tag in ("p", "table", "ul", "ol", "h1", "h2", "h3", "h4", "h5", "h6", "pre"):
            self.parts.append("\n\n")

    def handle_data(self, data):
        if not self.skip:
            self.parts.append(data if data.strip() else data.replace("\n", ""))


def html_to_text(text: str) -> str:
    """E-postanın düz metin kopyası için HTML gövdeyi okunur metne çevirir."""
    parser = _TextExtractor()
    parser.feed(str(text or ""))
    parser.close()
    lines = [re.sub(r"\s*\|\s*$", "", line).rstrip() for line in "".join(parser.parts).split("\n")]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()
