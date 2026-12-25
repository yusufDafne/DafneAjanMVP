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
    "verdiği halde sonuç varmış gibi yazmak karşılamamaktır. Araçlar çağrı sırasıyla verilir; ok=true "
    "başarılı sonuçtur. Hata veren bir çağrıdan sonra aynı ya da başka bir araç başarılı sonuç döndürdüyse "
    "(recoveredAfterError=true) cevabın o sonuca dayanması doğrudur, bu karşılamaktır. Cevabın 'bu veriye "
    "erişemiyorum' gibi dürüstçe karşılanamadığını söylemesi karşılamak sayılır. Yalnızca JSON döndür: "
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


FLAGS = ("error", "empty", "truncated", "hint")


def tool_summary(trace: list[dict]) -> list[dict]:
    """Çağrı sırasıyla; bayraksız sonuç ok=true (2026-12-25: yalnızca araç adı gidince doğrulayıcı
    hatadan sonra başarılı çağrıyı göremiyor, doğru cevabı "araç hata verdi" diye işaretliyordu)."""
    return [
        {"tool": item.get("tool"), **{key: True for key in FLAGS if item.get(key)},
         **({} if any(item.get(key) for key in ("error", "empty")) else {"ok": True})}
        for item in trace
        if isinstance(item, dict) and item.get("step") == "tool_result"
    ]


def recovered_after_error(summary: list[dict]) -> bool:
    """Son hatadan sonra en az bir başarılı çağrı var mı."""
    last_error = max((index for index, item in enumerate(summary) if item.get("error")), default=None)
    return last_error is not None and any(item.get("ok") for item in summary[last_error + 1:])


def is_risky(trace: list[dict], nudged: bool) -> bool:
    """Maliyeti sınırlamak için yalnızca: dürtme, araç hatası, ≥4 araç çağrısı ya da kesik/ipuçlu sonuç."""
    results = tool_summary(trace)
    return (
        nudged
        or len(results) >= RISKY_TOOL_CALLS
        or any(item.get("error") or item.get("truncated") or item.get("hint") for item in results)
    )


def request_payload(question: str, answer: str, trace: list[dict]) -> str:
    summary = tool_summary(trace)
    return json.dumps(
        {"question": question[:500], "answer": answer[:1500], "tools": summary,
         "recoveredAfterError": recovered_after_error(summary)},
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
