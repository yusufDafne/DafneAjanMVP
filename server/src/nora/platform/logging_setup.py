"""Süreç logları: Görev Zamanlayıcı stdout'u kaybettiği için dönen dosyaya yazılır.

Loglara e-posta gövdesi, hücre değeri ve gizli bilgi yazılmaz (mevcut kural).
"""
import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path

from nora.platform.config import WORKSPACE_DIR

MAX_BYTES = 10 * 1024 * 1024
BACKUP_COUNT = 5
# uvicorn kendi logger'larında propagate=False kullanır; aynı dosyaya düşmeleri için ayrıca bağlanır.
_EXTRA_LOGGERS = ("uvicorn", "uvicorn.access")


def configure_logging(component: str, log_dir: Path | None = None) -> Path:
    """`<workspace>/logs/<component>.log`; tekrar çağrılınca handler çoğalmaz."""
    log_dir = Path(log_dir or WORKSPACE_DIR / "logs")
    log_dir.mkdir(parents=True, exist_ok=True)
    path = (log_dir / f"{component}.log").resolve()
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    # Tek handler örneği paylaşılır: aynı dosyada iki handler Windows'ta dönüşte çakışır.
    handler = next((h for h in root.handlers if getattr(h, "baseFilename", None) == str(path)), None)
    if handler is None:
        handler = RotatingFileHandler(path, maxBytes=MAX_BYTES, backupCount=BACKUP_COUNT, encoding="utf-8")
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
    extra = [logger for logger in map(logging.getLogger, _EXTRA_LOGGERS) if not logger.propagate]
    for logger in (root, *extra):
        if handler not in logger.handlers:
            logger.addHandler(handler)
    if not any(isinstance(h, logging.StreamHandler) and not isinstance(h, logging.FileHandler)
               for h in root.handlers):
        root.addHandler(logging.StreamHandler())
    return path
