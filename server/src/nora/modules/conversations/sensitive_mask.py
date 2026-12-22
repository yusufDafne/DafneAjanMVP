"""Araç sonuçlarındaki kişisel veriyi model bağlamına girmeden yerelde maskeler (KVKK).

T.C. kimlik no ve IBAN sağlama algoritmasıyla doğrulanır; böylece rastgele 11 haneli tutar veya kod
maskelenmez. Telefon yalnızca belirgin Türkiye biçimleriyle (+90…, 05xx…) tanınır. Ağ çağrısı yok.
GAS `sheets.table.*` zaten hassas başlıklı sütunları çıkarır; bu katman başlığı olmayan ya da başka
araçtan gelen hücreleri de kapsar.
"""
import re

# Ondalık/binlik ayracın parçası olan rakamlar (12.345678901 gibi) eşleşmez; noktalama sonrası serbest.
EDGE_BEFORE, EDGE_AFTER = r"(?<!\d)(?<!\d[.,])", r"(?!\d|[.,]\d)"
TCKN = re.compile(EDGE_BEFORE + r"[1-9]\d{10}" + EDGE_AFTER)
IBAN = re.compile(r"\bTR\d{2}(?:\s?\d{4}){5}\s?\d{2}\b", re.IGNORECASE)
PHONE = re.compile(
    EDGE_BEFORE + r"(?:\+90[\s-]?\(?[2-5]\d{2}\)?|\(?0[\s-]?5\d{2}\)?)[\s-]?\d{3}[\s-]?\d{2}[\s-]?\d{2}" + EDGE_AFTER
)


def _valid_tckn(digits: str) -> bool:
    d = [int(c) for c in digits]
    tenth = ((sum(d[0:9:2]) * 7) - sum(d[1:8:2])) % 10
    return d[9] == tenth and d[10] == sum(d[:10]) % 10


def _valid_iban(text: str) -> bool:
    compact = re.sub(r"\s", "", text).upper()
    rearranged = compact[4:] + compact[:4]
    numeric = "".join(str(int(c, 36)) for c in rearranged)
    return int(numeric) % 97 == 1


def mask_text(text: str) -> tuple[str, int]:
    count = 0

    def replace(label, validator=None):
        def inner(match: re.Match) -> str:
            nonlocal count
            if validator and not validator(match.group(0)):
                return match.group(0)
            count += 1
            return f"[gizli:{label}]"
        return inner

    text = IBAN.sub(replace("IBAN", _valid_iban), text)
    text = TCKN.sub(replace("TCKN", _valid_tckn), text)
    text = PHONE.sub(replace("telefon"), text)
    return text, count


def mask_sensitive(value):
    """dict/list/str içinde gezerek maskeler; (yeni değer, maskelenen adet). Sayı türleri de kontrol edilir."""
    if isinstance(value, str):
        return mask_text(value)
    if isinstance(value, bool) or value is None or isinstance(value, float):
        return value, 0
    if isinstance(value, int):
        masked, count = mask_text(str(value))
        return (masked if count else value), count
    if isinstance(value, dict):
        total, out = 0, {}
        for key, item in value.items():
            out[key], n = mask_sensitive(item)
            total += n
        return out, total
    if isinstance(value, (list, tuple)):
        total, out = 0, []
        for item in value:
            masked, n = mask_sensitive(item)
            out.append(masked)
            total += n
        return out, total
    return value, 0
