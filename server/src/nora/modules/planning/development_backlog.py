import hashlib
import sqlite3
import time
from contextlib import closing
from pathlib import Path

from nora.platform.config import DATABASE_PATH, PROJECT_ROOT


ROOT = PROJECT_ROOT
DEFAULT_BACKLOG_DB = DATABASE_PATH

DEFAULT_IDEAS = (
    (
        "ui-markdown-rendering",
        "Sohbet arayüzünde Markdown gösterimini düzeltme",
        "Yanıtlardaki çift yıldızlı kalın metin işaretleri arayüzde ham görünüyor; "
        "güvenli Markdown gösterimi veya eşdeğer biçimlendirme değerlendirilmeli.",
    ),
    (
        "spreadsheet-header-index",
        "Tablo kolon başlıkları için yerel anlam indeksi",
        "İzinli tabloların kolon başlıklarını ve doğrulanmış anlamlarını yerel "
        "SQLite indeksinde önbelleğe alarak analizleri hızlandır; kaynak değişince "
        "indeksi yenile ve kaynak başlıklarıyla doğrula.",
    ),
    (
        "adaptive-agent-personality",
        "Duruma ve kişiye uyumlu ajan karakteri",
        "Ciddiyet ve hitap tonunu bağlama ve doğrulanmış kurum içi/dışı kişi "
        "bilgisine göre seç; rastgele kişilik davranışlarını ayrıca operatör "
        "tasarımına bırak.",
    ),
    (
        "gmail-inbound-interaction",
        "Gelen e-posta konuşma kanalını tasarlama",
        "Gmail polling ile Pub/Sub push/webhook seçeneklerini gecikme, kota, "
        "kurulum ve güvenlik açısından karşılaştır. Gönderici kimliğini, kurum "
        "ilişkisini ve e-posta talimatlarını güvenilmeyen girdi olarak ele al.",
    ),
    (
        "adaptive-gmail-polling",
        "E-posta geliş sıklığına göre polling aralığını dinamikleştirme",
        "Gelen ileti sayısı ve geliş zamanlarını gövde içeriği saklamadan ölç; "
        "hareketli zaman pencereleriyle polling sıklığını kota sınırları içinde "
        "uyarla. Minimum/maksimum aralığı, düşük trafik davranışını, hata geri "
        "çekilmesini ve sohbet isteklerinden bağımsız arka plan çalışmasını "
        "belirle; ölçülebilir gecikme/kota testleri ekle.",
    ),
    (
        "technical-research-escalation",
        "Teknik araştırma ve üst akla yükseltme",
        "Ajanın güncel teknik bilgiye ihtiyaç duyduğunda kaynaklı araştırma "
        "yapmasını; güven düzeyi düşükse Yusuf'a araştırma talebi sunup "
        "doğrulanmış bilgiyi ajana eklemesini tasarla.",
    ),
    (
        "secure-user-authentication",
        "Güvenli kullanıcı kimlik doğrulaması",
        "İleride kullanıcı adı/şifre özelliği eklenebilir. Şifreleri düz metin "
        "saklama; Argon2id gibi standart parola hash'i, oturum güvenliği ve "
        "yetkilendirme seçeneklerini değerlendir.",
    ),
)


class DevelopmentIdeaStore:
    def __init__(self, db_path: Path | str | None = None):
        self.db_path = Path(db_path) if db_path else DEFAULT_BACKLOG_DB
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            connection.execute("PRAGMA journal_mode=WAL")
            with connection:
                connection.execute(
                    """
                    CREATE TABLE IF NOT EXISTS development_ideas (
                        id TEXT PRIMARY KEY,
                        title TEXT NOT NULL,
                        description TEXT NOT NULL,
                        source TEXT NOT NULL,
                        status TEXT NOT NULL DEFAULT 'OPEN'
                            CHECK(status IN ('OPEN', 'REVIEWED', 'DONE', 'BLOCKED')),
                        created_at REAL NOT NULL,
                        updated_at REAL NOT NULL
                    )
                    """
                )
                connection.execute(
                    """
                    CREATE TABLE IF NOT EXISTS nightly_reviews (
                        run_date TEXT PRIMARY KEY,
                        status TEXT NOT NULL,
                        report TEXT NOT NULL,
                        model_name TEXT,
                        idea_count INTEGER NOT NULL,
                        completed_at REAL NOT NULL,
                        attempt_count INTEGER NOT NULL DEFAULT 0,
                        provider TEXT,
                        error_type TEXT,
                        terminal_at REAL
                    )
                    """
                )
                for statement in (
                    "ALTER TABLE nightly_reviews ADD COLUMN attempt_count INTEGER NOT NULL DEFAULT 0",
                    "ALTER TABLE nightly_reviews ADD COLUMN provider TEXT",
                    "ALTER TABLE nightly_reviews ADD COLUMN error_type TEXT",
                    "ALTER TABLE nightly_reviews ADD COLUMN terminal_at REAL",
                ):
                    try:
                        connection.execute(statement)
                    except sqlite3.OperationalError:
                        pass
                connection.execute(
                    """
                    CREATE TABLE IF NOT EXISTS nightly_review_ideas (
                        run_date TEXT NOT NULL,
                        idea_id TEXT NOT NULL,
                        PRIMARY KEY (run_date, idea_id),
                        FOREIGN KEY (run_date) REFERENCES nightly_reviews(run_date),
                        FOREIGN KEY (idea_id) REFERENCES development_ideas(id)
                    )
                    """
                )
                connection.execute(
                    "CREATE INDEX IF NOT EXISTS idx_development_ideas_status "
                    "ON development_ideas (status, created_at)"
                )
                now = time.time()
                connection.executemany(
                    """
                    INSERT OR IGNORE INTO development_ideas
                        (id, title, description, source, status, created_at, updated_at)
                    VALUES (?, ?, ?, 'operator-request', 'OPEN', ?, ?)
                    """,
                    (
                        (idea_id, title, description, now, now)
                        for idea_id, title, description in DEFAULT_IDEAS
                    ),
                )

    def add_idea(self, title: str, description: str, source: str = "conversation") -> dict:
        clean_title = self._bounded_text(title, "Fikir başlığı", 200)
        clean_description = self._bounded_text(description, "Fikir açıklaması", 4000)
        clean_source = self._bounded_text(source, "Kaynak", 80)
        fingerprint = hashlib.sha256(
            f"{clean_title.casefold()}\n{clean_description.casefold()}".encode("utf-8")
        ).hexdigest()[:24]
        idea_id = f"idea-{fingerprint}"
        now = time.time()

        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            connection.row_factory = sqlite3.Row
            with connection:
                connection.execute(
                    """
                    INSERT OR IGNORE INTO development_ideas
                        (id, title, description, source, status, created_at, updated_at)
                    VALUES (?, ?, ?, ?, 'OPEN', ?, ?)
                    """,
                    (idea_id, clean_title, clean_description, clean_source, now, now),
                )
                row = connection.execute(
                    """
                    SELECT id, title, description, source, status, created_at
                    FROM development_ideas WHERE id = ?
                    """,
                    (idea_id,),
                ).fetchone()
        return dict(row)

    def open_ideas(self, limit: int = 5) -> list[dict]:
        bounded_limit = max(1, min(int(limit), 10))
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            connection.row_factory = sqlite3.Row
            rows = connection.execute(
                """
                SELECT id, title, description, source, created_at
                FROM development_ideas
                WHERE status = 'OPEN'
                ORDER BY created_at, id
                LIMIT ?
                """,
                (bounded_limit,),
            ).fetchall()
        return [dict(row) for row in rows]

    def record_review(
        self,
        run_date: str,
        status: str,
        report: str,
        model_name: str | None = None,
        idea_ids: list[str] | None = None,
        attempt_count: int = 0,
        provider: str | None = None,
        error_type: str | None = None,
        terminal: bool = False,
    ) -> None:
        if status not in {"COMPLETED", "SKIPPED", "FAILED"}:
            raise ValueError("Invalid nightly review status")
        bounded_report = str(report or "").strip()[:20000]
        selected_ids = list(dict.fromkeys(idea_ids or []))
        now = time.time()

        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            connection.execute("BEGIN IMMEDIATE")
            try:
                connection.execute(
                    """
                    INSERT INTO nightly_reviews
                        (run_date, status, report, model_name, idea_count, completed_at,
                         attempt_count, provider, error_type, terminal_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(run_date) DO UPDATE SET
                        status = excluded.status,
                        report = excluded.report,
                        model_name = excluded.model_name,
                        idea_count = excluded.idea_count,
                        completed_at = excluded.completed_at,
                        attempt_count = excluded.attempt_count,
                        provider = excluded.provider,
                        error_type = excluded.error_type,
                        terminal_at = excluded.terminal_at
                    """,
                    (
                        run_date,
                        status,
                        bounded_report,
                        model_name,
                        len(selected_ids),
                        now,
                        max(0, int(attempt_count)),
                        provider,
                        error_type,
                        now if terminal else None,
                    ),
                )
                connection.execute(
                    "DELETE FROM nightly_review_ideas WHERE run_date = ?",
                    (run_date,),
                )
                connection.executemany(
                    """
                    INSERT INTO nightly_review_ideas (run_date, idea_id)
                    VALUES (?, ?)
                    """,
                    ((run_date, idea_id) for idea_id in selected_ids),
                )
                if status == "COMPLETED":
                    connection.executemany(
                        """
                        UPDATE development_ideas
                        SET status = 'REVIEWED', updated_at = ?
                        WHERE id = ? AND status = 'OPEN'
                        """,
                        ((now, idea_id) for idea_id in selected_ids),
                    )
                connection.commit()
            except Exception:
                connection.rollback()
                raise

    def review_for_date(self, run_date: str) -> dict | None:
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            connection.row_factory = sqlite3.Row
            row = connection.execute(
                """
                SELECT run_date, status, report, model_name, idea_count, completed_at,
                       attempt_count, provider, error_type, terminal_at
                FROM nightly_reviews WHERE run_date = ?
                """,
                (run_date,),
            ).fetchone()
        return dict(row) if row else None

    def latest_review(self) -> dict | None:
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            connection.row_factory = sqlite3.Row
            row = connection.execute(
                """
                SELECT run_date, status, report, model_name, idea_count, completed_at,
                       attempt_count, provider, error_type, terminal_at
                FROM nightly_reviews ORDER BY run_date DESC LIMIT 1
                """
            ).fetchone()
        return dict(row) if row else None

    def review_history(self, limit: int = 10) -> list[dict]:
        bounded_limit = max(1, min(int(limit), 30))
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            connection.row_factory = sqlite3.Row
            reviews = connection.execute(
                """
                SELECT run_date, status, report, model_name, idea_count, completed_at,
                       attempt_count, provider, error_type, terminal_at
                FROM nightly_reviews
                ORDER BY completed_at DESC, run_date DESC
                LIMIT ?
                """,
                (bounded_limit,),
            ).fetchall()
            result = []
            for review in reviews:
                ideas = connection.execute(
                    """
                    SELECT i.id, i.title, i.source
                    FROM nightly_review_ideas r
                    JOIN development_ideas i ON i.id = r.idea_id
                    WHERE r.run_date = ?
                    ORDER BY i.created_at, i.id
                    """,
                    (review["run_date"],),
                ).fetchall()
                result.append(
                    {
                        **dict(review),
                        "ideas": [dict(idea) for idea in ideas],
                    }
                )
        return result

    def open_count(self) -> int:
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            row = connection.execute(
                "SELECT COUNT(*) FROM development_ideas WHERE status = 'OPEN'"
            ).fetchone()
        return int(row[0])

    @staticmethod
    def _bounded_text(value: str, label: str, limit: int) -> str:
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"{label} boş olamaz")
        result = value.strip()
        if len(result) > limit:
            raise ValueError(f"{label} {limit} karakteri aşamaz")
        return result
