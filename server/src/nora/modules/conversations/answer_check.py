"""Riskli turda nihai cevabın soruyu karşılayıp karşılamadığını soran tek, kısa model çağrısı (Plan 03).

Doğrulayıcıya veri satırı veya hücre değeri gitmez: yalnızca soru, nihai cevap ve araç sonuçlarının
içeriksiz özeti (hata/boş/kesik/ipucu bayrakları). Mod `NORA_ANSWER_CHECK`: off | shadow | on.
Varsayılan `on` (operatör kararı, 2026-12-23; pilotta gölge haftası atlandı): soruyu karşılamayan
cevap bir kez düzeltilir ya da uyarıyla gider. `shadow` yalnızca izde kaydeder (`answer_mismatch_shadow`).
"""
import json
import os

RISKY_TOOL_CALLS = 4
ISSUE_CHARS = 160

INSTRUCTION = (
    "Bir şirket asistanının cevabını denetliyorsun. Girdi JSON: kullanıcının sorusu, asistanın nihai "
    "cevabı ve bu turda çağrılan araçların içeriksiz özeti (error, empty, truncated, hint). Yalnızca şunu "
    "değerlendir: cevap kullanıcının sorduğu şeyi cevaplıyor mu? Konuyu değiştirmek, başka bir şeyi "
    "anlatmak, kesik (truncated) ya da sıralanmamış listeden 'en son/en büyük' çıkarmak, araç hata "
    "verdiği halde sonuç varmış gibi yazmak karşılamamaktır. Cevabın 'bu veriye erişemiyorum' gibi "
    "dürüstçe karşılanamadığını söylemesi karşılamak sayılır. Yalnızca JSON döndür: "
    '{"answersQuestion": true|false, "issue": "<=160 karakter Türkçe, sorun yoksa boş"}'
)


def mode() -> str:
    value = os.getenv("NORA_ANSWER_CHECK", "on").strip().lower()
    return value if value in {"off", "shadow", "on"} else "on"


def misleadingly_truncated(result, args) -> bool:
    """Kesik sonuç yalnızca sıralanmamışsa yanıltıcıdır; sort.by + limit ile 'en son' doğru kullanımdır (2026-12-24)."""
    if not isinstance(result, dict) or not result.get("truncated"):
        return False
    sort = args.get("sort") if isinstance(args, dict) else None
    return not (isinstance(sort, dict) and sort.get("by"))


def tool_summary(trace: list[dict]) -> list[dict]:
    return [
        {key: item.get(key) for key in ("tool", "error", "empty", "truncated", "hint") if item.get(key)}
        for item in trace
        if isinstance(item, dict) and item.get("step") == "tool_result"
    ]


def is_risky(trace: list[dict], nudged: bool) -> bool:
    """Maliyeti sınırlamak için yalnızca: dürtme, araç hatası, ≥4 araç çağrısı ya da kesik/ipuçlu sonuç."""
    results = tool_summary(trace)
    return (
        nudged
        or len(results) >= RISKY_TOOL_CALLS
        or any(item.get("error") or item.get("truncated") or item.get("hint") for item in results)
    )


def request_payload(question: str, answer: str, trace: list[dict]) -> str:
    return json.dumps(
        {"question": question[:500], "answer": answer[:1500], "tools": tool_summary(trace)},
        ensure_ascii=False,
    )


def parse_verdict(text: str) -> dict | None:
    try:
        data = json.loads(str(text or "").strip().removeprefix("```json").removesuffix("```"))
    except ValueError:
        return None
    if not isinstance(data, dict) or not isinstance(data.get("answersQuestion"), bool):
        return None
    return {"answersQuestion": data["answersQuestion"], "issue": " ".join(str(data.get("issue") or "").split())[:ISSUE_CHARS]}
