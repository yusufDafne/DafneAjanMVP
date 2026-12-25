"""Çakışma kaydı (`CAKISMALAR.md`, operatör kararı 2026-12-25): gece fikir döngüsü bağlayıcı kararlara danışır.

Yalnızca "## Bağlayıcı kararlar" bölümündeki `- ` satırları okunur. Dosya operatör ve geliştirme
oturumlarınca yazılır (güvenilir), yine de boyut sınırlanır. Dosya yoksa döngü eskisi gibi çalışır.
"""
from pathlib import Path

from nora.platform.config import PROJECT_ROOT

REGISTER_PATH = PROJECT_ROOT / "CAKISMALAR.md"
MAX_DECISIONS = 30
MAX_CHARS = 300


def binding_decisions(path: Path = REGISTER_PATH) -> list[str]:
    try:
        lines = Path(path).read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    decisions, inside = [], False
    for line in lines:
        if line.startswith("## "):
            inside = line.strip() == "## Bağlayıcı kararlar"
            continue
        if inside and line.startswith("- "):
            decisions.append(line[2:].strip()[:MAX_CHARS])
    return decisions[:MAX_DECISIONS]


def prompt_block(path: Path = REGISTER_PATH) -> str:
    decisions = binding_decisions(path)
    if not decisions:
        return ""
    numbered = " ".join(f"({index}) {text}" for index, text in enumerate(decisions, start=1))
    return (
        " Operatörün bağlayıcı kararları (CAKISMALAR.md): bunlarla çelişen fikir ya da plan önerme; "
        f"bir fikir bunlardan biriyle çelişiyorsa bunu açıkça belirt. {numbered}"
    )
