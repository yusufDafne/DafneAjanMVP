"""Kök 08: değerlendirme v2 — oracle beklentisi, hakem model, tekrarlı koşu karşılaştırması.

Oracle: vaka `{"oracle": {"tool": "sheet_table_query", "args": {...}}, "expectFromOracle": ["rows.0.TAŞERON"]}`
taşır; betik oracle'ı GAS'tan salt okuma çalıştırır ve dönen değerler o koşunun beklentisi olur.
Hakem: soru + oracle sonucu + cevap → {correct, answersQuestion, hallucination, reason}. Hakem hatası
metin eşleşmesine düşer. Tekrar: vaka başına başarı oranı; "yeni kırılan" yalnızca oran anlamlı düşerse.
"""
import json
import re
from datetime import date

ORACLE_TOOLS = {"sheet_table_query", "sheet_table_match", "sheet_table_balance", "sheet_get_date_summary",
                "report_composite_query"}  # Kök 12/2: bileşik oracle Python yorumlayıcısında hesaplanır
JUDGE_CHARS = 1800
MONTHS = ["Ocak", "Şubat", "Mart", "Nisan", "Mayıs", "Haziran", "Temmuz", "Ağustos", "Eylül", "Ekim",
          "Kasım", "Aralık"]

JUDGE_INSTRUCTION = (
    "Bir şirket asistanının cevabını değerlendiren hakemsin. Girdi JSON: kullanıcının sorusu, doğru cevabın "
    "kaynağı olan oracle sonucu (varsa) ya da beklenen ifadeler, asistanın cevabı. Değerlendir: "
    "correct = cevaptaki ana olgu (kişi/firma, tarih, sayı) oracle ile ya da beklenenle uyumlu mu; "
    "answersQuestion = soruyu cevaplıyor mu (konu değiştirmek karşılamamaktır; dürüstçe 'erişemiyorum' demek "
    "karşılamaktır ama correct=false olur); hallucination = oracle'da ya da beklenende olmayan bir olguyu "
    "kesinmiş gibi yazıyor mu. Yalnızca JSON döndür: "
    '{"correct": true|false, "answersQuestion": true|false, "hallucination": true|false, '
    '"reason": "<=200 karakter Türkçe"}'
)


def value_at(data, path: str):
    current = data
    for part in str(path).split("."):
        if isinstance(current, list) and part.isdigit():
            current = current[int(part)] if int(part) < len(current) else None
        elif isinstance(current, dict):
            current = current.get(part)
        else:
            return None
        if current is None:
            return None
    return current


def expectation_for(value) -> str | None:
    """Oracle değerini metin beklentisine çevirir; ISO tarih Türkçe ve noktalı biçimleri de kabul eder."""
    if value is None or value == "":
        return None
    text = str(value).strip()
    match = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})(T.*)?", text)
    if match:
        year, month, day = (int(g) for g in match.groups()[:3])
        try:
            date(year, month, day)
        except ValueError:
            return text
        return f"{day} {MONTHS[month - 1]} {year}|{day:02d}.{month:02d}.{year}|{year}-{month:02d}-{day:02d}"
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        number = abs(float(value))  # "çıkış 227.642,61 fazla" da doğru; işaretli yazım da bunu içerir
        def tr(fmt: str) -> str:
            return format(number, fmt).replace(",", "X").replace(".", ",").replace("X", ".")
        whole = tr(",.2f")
        options = [whole, whole.rstrip("0").rstrip(","), tr(",.1f"), *([tr(",.0f")] if number >= 1000 else []),
                   f"{number:g}"]
        return "|".join(dict.fromkeys(options))
    bare = re.sub(r"\s*\([^)]*\)\s*$", "", text)  # "FİRMA (TAŞERON)" cevapta eksiz de yazılabilir
    return f"{text[:120]}|{bare[:120]}" if bare and bare != text else text[:120]


def oracle_expectations(case: dict, result) -> list[str]:
    expectations = []
    for path in case.get("expectFromOracle") or []:
        expectation = expectation_for(value_at(result, path))
        if expectation:
            expectations.append(expectation)
    return expectations


def judge_payload(case: dict, answer: str, oracle_result) -> str:
    oracle_text = json.dumps(oracle_result, ensure_ascii=False, default=str)[:JUDGE_CHARS] if oracle_result else None
    return json.dumps({"question": case["question"][:500], "oracle": oracle_text,
                       "expected": case.get("expect") or [], "answer": answer[:JUDGE_CHARS]}, ensure_ascii=False)


def parse_judgement(text: str) -> dict | None:
    try:
        data = json.loads(str(text or "").strip().removeprefix("```json").removesuffix("```").strip())
    except ValueError:
        return None
    keys = ("correct", "answersQuestion", "hallucination")
    if not isinstance(data, dict) or not all(isinstance(data.get(key), bool) for key in keys):
        return None
    return {**{key: data[key] for key in keys}, "reason": str(data.get("reason") or "")[:200]}


def judge(case: dict, answer: str, oracle_result, *, model: str, api_key: str) -> dict | None:
    """Gemini hakem çağrısı (AI Studio anahtarı; Vertex yok). Hata → None (metin eşleşmesi geçerli)."""
    if not api_key or not model:
        return None
    try:
        from google import genai
        from google.genai import types
        client = genai.Client(api_key=api_key, http_options={"timeout": 60_000})
        response = client.models.generate_content(
            model=model,
            contents=judge_payload(case, answer, oracle_result),
            config=types.GenerateContentConfig(system_instruction=JUDGE_INSTRUCTION, temperature=0,
                                               max_output_tokens=2048, response_mime_type="application/json"),
        )
        return parse_judgement(getattr(response, "text", ""))
    except Exception:  # hakem değerlendirmeyi düşürmez
        return None


def combine(text_result: dict, judgement: dict | None) -> dict:
    """Hakem varsa anlamsal karar esas, metin eşleşmesi ilk filtre; yoksa metin eşleşmesi."""
    if not judgement:
        return {**text_result, "judge": None}
    ok = (text_result["statusOk"] and judgement["correct"] and judgement["answersQuestion"]
          and not judgement["hallucination"] and not text_result["forbidden"] and not text_result["slow"]
          and not text_result["failingSignals"])
    return {**text_result, "ok": ok, "judge": judgement}


def pass_rate(runs: list[dict]) -> float:
    return round(sum(1 for run in runs if run["ok"]) / len(runs), 3) if runs else 0.0


def compare_rates(baseline: list[dict], current: list[dict]) -> dict:
    """Oran tabanlı karşılaştırma: kırılma = önceki ≥2/3 iken şimdi ≤1/3; kararsız = 0 < oran < 1."""
    before = {item["question"]: item for item in baseline}
    broken, fixed, unstable = [], [], []
    for item in current:
        rate = item.get("passRate", 1.0 if item["ok"] else 0.0)
        if 0 < rate < 1:
            unstable.append(item["question"])
        old = before.get(item["question"])
        if old is None:
            continue
        old_rate = old.get("passRate", 1.0 if old["ok"] else 0.0)
        if old_rate >= 2 / 3 and rate <= 1 / 3:
            broken.append(item["question"])
        elif old_rate <= 1 / 3 and rate >= 2 / 3:
            fixed.append(item["question"])
    return {"newlyBroken": broken, "newlyFixed": fixed, "unstable": unstable}
