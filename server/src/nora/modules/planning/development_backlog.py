import hashlib
import json
import logging
import os
import re
import time
import uuid
from datetime import date, datetime
from pathlib import Path

from nora.platform.config import WORKSPACE_DIR


LOGGER = logging.getLogger(__name__)
DEFAULT_REVIEW_DIR = WORKSPACE_DIR / "agentic_reviews"
IDEA_FILE_PATTERN = re.compile(
    r"^(?P<date>\d{4}-\d{2}-\d{2})-(?P<sequence>\d{2,})-review$"
)
# fikir-tekillestir birleşik dosyaları; okunur (tekrar kontrolü, gece incelemesi) ama yeni numara üretmez.
MERGED_IDEA_FILE_PATTERN = re.compile(r"^\d{4}-\d{2}-\d{2}-\d{3}-adet(?:-\d+)?$")
METADATA_PATTERN = re.compile(r"^<!-- nora-idea: (.+) -->\n", re.MULTILINE)
DESCRIPTION_START = "<!-- nora-idea-description:begin -->"
DESCRIPTION_END = "<!-- nora-idea-description:end -->"
REVIEW_START = "<!-- nora-idea-review:begin -->"
REVIEW_END = "<!-- nora-idea-review:end -->"
IDEA_STATUSES = {"OPEN", "REVIEWED", "SKIPPED", "DONE", "BLOCKED"}
REVIEW_STATUSES = {"COMPLETED", "SKIPPED", "FAILED"}
RESERVED_MARKERS = (
    DESCRIPTION_START,
    DESCRIPTION_END,
    REVIEW_START,
    REVIEW_END,
)


class DevelopmentIdeaStore:
    """Stores ideas and their review state only in individual Markdown files."""

    def __init__(self, review_dir: Path | str | None = None):
        self.review_dir = Path(review_dir) if review_dir else DEFAULT_REVIEW_DIR
        self.review_dir.mkdir(parents=True, exist_ok=True)

    def add_idea(
        self,
        title: str,
        description: str,
        source: str = "conversation",
        *,
        created_on: str | None = None,
        model_name: str | None = None,
    ) -> dict:
        clean_title = " ".join(
            self._bounded_text(title, "Fikir başlığı", 200).split()
        )
        clean_description = self._bounded_text(
            description,
            "Fikir açıklaması",
            4000,
        )
        clean_source = self._bounded_text(source, "Kaynak", 80)
        clean_model = (
            self._bounded_text(model_name, "Model", 120)
            if model_name is not None
            else None
        )
        if any(marker in clean_description for marker in RESERVED_MARKERS):
            raise ValueError("Fikir açıklaması contains a reserved Markdown marker")

        run_date = created_on or datetime.now().astimezone().date().isoformat()
        try:
            if date.fromisoformat(run_date).isoformat() != run_date:
                raise ValueError
        except ValueError as error:
            raise ValueError("Fikir tarihi YYYY-MM-DD biçiminde olmalıdır") from error

        fingerprint = hashlib.sha256(
            f"{clean_title.casefold()}\n{clean_description.casefold()}".encode("utf-8")
        ).hexdigest()[:24]
        for existing in self._read_ideas():
            if existing["fingerprint"] == fingerprint:
                return {
                    **self._public_idea(existing),
                    "created": False,
                    "duplicate": True,
                }

        now = time.time()
        sequence = -1
        for path in self.review_dir.iterdir():
            match = IDEA_FILE_PATTERN.fullmatch(path.stem)
            if match and match.group("date") == run_date:
                sequence = max(sequence, int(match.group("sequence")))
        sequence += 1
        while True:
            idea_id = f"{run_date}-{sequence:02d}-review"
            target = self.review_dir / f"{idea_id}.md"
            metadata = {
                "id": idea_id,
                "status": "OPEN",
                "source": clean_source,
                "generation_model": clean_model,
                "created_at": now,
                "updated_at": now,
                "fingerprint": fingerprint,
                "last_review_date": None,
                "last_reviewed_at": None,
                "last_review_status": None,
                "review_model": None,
                "review_attempt_count": 0,
                "review_error_type": None,
            }
            content = self._render_file(
                metadata,
                clean_title,
                clean_description,
                "",
            )
            try:
                self._create_exclusive(target, content)
            except FileExistsError:
                sequence += 1
                continue
            created = self._read_idea(target)
            return {
                **self._public_idea(created),
                "created": True,
                "duplicate": False,
            }

    def all_ideas(self, limit: int | None = 100) -> list[dict]:
        ideas = sorted(
            self._read_ideas(),
            key=lambda idea: (idea["created_at"], idea["id"]),
            reverse=True,
        )
        if limit is None:
            return ideas
        bounded_limit = max(1, min(int(limit), 500))
        return [self._public_idea(idea) for idea in ideas[:bounded_limit]]

    def open_ideas(self, limit: int = 5) -> list[dict]:
        bounded_limit = max(1, min(int(limit), 10))
        ideas = [
            idea
            for idea in self._read_ideas()
            if idea["status"] == "OPEN"
        ]
        ideas.sort(key=lambda idea: (idea["created_at"], idea["id"]))
        return [self._public_idea(idea) for idea in ideas[:bounded_limit]]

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
        if status not in REVIEW_STATUSES:
            raise ValueError("Invalid idea review status")
        if not isinstance(report, str) or not report.strip():
            raise ValueError("Review report cannot be empty")
        selected_ids = list(dict.fromkeys(idea_ids or []))
        if not selected_ids:
            return

        ideas_by_id = {idea["id"]: idea for idea in self._read_ideas()}
        missing_ids = [idea_id for idea_id in selected_ids if idea_id not in ideas_by_id]
        if missing_ids:
            raise ValueError("Review refers to a Markdown idea file that does not exist")

        reviewed_at = time.time()
        for idea_id in selected_ids:
            idea = ideas_by_id[idea_id]
            metadata = dict(idea["metadata"])
            metadata.update(
                {
                    "updated_at": reviewed_at,
                    "last_review_date": run_date,
                    "last_reviewed_at": reviewed_at,
                    "last_review_status": status,
                    "review_model": model_name,
                    "review_attempt_count": max(0, int(attempt_count)),
                    "review_error_type": error_type,
                    "review_terminal": bool(terminal),
                }
            )
            if status == "COMPLETED":
                metadata["status"] = "REVIEWED"
            elif status == "SKIPPED":
                metadata["status"] = "SKIPPED"
            self._replace_file(
                idea["path"],
                self._render_file(
                    metadata,
                    idea["title"],
                    idea["description"],
                    report,
                ),
            )

    def review_for_date(self, run_date: str) -> dict | None:
        reviewed = [
            idea
            for idea in self._read_ideas()
            if idea["last_review_date"] == run_date
        ]
        if not reviewed:
            return None
        reviewed.sort(
            key=lambda idea: (idea["last_reviewed_at"] or 0, idea["id"]),
            reverse=True,
        )
        return self._review_summary(reviewed[0], idea_count=len(reviewed))

    def latest_review(self) -> dict | None:
        reviewed = [
            idea
            for idea in self._read_ideas()
            if idea["last_reviewed_at"] is not None
        ]
        if not reviewed:
            return None
        latest = max(
            reviewed,
            key=lambda idea: (idea["last_reviewed_at"], idea["id"]),
        )
        return self._review_summary(latest, idea_count=1)

    def review_history(self, limit: int = 10) -> list[dict]:
        bounded_limit = max(1, min(int(limit), 30))
        ideas = sorted(
            self._read_ideas(),
            key=lambda idea: (idea["updated_at"], idea["id"]),
            reverse=True,
        )
        return [
            self._review_summary(idea, idea_count=1)
            for idea in ideas[:bounded_limit]
        ]

    def open_count(self) -> int:
        return sum(idea["status"] == "OPEN" for idea in self._read_ideas())

    def _read_ideas(self) -> list[dict]:
        ideas = []
        if not self.review_dir.is_dir():
            return ideas
        for path in self.review_dir.iterdir():
            if not path.is_file() or not (
                IDEA_FILE_PATTERN.fullmatch(path.stem)
                or MERGED_IDEA_FILE_PATTERN.fullmatch(path.stem)
            ):
                continue
            try:
                ideas.append(self._read_idea(path))
            except ValueError:
                if not MERGED_IDEA_FILE_PATTERN.fullmatch(path.stem):
                    raise
                # elle/araçla birleştirilmiş bozuk dosya tüm fikir deposunu durdurmasın
                LOGGER.warning("Merged idea file skipped (invalid metadata): %s", path.name)
        return ideas

    @staticmethod
    def _read_idea(path: Path) -> dict:
        content = path.read_text(encoding="utf-8")
        metadata_match = METADATA_PATTERN.match(content)
        if not metadata_match:
            raise ValueError(f"Idea Markdown metadata is invalid: {path.name}")
        try:
            metadata = json.loads(metadata_match.group(1))
        except json.JSONDecodeError as error:
            raise ValueError(f"Idea Markdown metadata is invalid: {path.name}") from error
        if (
            not isinstance(metadata, dict)
            or metadata.get("id") != path.stem
            or metadata.get("status") not in IDEA_STATUSES
        ):
            raise ValueError(f"Idea Markdown metadata is invalid: {path.name}")
        metadata.setdefault("generation_model", None)

        body = content[metadata_match.end():]
        title_match = re.search(r"^# (.+)$", body, re.MULTILINE)
        description = DevelopmentIdeaStore._extract_section(
            body,
            DESCRIPTION_START,
            DESCRIPTION_END,
            path.name,
        )
        report = DevelopmentIdeaStore._extract_section(
            body,
            REVIEW_START,
            REVIEW_END,
            path.name,
        )
        if not title_match:
            raise ValueError(f"Idea Markdown title is missing: {path.name}")
        title = title_match.group(1).strip()
        if not title or not isinstance(description, str):
            raise ValueError(f"Idea Markdown content is invalid: {path.name}")
        return {
            **metadata,
            "metadata": metadata,
            "title": title,
            "description": description,
            "report": report,
            "filename": path.name,
            "path": path,
        }

    @staticmethod
    def _extract_section(
        content: str,
        start_marker: str,
        end_marker: str,
        filename: str,
    ) -> str:
        start = content.find(start_marker)
        if start < 0:
            raise ValueError(f"Idea Markdown section is missing: {filename}")
        start += len(start_marker)
        end = content.find(end_marker, start)
        if end < 0:
            raise ValueError(f"Idea Markdown section is incomplete: {filename}")
        return content[start:end].strip()

    @staticmethod
    def _render_file(
        metadata: dict,
        title: str,
        description: str,
        report: str,
    ) -> str:
        encoded_metadata = json.dumps(
            metadata,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        )
        clean_report = report
        for marker in RESERVED_MARKERS:
            clean_report = clean_report.replace(marker, html_escape_comment(marker))
        rendered_report = clean_report.strip() or "_Henüz değerlendirilmedi._"
        model_line = (
            f"**Üreten model:** `{metadata['generation_model']}` · "
            if metadata.get("generation_model")
            else ""
        )
        return (
            f"<!-- nora-idea: {encoded_metadata} -->\n"
            f"# {title}\n\n"
            f"**ID:** `{metadata['id']}` · "
            f"**Durum:** {metadata['status']} · "
            f"{model_line}"
            f"**Kaynak:** {metadata['source']}\n\n"
            "## Fikir\n\n"
            f"{DESCRIPTION_START}\n"
            f"{description.strip()}\n"
            f"{DESCRIPTION_END}\n\n"
            "## Son değerlendirme\n\n"
            f"{REVIEW_START}\n"
            f"{rendered_report}\n"
            f"{REVIEW_END}\n"
        )

    @staticmethod
    def _create_exclusive(path: Path, content: str) -> None:
        temporary = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
        try:
            with temporary.open("x", encoding="utf-8", newline="\n") as handle:
                handle.write(content)
                handle.flush()
                os.fsync(handle.fileno())
            os.link(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)

    @staticmethod
    def _replace_file(path: Path, content: str) -> None:
        temporary = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
        try:
            with temporary.open("x", encoding="utf-8", newline="\n") as handle:
                handle.write(content)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)

    @staticmethod
    def _review_summary(idea: dict, *, idea_count: int) -> dict:
        model_name = idea.get("review_model")
        status = idea.get("last_review_status") or idea["status"]
        report = idea["report"]
        if not idea.get("last_review_status"):
            report = f"## Fikir\n\n{idea['description']}"
        return {
            "run_date": idea.get("last_review_date") or idea["id"][:10],
            "status": status,
            "report": report,
            "model_name": model_name,
            "idea_count": idea_count,
            "completed_at": (
                idea.get("last_reviewed_at") or idea["updated_at"]
            ),
            "attempt_count": idea.get("review_attempt_count", 0),
            "provider": (
                "gemini" if str(model_name or "").startswith("gemini-")
                else "anthropic" if model_name else None
            ),
            "error_type": idea.get("review_error_type"),
            "review_status": idea.get("last_review_status"),
            "idea_model": idea.get("generation_model"),
            "terminal_at": (
                idea.get("last_reviewed_at")
                if idea.get("review_terminal")
                else None
            ),
            "ideas": [
                {
                    "id": idea["id"],
                    "title": idea["title"],
                    "source": idea["source"],
                }
            ],
            "source": idea["source"],
            "idea_status": idea["status"],
            "description": idea["description"],
            "filename": idea["filename"],
            "created_at": idea["created_at"],
            "updated_at": idea["updated_at"],
        }

    @staticmethod
    def _public_idea(idea: dict) -> dict:
        return {
            key: idea[key]
            for key in (
                "id",
                "title",
                "description",
                "source",
                "generation_model",
                "status",
                "created_at",
                "updated_at",
                "filename",
                "report",
            )
            if key in idea
        }

    @staticmethod
    def _bounded_text(value: str, label: str, limit: int) -> str:
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"{label} boş olamaz")
        result = value.strip()
        if len(result) > limit:
            raise ValueError(f"{label} {limit} karakteri aşamaz")
        return result


def html_escape_comment(value: str) -> str:
    return value.replace("<", "&lt;").replace(">", "&gt;")
