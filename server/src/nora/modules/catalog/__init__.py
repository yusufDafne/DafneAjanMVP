"""Kök 03/11: paylaşılan kaynakların kataloğu ve admin'in verdiği sistem şeması."""
import re

_FOLD = str.maketrans("ıİşŞğĞüÜöÖçÇâÂîÎûÛ", "iissgguuooccaaiiuu")


def fold(text: str) -> str:
    """Türkçe katlama: küçük harf, aksansız, harf/rakam dışı boşluk."""
    folded = str(text or "").translate(_FOLD).casefold()
    return re.sub(r"[^a-z0-9]+", " ", folded).strip()


def tokens(text: str) -> set[str]:
    return {token for token in fold(text).split() if len(token) > 1}
