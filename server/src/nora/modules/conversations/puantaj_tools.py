"""Puantaj/mesai matris sorguları: model araç ve parametreyi seçer.

Sayıyı GAS (`sheets.attendance.*`) hesaplar, yanıt metnini bu modüldeki sabit şablon yazar;
model sonucu yeniden yorumlamaz. Araç seçimi ve parametreler modelin işidir: bu yüzden
yönlendirme kuralları ve örnekler aşağıdaki PUANTAJ_PROMPT ile araç açıklamalarındadır.
"""

from datetime import date

PUANTAJ_TOOLS = {
    "puantaj_describe": "sheet_attendance_describe",
    "puantaj_aggregate": "sheet_attendance_aggregate",
    "puantaj_person": "sheet_attendance_person",
}
# Sonucu doğrudan kullanıcıya şablonla verilen araçlar (describe yalnızca modele yol gösterir).
PUANTAJ_RENDERED_TOOLS = {"puantaj_aggregate", "puantaj_person"}

# Araç sonucuyla birlikte modele döner; model nihai metni yazmaz, yalnızca gerekirse başka araç çağırır.
PUANTAJ_RESULT_NOTE = (
    "Bu sonucun sayılı metni sistem tarafından yazılır ve cevabın başına doğrulanmış "
    "sonuç olarak eklenir. Sorunun kalan kısmı için başka puantaj aracı çağrısı "
    "gerekiyorsa şimdi çağır. Gerekmiyorsa sonucu yorumla: sorunun cevaplanıp "
    "cevaplanmadığını, dönem ya da eksik veri uyarısını en çok iki cümleyle yaz; "
    "sayı, tarih veya isim yazma (yazarsan yorum atılır). Söyleyecek ek bir şey "
    "yoksa yalnızca 'Tamam' yaz."
)

PUANTAJ_PROMPT = (
    "# Puantaj ve Mesai Soruları\n"
    "Puantaj ve mesai soruları yalnızca puantaj_aggregate, puantaj_person ve "
    "puantaj_describe araçlarıyla cevaplanır; ham sayfa okuma, sayı veya isim "
    "hesaplama/yazma. Araç sonucunun metnini sistem yazar; sen doğru aracı ve "
    "parametreleri seçersin. Karar kuralları:\n"
    "1. Ölçü (measure): 'mesai', 'fazla mesai', 'saat' → overtime_hours. "
    "'puantaj', 'çalışma günü', 'devam', 'izin/tatil kodu' → attendance_days. "
    "Soruda ikisi de geçiyorsa her ölçü için ayrı bir puantaj_aggregate çağrısı yap; "
    "birini atlama.\n"
    "2. Dönem (period) sorudaki ifadeyi birebir karşılar, asla genişletme veya "
    "daraltma: 'bugün' → today; 'dün' → yesterday; 'bu ay' → this_month; "
    "'geçen ay' → last_month; 'Kasım 2026' → month:2026-11; 'son 7 gün' → "
    "last_n_days:7; iki tarih arası → range:YYYY-MM-DD..YYYY-MM-DD. 'Bugün' için "
    "this_month seçme. Sonuç uyarısı verinin o güne kadar dolu olmadığını söylüyorsa "
    "bunu olduğu gibi ilet.\n"
    "3. Gruplama (groupBy): 'kim', 'hangi personel', 'en çok', 'en az', 'ilk N', "
    "'sıralama' → person (limit ver, örn. 10; tek kişi sorulduysa 1). Yalnızca "
    "'toplam', 'kaç' → none. 'günlük' → day, 'aylık' → month. 'proje/firma/görev/"
    "uyruk/kadro bazında' → o sütun adı.\n"
    "4. Belirli bir kişinin değerleri → puantaj_person (DFN veya tam ad). Filtre "
    "değerinden emin değilsen önce puantaj_describe çağır.\n"
    "5. Araç hata dönerse veya kayıt bulunamazsa bunu açıkça söyle; tahmin etme.\n"
    "Örnekler: 'bugün en çok mesai yapan kim?' → puantaj_aggregate(measure="
    "overtime_hours, period=today, groupBy=person, limit=1). 'Kasım 2026'da puantajı "
    "ve mesaisi en çok olan kim?' → iki çağrı: attendance_days ve overtime_hours, "
    "ikisi de period=month:2026-11, groupBy=person, limit=5. 'Bu ay toplam kaç "
    "puantaj, kaç saat mesai?' → iki çağrı, ikisi de period=this_month, groupBy=none."
)

_MEASURE = {
    "overtime_hours": ("Mesai", "saat"),
    "attendance_days": ("Puantaj", ""),
}
_PERIOD_HELP = (
    "today (bugün) | yesterday (dün) | this_month (bu ay) | last_month (geçen ay) | "
    "month:YYYY-MM (belirli ay) | last_n_days:N | range:YYYY-MM-DD..YYYY-MM-DD. "
    "Sorudaki ifadeyi birebir karşıla; 'bugün' için this_month seçme"
)


def puantaj_declarations(types):
    measure = {
        "type": "string",
        "enum": list(_MEASURE),
        "description": (
            "overtime_hours = mesai saati ('mesai', 'fazla mesai'); "
            "attendance_days = gün puantajı ('puantaj', 'çalışma günü'). Soruda ikisi de "
            "geçiyorsa her biri için ayrı çağrı yap."
        ),
    }
    period = {"type": "string", "description": f"Dönem: {_PERIOD_HELP}."}
    project = {
        "type": "string",
        "description": (
            "Yalnızca soru belirli bir projenin puantajını soruyorsa proje adı (örn. ISPARTA "
            "HASTANE); verilmezse ana puantaj kaynağı kullanılır."
        ),
    }
    codes = {
        "type": "array",
        "items": {"type": "string"},
        "description": "Yalnızca attendance_days: sayılacak hücre kodları (örn. R.T.).",
    }
    return [
        types.FunctionDeclaration(
            name="puantaj_describe",
            description=(
                "Puantaj/mesai matrislerinde hangi filtre değerleri, kodlar ve tarih "
                "aralığı olduğunu verir; kişi satırı döndürmez. Filtre değerinden emin "
                "değilsen önce bunu çağır."
            ),
            parameters={"type": "object", "properties": {"measure": measure, "project": project}},
        ),
        types.FunctionDeclaration(
            name="puantaj_aggregate",
            description=(
                "Puantaj/mesai toplamı ve sıralaması: 'en çok mesai yapan kim', 'bu ay "
                "toplam mesai', 'kasımda puantajı en çok olan', proje/firma bazında "
                "kırılım. Kişi sorusunda (kim, en çok, en az) groupBy=person ver. Hesabı "
                "sistem yapar ve yanıt metnini sistem yazar."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "measure": measure,
                    "project": project,
                    "period": period,
                    "groupBy": {
                        "type": "string",
                        "description": (
                            "person = kişi sıralaması ('kim', 'en çok', 'en az', 'ilk N'); "
                            "none = yalnızca toplam ('toplam', 'kaç'); day | month = "
                            "zaman dökümü; AKTİF | FİRMA | GÖREV | UYRUK | PROJE | KADRO "
                            "| POZİSYON = o sütuna göre kırılım. Kişi sorusunda none seçme."
                        ),
                    },
                    "metric": {
                        "type": "string",
                        "enum": ["sum", "cells"],
                        "description": "sum = toplam değer; cells = dolu gün sayısı.",
                    },
                    "filters": {
                        "type": "object",
                        "description": (
                            'Statik sütun filtreleri, örn. {"AKTİF":["AKTİF"],'
                            '"PROJE":["LIBYA SAHAT"]}.'
                        ),
                    },
                    "codes": codes,
                    "order": {"type": "string", "enum": ["desc", "asc"]},
                    "limit": {
                        "type": "integer",
                        "description": "Kaç satır; 'en çok' için 1-10, tek kişi için 1. En çok 50.",
                    },
                },
                "required": ["measure", "period"],
            },
        ),
        types.FunctionDeclaration(
            name="puantaj_person",
            description=(
                "Tek bir kişinin gün gün puantaj/mesai değerleri. Kişi DFN kodu veya "
                "tam ad olarak verilir; birden fazla eşleşmede adayları döndürür."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "measure": measure,
                    "project": project,
                    "person": {"type": "string"},
                    "period": period,
                    "codes": codes,
                },
                "required": ["measure", "person", "period"],
            },
        ),
    ]


def _number(value) -> str:
    value = float(value or 0)
    text = f"{int(value):,}" if value == int(value) else f"{value:,.1f}"
    return text.replace(",", "X").replace(".", ",").replace("X", ".")


def _day(iso: str) -> str:
    try:
        return date.fromisoformat(iso).strftime("%d.%m.%Y")
    except (TypeError, ValueError):
        return str(iso)


def _unit(measure: str, codes) -> str:
    if codes:
        return "gün"
    return _MEASURE.get(measure, ("", ""))[1]


def _with_unit(value, unit: str) -> str:
    return f"{_number(value)} {unit}".strip()


def _header(result: dict) -> list[str]:
    measure = result.get("measure", "")
    label = _MEASURE.get(measure, ("Puantaj", ""))[0]
    resolved = result.get("periodResolved") or {}
    start, end = resolved.get("from"), resolved.get("to")
    span = _day(start) if start == end else f"{_day(start)} – {_day(end)}"
    lines = [f"{label} ({result.get('sheetName', '')}), {span}:"]
    filters = result.get("filtersApplied") or {}
    if filters:
        lines.append(
            "Filtre: " + "; ".join(f"{key} = {', '.join(map(str, values if isinstance(values, list) else [values]))}"
                                   for key, values in filters.items())
        )
    return lines


def _notes(result: dict) -> list[str]:
    return [f"Not: {warning}" for warning in result.get("warnings") or []]


def render_puantaj_answer(tool: str, result) -> str | None:
    """Sonucu sabit Türkçe metne çevirir; şablonlanamayan/başarısız sonuçta None döner."""
    if not isinstance(result, dict) or result.get("error"):
        return None
    if tool == "puantaj_person":
        return _render_person(result)
    if tool == "puantaj_aggregate" and "totals" in result:
        return _render_aggregate(result)
    return None


def _render_aggregate(result: dict) -> str:
    unit = _unit(result.get("measure", ""), result.get("codes"))
    totals = result["totals"]
    lines = _header(result)
    rows = result.get("rows") or []
    if not rows:
        lines.append("Bu koşullar için kayıt bulunamadı.")
        return "\n".join(lines + _notes(result))
    group_by = result.get("groupBy", "none")
    metric = result.get("metric", "sum")
    for index, row in enumerate(rows, 1):
        value = row["cells"] if metric == "cells" else row["sum"]
        shown = _with_unit(value, "gün" if metric == "cells" else unit)
        detail = "" if metric == "cells" else f" ({_number(row['cells'])} gün)"
        if group_by == "none":
            continue
        if group_by == "person":
            lines.append(f"{index}. {row['key']} ({row.get('dfn') or '-'}): {shown}{detail}")
        elif group_by in {"day", "month"}:
            label = _day(row["key"]) if group_by == "day" else row["key"]
            lines.append(f"{label}: {shown}")
        else:
            lines.append(f"{index}. {row['key']}: {shown}{detail}")
    if group_by in {"person", "none"} or result.get("groupCount", 0) > len(rows):
        lines.append(
            f"Toplam: {_with_unit(totals['sum'], unit)}, {_number(totals['people'])} kişi, "
            f"{_number(totals['cells'])} gün kaydı."
        )
    elif group_by != "none":
        lines.append(f"Toplam: {_with_unit(totals['sum'], unit)}.")
    ties = result.get("topTieCount") or 0
    if group_by == "person" and ties > 1:
        lines.append(f"Not: ilk sırada {ties} kişi eşit değerde; liste ad sırasına göredir.")
    if result.get("ignoredTextCells"):
        lines.append(f"Not: {result['ignoredTextCells']} metin hücresi sayıya katılmadı.")
    return "\n".join(lines + _notes(result))


def _render_person(result: dict) -> str:
    status = result.get("status")
    if status in {"ambiguous", "not_found"}:
        candidates = result.get("candidates") or []
        if not candidates:
            return "Bu ad veya DFN koduyla eşleşen kişi bulunamadı."
        names = "\n".join(f"- {c['name']} ({c.get('dfn') or '-'})" for c in candidates)
        return f"Birden fazla kişi eşleşti, hangisini kastettiğinizi yazın:\n{names}"
    if status != "ok":
        return None
    person = result["person"]
    unit = _unit(result.get("measure", ""), result.get("codes"))
    header = _header(result)
    lines = [f"{header[0]} {person['name']} ({person.get('dfn') or '-'})"]
    totals = result["totals"]
    lines.append(f"Toplam: {_with_unit(totals['sum'], unit)}, {_number(totals['cells'])} gün kaydı.")
    days = result.get("days") or []
    for item in days[:31]:
        lines.append(f"{_day(item['date'])}: {_with_unit(item['value'], unit)}")
    if len(days) > 31:
        lines.append(f"(ilk 31 gün gösterildi, toplam {len(days)} gün)")
    return "\n".join(lines + _notes(result))
