import hashlib
import json
import sqlite3
import time
from contextlib import closing
from pathlib import Path
from typing import Any

from nora.platform.config import DATABASE_PATH
from nora.platform.database.migrations import migrate_database


MAX_PROFILE_JSON_CHARS = 100_000
MAX_SOURCE_CONTEXT_JSON_CHARS = 200_000
MAX_COLUMN_CONTEXT_CHARS = 600
MAX_TAB_CONTEXT_CHARS = 24_000
MAX_SOURCE_CONTEXT_CHARS = 12_000
MAX_AI_NOTE_CHARS = 2_400
MAX_AI_NOTE_JSON_CHARS = 8_000


def _json_text(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _fingerprint(value: Any) -> str:
    return hashlib.sha256(_json_text(value).encode("utf-8")).hexdigest()


def _source_profile_fingerprint(
    source_context: dict,
    profiles: list[tuple[str, str]],
) -> str:
    return _fingerprint({
        "displayName": source_context.get("displayName"),
        "description": source_context.get("description"),
        "tabs": source_context.get("tabs", []),
        "profiles": sorted(profiles),
    })


def _bounded_text(value: object, limit: int, field: str) -> str:
    if not isinstance(value, str) or len(value) > limit:
        raise ValueError(f"{field} geçersiz veya uzunluk sınırını aşıyor")
    return value


def _validate_ai_note(
    value: object,
    expected_name: str,
    allowed_headers: set[str] | None = None,
) -> tuple[dict, str, str]:
    if not isinstance(value, dict) or value.get("name") != expected_name:
        raise ValueError("AI keşif notu beklenen kaynakla eşleşmiyor")
    purpose = _bounded_text(value.get("purpose"), 400, "AI amaç notu")
    note = _bounded_text(value.get("note"), 1200, "AI bağlam notu")
    priority = value.get("priority")
    if priority not in {"low", "review", "high"}:
        raise ValueError("AI öncelik değeri geçersiz")
    confidence = value.get("confidence")
    if (
        isinstance(confidence, bool)
        or not isinstance(confidence, (int, float))
        or not 0 <= confidence <= 1
    ):
        raise ValueError("AI güven değeri 0 ile 1 arasında olmalıdır")
    review_after_days = value.get("reviewAfterDays")
    if (
        isinstance(review_after_days, bool)
        or not isinstance(review_after_days, int)
        or not 1 <= review_after_days <= 90
    ):
        raise ValueError("AI yeniden kontrol aralığı 1-90 gün olmalıdır")
    context_char_budget = value.get("contextCharBudget")
    if (
        isinstance(context_char_budget, bool)
        or not isinstance(context_char_budget, int)
    ):
        raise ValueError("AI bağlam boyutu geçersiz")
    context_char_budget = min(max(context_char_budget, 200), MAX_AI_NOTE_CHARS)
    key_fields = value.get("keyFields")
    column_notes = value.get("columnNotes", [])
    caveats = value.get("caveats")
    if (
        not isinstance(key_fields, list)
        or len(key_fields) > 8
        or not isinstance(column_notes, list)
        or len(column_notes) > 8
        or not isinstance(caveats, list)
        or len(caveats) > 8
    ):
        raise ValueError("AI alan veya uyarı listesi geçersiz")
    clean_key_fields = []
    for field in key_fields:
        clean_field = _bounded_text(field, 160, "AI önemli alan")
        if allowed_headers is not None and clean_field not in allowed_headers:
            raise ValueError("AI önemli alanı mevcut kolon başlıklarında bulunamadı")
        clean_key_fields.append(clean_field)
    clean_column_notes = []
    for raw_column_note in column_notes:
        if not isinstance(raw_column_note, dict):
            raise ValueError("AI kolon notu nesne olmalıdır")
        header = _bounded_text(
            raw_column_note.get("header"),
            160,
            "AI kolon başlığı",
        )
        column_note = _bounded_text(
            raw_column_note.get("note"),
            240,
            "AI kolon notu",
        )
        column_priority = raw_column_note.get("priority")
        if (
            allowed_headers is None
            or header not in allowed_headers
            or column_priority not in {"low", "review", "high"}
        ):
            raise ValueError("AI kolon notu profilli başlıkla eşleşmiyor")
        clean_column_notes.append({
            "header": header,
            "note": column_note,
            "priority": column_priority,
        })
    clean_caveats = [
        _bounded_text(item, 240, "AI uyarısı")
        for item in caveats
    ]
    clean = {
        "name": expected_name,
        "purpose": purpose,
        "note": note,
        "keyFields": clean_key_fields,
        "columnNotes": clean_column_notes,
        "caveats": clean_caveats,
        "priority": priority,
        "confidence": round(float(confidence), 4),
        "reviewAfterDays": review_after_days,
        "contextCharBudget": context_char_budget,
    }
    note_text = " ".join(
        part
        for part in (
            purpose,
            note,
            (
                "Önemli alanlar: " + ", ".join(clean_key_fields) + "."
                if clean_key_fields
                else ""
            ),
            *[
                f"Kolon {item['header']}: {item['note']}"
                for item in clean_column_notes
            ],
            (
                "Dikkat: " + " ".join(clean_caveats)
                if clean_caveats
                else ""
            ),
        )
        if part
    )[:context_char_budget]
    note_json = _json_text(clean)
    if len(note_json) > MAX_AI_NOTE_JSON_CHARS:
        raise ValueError("AI keşif notu SQLite sınırını aşıyor")
    return clean, note_json, note_text


def _rate(value: object) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError("Profil oranı geçersiz")
    result = float(value)
    if not 0 <= result <= 1:
        raise ValueError("Profil oranı 0 ile 1 arasında olmalıdır")
    return round(result, 4)


def column_context_text(column: dict) -> str:
    header = str(column.get("header") or "").strip() or "başlıksız kolon"
    inferred_type = str(column.get("inferredType") or "unknown")
    empty_rate = _rate(column.get("emptyRate", 0))
    error_rate = _rate(column.get("errorRate", 0))
    mixed = bool(column.get("mixedTypes"))
    description = (
        f"{header[:200]}: tür={inferred_type}"
        f"{' (karma)' if mixed else ''}, boş=%{empty_rate * 100:.1f}, "
        f"hata=%{error_rate * 100:.1f}."
    )
    return description[:MAX_COLUMN_CONTEXT_CHARS]


def build_tab_context(tab_name: str, profile: dict) -> str:
    columns = profile.get("columns", [])
    details = [
        column_context_text(column)
        for column in columns
        if isinstance(column, dict)
    ]
    sampled_rows = int(profile.get("sampledRows", 0))
    blank_rows = int(profile.get("blankRows", 0))
    blank_rate = (
        blank_rows / sampled_rows
        if sampled_rows
        else 0
    )
    context = (
        f"Sekme: {tab_name}. Profil çıkarılan satır: {sampled_rows}; "
        f"tamamen boş satır: {blank_rows} (%{blank_rate * 100:.1f}); "
        f"kolon profili: {len(details)}."
    )
    if profile.get("columnsTruncated"):
        context += " İlk 100 kolon profillendi; kalan kolonlar kapsam dışında."
    if not profile.get("headersComplete", False):
        context += " Başlıklar eksik veya doğrulanamadı."
    if details:
        context += " " + " ".join(details)
    return context[:MAX_TAB_CONTEXT_CHARS]


def _structural_signature(tab_name: str, profile: dict) -> dict:
    return {
        "tabName": tab_name,
        "columnsTruncated": bool(profile.get("columnsTruncated")),
        "headersComplete": bool(profile.get("headersComplete")),
        "columns": [
            {
                "index": int(column["index"]),
                "header": str(column.get("header") or "")[:200],
                "inferredType": str(column.get("inferredType") or "unknown"),
                "mixedTypes": bool(column.get("mixedTypes")),
            }
            for column in profile.get("columns", [])
        ],
    }


def _type_distribution(column: dict) -> dict:
    type_counts = column.get("typeCounts", {})
    total = sum(type_counts.values())
    return {
        type_name: round(count / max(total, 1) * 20) / 20
        for type_name, count in sorted(type_counts.items())
    }


def _quality_signature(profile: dict) -> dict:
    return {
        "blankRate": round(
            _rate(profile.get("blankRate", 0)) * 20
        ) / 20,
        "columns": [
            {
                "index": int(column["index"]),
                "emptyRate": round(_rate(column.get("emptyRate", 0)) * 20) / 20,
                "errorRate": round(_rate(column.get("errorRate", 0)) * 20) / 20,
                "typeDistribution": _type_distribution(column),
            }
            for column in profile.get("columns", [])
        ],
    }


def _profile_mismatches(previous: dict, current: dict) -> list[dict]:
    previous_columns = {
        int(item.get("index", 0)): item
        for item in previous.get("columns", [])
        if isinstance(item, dict)
    }
    mismatches = []
    for column in current.get("columns", []):
        index = int(column["index"])
        old = previous_columns.get(index)
        if old is None:
            mismatches.append({
                "columnIndex": index,
                "header": str(column.get("header") or "")[:200],
                "changes": ["column_added"],
                "previous": None,
                "current": {
                    "type": column.get("inferredType"),
                    "emptyRate": _rate(column.get("emptyRate", 0)),
                    "errorRate": _rate(column.get("errorRate", 0)),
                },
            })
            continue
        changes = []
        if str(old.get("header") or "") != str(column.get("header") or ""):
            changes.append("header_changed")
        if str(old.get("inferredType")) != str(column.get("inferredType")):
            changes.append("inferred_type_changed")
        old_error = _rate(old.get("errorRate", 0))
        new_error = _rate(column.get("errorRate", 0))
        if new_error - old_error >= 0.05:
            changes.append("error_rate_increased")
        old_empty = _rate(old.get("emptyRate", 0))
        new_empty = _rate(column.get("emptyRate", 0))
        if new_empty - old_empty >= 0.20:
            changes.append("empty_rate_increased")
        if _type_distribution(old) != _type_distribution(column):
            changes.append("type_distribution_changed")
        if changes:
            mismatches.append({
                "columnIndex": index,
                "header": str(column.get("header") or "")[:200],
                "changes": changes,
                "previous": {
                    "type": old.get("inferredType"),
                    "emptyRate": old_empty,
                    "errorRate": old_error,
                },
                "current": {
                    "type": column.get("inferredType"),
                    "emptyRate": new_empty,
                    "errorRate": new_error,
                },
            })
    current_indices = {
        int(item.get("index", 0))
        for item in current.get("columns", [])
        if isinstance(item, dict)
    }
    for index, old in previous_columns.items():
        if index in current_indices:
            continue
        mismatches.append({
            "columnIndex": index,
            "header": str(old.get("header") or "")[:200],
            "changes": ["column_removed"],
            "previous": {
                "type": old.get("inferredType"),
                "emptyRate": _rate(old.get("emptyRate", 0)),
                "errorRate": _rate(old.get("errorRate", 0)),
            },
            "current": None,
        })
    return mismatches


def aggregate_profile_batches(tab: dict, batches: list[dict]) -> dict:
    data_rows = tab.get("dataRows", 0)
    data_columns = tab.get("dataColumns", 0)
    if (
        isinstance(data_rows, bool)
        or not isinstance(data_rows, int)
        or data_rows < 0
        or isinstance(data_columns, bool)
        or not isinstance(data_columns, int)
        or data_columns < 0
    ):
        raise ValueError("Sekme boyutları geçersiz")
    expected_rows = max(data_rows - 1, 0)
    expected_columns = min(data_columns, 100)
    sampled_rows = 0
    blank_rows = 0
    aggregate_columns = [
        {
            "index": index,
            "header": None,
            "emptyCount": 0,
            "errorCount": 0,
            "typeCounts": {},
        }
        for index in range(1, expected_columns + 1)
    ]

    for batch in batches:
        if not isinstance(batch, dict):
            raise ValueError("Kolon profili yanıtı geçersiz")
        row_count = batch.get("rowCount")
        batch_blank_rows = batch.get("blankRows")
        columns = batch.get("columns")
        if (
            isinstance(row_count, bool)
            or not isinstance(row_count, int)
            or row_count < 0
            or isinstance(batch_blank_rows, bool)
            or not isinstance(batch_blank_rows, int)
            or not 0 <= batch_blank_rows <= row_count
            or not isinstance(columns, list)
            or len(columns) != expected_columns
        ):
            raise ValueError("Kolon profili kapsam sayıları geçersiz")
        if row_count > 500:
            raise ValueError("Tek profil partisi 500 satırı aşamaz")
        sampled_rows += row_count
        blank_rows += batch_blank_rows
        for position, raw_column in enumerate(columns):
            if not isinstance(raw_column, dict):
                raise ValueError("Kolon profili nesne olmalıdır")
            expected_index = position + 1
            if raw_column.get("index") != expected_index:
                raise ValueError("Kolon profili sırası beklenenden farklı")
            header = raw_column.get("header")
            if not isinstance(header, str) or len(header) > 200:
                raise ValueError("Kolon başlığı geçersiz")
            target = aggregate_columns[position]
            if target["header"] is not None and target["header"] != header:
                raise ValueError("Profil partileri arasında kolon başlığı değişti")
            target["header"] = header
            empty_count = raw_column.get("emptyCount")
            error_count = raw_column.get("errorCount")
            type_counts = raw_column.get("typeCounts")
            if (
                isinstance(empty_count, bool)
                or not isinstance(empty_count, int)
                or not 0 <= empty_count <= row_count
                or isinstance(error_count, bool)
                or not isinstance(error_count, int)
                or not 0 <= error_count <= row_count - empty_count
                or not isinstance(type_counts, dict)
            ):
                raise ValueError("Kolon sayımları geçersiz")
            clean_counts = {}
            for type_name, count in type_counts.items():
                if (
                    type_name not in {"text", "number", "date", "boolean", "error"}
                    or isinstance(count, bool)
                    or not isinstance(count, int)
                    or count < 0
                ):
                    raise ValueError("Kolon veri türü sayımı geçersiz")
                clean_counts[type_name] = count
            if sum(clean_counts.values()) != row_count - empty_count:
                raise ValueError("Kolon tür sayımları satır sayımıyla uyuşmuyor")
            if clean_counts.get("error", 0) != error_count:
                raise ValueError("Kolon hata sayımı tür dağılımıyla uyuşmuyor")
            target["emptyCount"] += empty_count
            target["errorCount"] += error_count
            for type_name, count in clean_counts.items():
                target["typeCounts"][type_name] = (
                    target["typeCounts"].get(type_name, 0) + count
                )

    if sampled_rows != expected_rows:
        raise ValueError(
            f"Profil kapsamı eksik: {sampled_rows}/{expected_rows} satır"
        )
    columns = []
    for column in aggregate_columns:
        type_counts = column["typeCounts"]
        value_types = [
            type_name
            for type_name, count in type_counts.items()
            if count > 0 and type_name != "error"
        ]
        if len(value_types) > 1:
            inferred_type = "mixed"
        elif value_types:
            inferred_type = value_types[0]
        elif type_counts.get("error", 0):
            inferred_type = "error"
        else:
            inferred_type = "empty"
        columns.append({
            "index": column["index"],
            "header": column["header"] or "",
            "typeCounts": type_counts,
            "inferredType": inferred_type,
            "emptyRate": (
                column["emptyCount"] / sampled_rows if sampled_rows else 0
            ),
            "errorRate": (
                column["errorCount"] / sampled_rows if sampled_rows else 0
            ),
            "mixedTypes": len(value_types) > 1,
        })

    return {
        "sampledRows": sampled_rows,
        "blankRows": blank_rows,
        "blankRate": blank_rows / sampled_rows if sampled_rows else 0,
        "columnsTruncated": data_columns > expected_columns,
        "headersComplete": (
            len(columns) == expected_columns
            and data_columns <= expected_columns
            and all(column["header"].strip() for column in columns)
        ),
        "columns": columns,
    }


class SheetContextIndex:
    def __init__(self, db_path: str | Path | None = None):
        self.db_path = Path(db_path) if db_path else DATABASE_PATH
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        migrate_database(self.db_path)

    def save_tab_profile(
        self,
        spreadsheet_id: str,
        tab: dict,
        profile: dict,
    ) -> dict:
        clean_spreadsheet_id = _bounded_text(
            spreadsheet_id,
            128,
            "Spreadsheet ID",
        )
        if not clean_spreadsheet_id:
            raise ValueError("Spreadsheet ID boş olamaz")
        sheet_id = _bounded_text(
            str(tab.get("sheetId") or tab.get("name") or ""),
            256,
            "Sekme kimliği",
        )
        tab_name = _bounded_text(tab.get("name"), 200, "Sekme adı")
        if not sheet_id or not tab_name:
            raise ValueError("Profil için sekme kimliği ve adı gereklidir")
        if not isinstance(profile, dict) or not isinstance(profile.get("columns"), list):
            raise ValueError("Sekme profili geçersiz")
        if len(profile["columns"]) > 100:
            raise ValueError("Sekme profili 100 kolondan büyük olamaz")

        columns = []
        for expected_index, raw_column in enumerate(profile["columns"], start=1):
            if not isinstance(raw_column, dict):
                raise ValueError("Kolon profili nesne olmalıdır")
            index = raw_column.get("index")
            if isinstance(index, bool) or not isinstance(index, int) or index != expected_index:
                raise ValueError("Kolon indeksleri sıralı ve 1 tabanlı olmalıdır")
            empty_rate = _rate(raw_column.get("emptyRate", 0))
            error_rate = _rate(raw_column.get("errorRate", 0))
            type_counts = raw_column.get("typeCounts", {})
            if not isinstance(type_counts, dict) or len(type_counts) > 8:
                raise ValueError("Kolon tür sayımları geçersiz")
            clean_counts = {}
            for type_name, count in type_counts.items():
                if (
                    not isinstance(type_name, str)
                    or len(type_name) > 24
                    or isinstance(count, bool)
                    or not isinstance(count, int)
                    or count < 0
                ):
                    raise ValueError("Kolon tür sayımı geçersiz")
                clean_counts[type_name] = count
            column = {
                "index": index,
                "header": _bounded_text(
                    str(raw_column.get("header") or ""),
                    200,
                    "Kolon başlığı",
                ),
                "typeCounts": clean_counts,
                "inferredType": _bounded_text(
                    str(raw_column.get("inferredType") or "unknown"),
                    32,
                    "Çıkarılan veri türü",
                ),
                "emptyRate": empty_rate,
                "errorRate": error_rate,
                "mixedTypes": bool(raw_column.get("mixedTypes")),
            }
            column["contextText"] = column_context_text(column)
            columns.append(column)

        sampled_rows = profile.get("sampledRows", 0)
        blank_rows = profile.get("blankRows", 0)
        if (
            isinstance(sampled_rows, bool)
            or not isinstance(sampled_rows, int)
            or sampled_rows < 0
            or isinstance(blank_rows, bool)
            or not isinstance(blank_rows, int)
            or blank_rows < 0
            or blank_rows > sampled_rows
        ):
            raise ValueError("Profil satır sayıları geçersiz")
        blank_rate = _rate(
            profile.get("blankRate", blank_rows / sampled_rows if sampled_rows else 0)
        )
        clean_profile = {
            "sampledRows": sampled_rows,
            "blankRows": blank_rows,
            "blankRate": blank_rate,
            "columnsTruncated": bool(profile.get("columnsTruncated")),
            "headersComplete": bool(profile.get("headersComplete")),
            "columns": columns,
        }
        profile_json = _json_text(clean_profile)
        if len(profile_json) > MAX_PROFILE_JSON_CHARS:
            raise ValueError("Sekme profili SQLite alan sınırını aşıyor")
        context_text = build_tab_context(tab_name, clean_profile)
        structural = _fingerprint(_structural_signature(tab_name, clean_profile))
        quality = _fingerprint(_quality_signature(clean_profile))
        profile_fingerprint = _fingerprint(clean_profile)
        now = time.time()
        previous_profile = None
        mismatches = []

        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            connection.row_factory = sqlite3.Row
            connection.execute("BEGIN IMMEDIATE")
            try:
                old_row = connection.execute(
                    """
                    SELECT profile_json, structural_fingerprint,
                        quality_fingerprint
                    FROM sheet_tab_profiles
                    WHERE spreadsheet_id = ? AND sheet_id = ?
                    """,
                    (clean_spreadsheet_id, sheet_id),
                ).fetchone()
                if old_row is not None:
                    previous_profile = json.loads(old_row["profile_json"])
                    mismatches = _profile_mismatches(previous_profile, clean_profile)
                connection.execute(
                    """
                    INSERT INTO sheet_tab_profiles (
                        spreadsheet_id, sheet_id, sheet_name, profile_json,
                        context_text, structural_fingerprint, quality_fingerprint,
                        sampled_rows, blank_rows, column_count, headers_complete,
                        profile_fingerprint, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(spreadsheet_id, sheet_id) DO UPDATE SET
                        sheet_name = excluded.sheet_name,
                        profile_json = excluded.profile_json,
                        context_text = excluded.context_text,
                        structural_fingerprint = excluded.structural_fingerprint,
                        quality_fingerprint = excluded.quality_fingerprint,
                        sampled_rows = excluded.sampled_rows,
                        blank_rows = excluded.blank_rows,
                        column_count = excluded.column_count,
                        headers_complete = excluded.headers_complete,
                        profile_fingerprint = excluded.profile_fingerprint,
                        updated_at = excluded.updated_at
                    """,
                    (
                        clean_spreadsheet_id,
                        sheet_id,
                        tab_name,
                        profile_json,
                        context_text,
                        structural,
                        quality,
                        sampled_rows,
                        blank_rows,
                        len(columns),
                        int(clean_profile["headersComplete"]),
                        profile_fingerprint,
                        now,
                    ),
                )
                connection.execute(
                    """
                    UPDATE sheet_ai_context_notes
                    SET status = 'STALE', updated_at = ?
                    WHERE spreadsheet_id = ? AND scope = 'tab'
                        AND sheet_id = ? AND profile_fingerprint != ?
                    """,
                    (now, clean_spreadsheet_id, sheet_id, profile_fingerprint),
                )
                connection.execute(
                    """
                    DELETE FROM sheet_column_profiles
                    WHERE spreadsheet_id = ? AND sheet_id = ?
                    """,
                    (clean_spreadsheet_id, sheet_id),
                )
                connection.executemany(
                    """
                    INSERT INTO sheet_column_profiles (
                        spreadsheet_id, sheet_id, column_index, header,
                        profile_json, context_text, fingerprint, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    [
                        (
                            clean_spreadsheet_id,
                            sheet_id,
                            column["index"],
                            column["header"],
                            _json_text(column),
                            column["contextText"],
                            _fingerprint(column),
                            now,
                        )
                        for column in columns
                    ],
                )
                if mismatches:
                    details = {
                        "tabName": tab_name,
                        "mismatches": mismatches,
                    }
                    finding_fingerprint = _fingerprint({
                        "spreadsheetId": clean_spreadsheet_id,
                        "sheetId": sheet_id,
                        "details": details,
                    })
                    connection.execute(
                        """
                        INSERT OR IGNORE INTO sheet_context_findings (
                            fingerprint, spreadsheet_id, sheet_id, sheet_name,
                            category, details_json, status, created_at, updated_at
                        ) VALUES (?, ?, ?, ?, 'profile_mismatch', ?, 'OPEN', ?, ?)
                        """,
                        (
                            finding_fingerprint,
                            clean_spreadsheet_id,
                            sheet_id,
                            tab_name,
                            _json_text(details),
                            now,
                            now,
                        ),
                    )
                connection.commit()
            except Exception:
                connection.rollback()
                raise

        return {
            "profile": clean_profile,
            "contextText": context_text,
            "mismatches": mismatches,
            "changed": bool(
                previous_profile
                and (
                    _fingerprint(_structural_signature(tab_name, previous_profile))
                    != structural
                    or _fingerprint(_quality_signature(previous_profile))
                    != quality
                )
            ),
        }

    def save_source_context(
        self,
        spreadsheet_id: str,
        display_name: str,
        description: str,
        tabs: list[dict],
        modified_at: str | None,
    ) -> dict:
        clean_spreadsheet_id = _bounded_text(
            spreadsheet_id,
            128,
            "Spreadsheet ID",
        )
        if not clean_spreadsheet_id:
            raise ValueError("Spreadsheet ID boş olamaz")
        clean_name = _bounded_text(display_name, 500, "Kaynak adı")
        clean_description = _bounded_text(description, 2000, "Kaynak açıklaması")
        tab_contexts = [
            {
                "name": _bounded_text(tab.get("name"), 200, "Sekme adı"),
                "sheetId": _bounded_text(
                    str(tab.get("sheetId") or tab.get("name") or ""),
                    256,
                    "Sekme kimliği",
                ),
                "profileStatus": str(tab.get("profileStatus") or "missing"),
            }
            for tab in tabs
        ]
        tab_summaries = [
            _bounded_text(
                str(tab.get("contextText") or ""),
                MAX_TAB_CONTEXT_CHARS,
                "Sekme bağlamı",
            )
            for tab in tabs
        ]
        context = {
            "version": 1,
            "sourceKind": "registered_spreadsheet",
            "displayName": clean_name,
            "description": clean_description,
            "modifiedAt": _bounded_text(
                modified_at or "",
                80,
                "Değişiklik zamanı",
            ),
            "tabs": tab_contexts,
            "contentStored": False,
        }
        context_text = (
            f"Kaynak: {clean_name}. Açıklama: {clean_description or 'yok'}. "
            f"Sekme sayısı: {len(tab_contexts)}. "
            + " ".join(tab_summaries)
        )[:MAX_SOURCE_CONTEXT_CHARS]
        context_json = _json_text(context)
        if len(context_json) > MAX_SOURCE_CONTEXT_JSON_CHARS:
            raise ValueError("Kaynak bağlamı SQLite alan sınırını aşıyor")
        fingerprint = _fingerprint(context)
        now = time.time()
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            with connection:
                connection.execute(
                    """
                    INSERT INTO source_contexts (
                        spreadsheet_id, context_json, context_text, modified_at,
                        context_fingerprint, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?)
                    ON CONFLICT(spreadsheet_id) DO UPDATE SET
                        context_json = excluded.context_json,
                        context_text = excluded.context_text,
                        modified_at = excluded.modified_at,
                        context_fingerprint = excluded.context_fingerprint,
                        updated_at = excluded.updated_at
                    """,
                    (
                        clean_spreadsheet_id,
                        context_json,
                        context_text,
                        modified_at,
                        fingerprint,
                        now,
                    ),
                )
                profile_rows = connection.execute(
                    """
                    SELECT sheet_id, profile_fingerprint
                    FROM sheet_tab_profiles
                    WHERE spreadsheet_id = ?
                    ORDER BY sheet_id
                    """,
                    (clean_spreadsheet_id,),
                ).fetchall()
                current_sheet_ids = {
                    tab["sheetId"] for tab in tab_contexts
                }
                profile_rows = [
                    row for row in profile_rows
                    if row[0] in current_sheet_ids
                ]
                source_profile_fingerprint = _source_profile_fingerprint(
                    context,
                    [(row[0], row[1]) for row in profile_rows],
                )
                connection.execute(
                    """
                    UPDATE sheet_ai_context_notes
                    SET status = 'STALE', updated_at = ?
                    WHERE spreadsheet_id = ? AND scope = 'source'
                        AND profile_fingerprint != ?
                    """,
                    (now, clean_spreadsheet_id, source_profile_fingerprint),
                )
        return {
            **context,
            "contextText": context_text,
            "contextFingerprint": fingerprint,
            "updatedAt": now,
        }

    def get_source_context(self, spreadsheet_id: str) -> dict | None:
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            connection.row_factory = sqlite3.Row
            source = connection.execute(
                """
                SELECT context_json, context_text, context_fingerprint, updated_at
                FROM source_contexts WHERE spreadsheet_id = ?
                """,
                (spreadsheet_id,),
            ).fetchone()
            if source is None:
                return None
            tabs = connection.execute(
                """
                SELECT sheet_id, sheet_name, context_text,
                    headers_complete, profile_fingerprint, updated_at
                FROM sheet_tab_profiles
                WHERE spreadsheet_id = ?
                ORDER BY sheet_name COLLATE NOCASE
                """,
                (spreadsheet_id,),
            ).fetchall()
            source_context = json.loads(source["context_json"])
            current_sheet_ids = {
                tab["sheetId"]
                for tab in source_context.get("tabs", [])
                if isinstance(tab, dict)
            }
            tabs = [
                row for row in tabs
                if row["sheet_id"] in current_sheet_ids
            ]
            profile_fingerprints = [
                (row["sheet_id"], row["profile_fingerprint"])
                for row in tabs
            ]
            source_profile_fingerprint = _source_profile_fingerprint(
                json.loads(source["context_json"]),
                profile_fingerprints,
            )
            ai_notes = connection.execute(
                """
                SELECT scope, sheet_id, profile_fingerprint, note_json,
                    note_text, confidence, priority, context_char_budget,
                    review_after_days, next_review_at
                FROM sheet_ai_context_notes
                WHERE spreadsheet_id = ? AND status = 'CURRENT'
                    AND next_review_at > ?
                """,
                (spreadsheet_id, time.time()),
            ).fetchall()
        result = source_context
        result["contextText"] = source["context_text"]
        result["contextFingerprint"] = source["context_fingerprint"]
        result["updatedAt"] = source["updated_at"]
        ai_notes_by_tab = {
            row["sheet_id"]: row
            for row in ai_notes
            if (
                row["scope"] == "tab"
                and row["profile_fingerprint"]
                == next(
                    (
                        profile_fingerprint
                        for sheet_id, profile_fingerprint in profile_fingerprints
                        if sheet_id == row["sheet_id"]
                    ),
                    None,
                )
            )
        }
        source_note = next(
            (
                row
                for row in ai_notes
                if row["scope"] == "source"
                and row["profile_fingerprint"] == source_profile_fingerprint
            ),
            None,
        )
        if source_note is not None:
            result["aiNote"] = {
                **json.loads(source_note["note_json"]),
                "note": source_note["note_text"],
                "confidence": source_note["confidence"],
                "priority": source_note["priority"],
                "contextCharBudget": source_note["context_char_budget"],
                "reviewAfterDays": source_note["review_after_days"],
            }
        result["tabProfiles"] = [
            {
                "sheetId": row["sheet_id"],
                "name": row["sheet_name"],
                "contextText": row["context_text"],
                "headersComplete": bool(row["headers_complete"]),
                "aiNote": (
                    {
                        **json.loads(ai_notes_by_tab[row["sheet_id"]]["note_json"]),
                        "note": ai_notes_by_tab[row["sheet_id"]]["note_text"],
                        "confidence": ai_notes_by_tab[row["sheet_id"]]["confidence"],
                        "priority": ai_notes_by_tab[row["sheet_id"]]["priority"],
                        "contextCharBudget": ai_notes_by_tab[row["sheet_id"]][
                            "context_char_budget"
                        ],
                        "reviewAfterDays": ai_notes_by_tab[row["sheet_id"]][
                            "review_after_days"
                        ],
                    }
                    if row["sheet_id"] in ai_notes_by_tab
                    else None
                ),
                "updatedAt": row["updated_at"],
            }
            for row in tabs
        ]
        return result

    def ai_review_evidence(self, spreadsheet_id: str) -> dict | None:
        clean_spreadsheet_id = _bounded_text(
            spreadsheet_id,
            128,
            "Spreadsheet ID",
        )
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            connection.row_factory = sqlite3.Row
            source = connection.execute(
                """
                SELECT context_json, context_fingerprint
                FROM source_contexts WHERE spreadsheet_id = ?
                """,
                (clean_spreadsheet_id,),
            ).fetchone()
            if source is None:
                return None
            tabs = connection.execute(
                """
                SELECT sheet_id, sheet_name, profile_json,
                    profile_fingerprint
                FROM sheet_tab_profiles
                WHERE spreadsheet_id = ?
                ORDER BY sheet_name COLLATE NOCASE
                """,
                (clean_spreadsheet_id,),
            ).fetchall()
            source_context = json.loads(source["context_json"])
            current_sheet_ids = {
                tab["sheetId"]
                for tab in source_context.get("tabs", [])
                if isinstance(tab, dict)
            }
            tabs = [
                row for row in tabs
                if row["sheet_id"] in current_sheet_ids
            ]
            note = connection.execute(
                """
                SELECT profile_fingerprint, next_review_at
                FROM sheet_ai_context_notes
                WHERE spreadsheet_id = ? AND scope = 'source'
                    AND sheet_id = '' AND status = 'CURRENT'
                """,
                (clean_spreadsheet_id,),
            ).fetchone()
        profile_fingerprints = [
            (row["sheet_id"], row["profile_fingerprint"])
            for row in tabs
        ]
        source_fingerprint = _source_profile_fingerprint(
            json.loads(source["context_json"]),
            profile_fingerprints,
        )
        evidence = source_context
        evidence["tabs"] = []
        for row in tabs:
            profile = json.loads(row["profile_json"])
            evidence["tabs"].append({
                "sheetId": row["sheet_id"],
                "name": row["sheet_name"],
                "profileFingerprint": row["profile_fingerprint"],
                "sampledRows": profile["sampledRows"],
                "blankRate": profile["blankRate"],
                "columnsTruncated": profile["columnsTruncated"],
                "headersComplete": profile["headersComplete"],
                "columns": [
                    {
                        "index": column["index"],
                        "header": column["header"][:160],
                        "type": column["inferredType"],
                        "mixedTypes": column["mixedTypes"],
                        "emptyRate": column["emptyRate"],
                        "errorRate": column["errorRate"],
                    }
                    for column in profile["columns"]
                ],
            })
        encoded = _json_text(evidence)
        if len(encoded) > MAX_SOURCE_CONTEXT_JSON_CHARS:
            raise ValueError("AI keşif kanıtı SQLite sınırını aşıyor")
        return {
            "spreadsheetId": clean_spreadsheet_id,
            "sourceFingerprint": source_fingerprint,
            "evidence": evidence,
            "due": (
                note is None
                or note["profile_fingerprint"] != source_fingerprint
                or note["next_review_at"] <= time.time()
            ),
        }

    def save_ai_context_notes(
        self,
        spreadsheet_id: str,
        source_fingerprint: str,
        source_note: dict | None,
        tab_notes: list[dict],
        model_name: str,
    ) -> int:
        evidence = self.ai_review_evidence(spreadsheet_id)
        if (
            evidence is None
            or evidence["sourceFingerprint"] != source_fingerprint
        ):
            raise ValueError("AI notu güncel keşif profiliyle eşleşmiyor")
        if (
            (source_note is not None and not isinstance(source_note, dict))
            or not isinstance(tab_notes, list)
        ):
            raise ValueError("AI keşif notları geçersiz")
        clean_model = _bounded_text(model_name, 120, "Model adı")
        if not clean_model:
            raise ValueError("Model adı boş olamaz")
        tabs_by_name = {
            item["name"]: item
            for item in evidence["evidence"]["tabs"]
        }

        clean_notes = []
        if source_note is not None:
            source_name = evidence["evidence"]["displayName"]
            source_clean, source_json, source_text = _validate_ai_note(
                source_note,
                source_name,
                set(),
            )
            clean_notes.append((
                "source",
                "",
                source_fingerprint,
                source_json,
                source_text,
                source_clean["confidence"],
                source_clean["priority"],
                source_clean["contextCharBudget"],
                source_clean["reviewAfterDays"],
            ))
        seen_tabs = set()
        for raw_note in tab_notes:
            if not isinstance(raw_note, dict):
                raise ValueError("AI sekme notu nesne olmalıdır")
            tab_name = raw_note.get("name")
            tab_profile = tabs_by_name.get(tab_name)
            if tab_profile is None or tab_name in seen_tabs:
                raise ValueError("AI notu bilinmeyen veya yinelenen sekme içeriyor")
            seen_tabs.add(tab_name)
            allowed_headers = {
                profile_column["header"]
                for tab_evidence in evidence["evidence"]["tabs"]
                if tab_evidence["name"] == tab_name
                for profile_column in tab_evidence["columns"]
                if profile_column["header"]
            }
            note, note_json, note_text = _validate_ai_note(
                raw_note,
                tab_name,
                allowed_headers,
            )
            clean_notes.append((
                "tab",
                tab_profile["sheetId"],
                tab_profile["profileFingerprint"],
                note_json,
                note_text,
                note["confidence"],
                note["priority"],
                note["contextCharBudget"],
                note["reviewAfterDays"],
            ))
        if not clean_notes and not tab_notes:
            raise ValueError("AI sekme notları boş olamaz")

        now = time.time()
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            connection.row_factory = sqlite3.Row
            connection.execute("BEGIN IMMEDIATE")
            try:
                source = connection.execute(
                    """
                    SELECT context_json FROM source_contexts
                    WHERE spreadsheet_id = ?
                    """,
                    (spreadsheet_id,),
                ).fetchone()
                profile_rows = connection.execute(
                    """
                    SELECT sheet_id, profile_fingerprint
                    FROM sheet_tab_profiles
                    WHERE spreadsheet_id = ?
                    """,
                    (spreadsheet_id,),
                ).fetchall()
                current_source_context = (
                    json.loads(source["context_json"])
                    if source is not None
                    else {}
                )
                current_sheet_ids = {
                    tab["sheetId"]
                    for tab in current_source_context.get("tabs", [])
                    if isinstance(tab, dict)
                }
                profile_rows = [
                    row for row in profile_rows
                    if row["sheet_id"] in current_sheet_ids
                ]
                current_fingerprint = (
                    _source_profile_fingerprint(
                        current_source_context,
                        [(row["sheet_id"], row["profile_fingerprint"])
                         for row in profile_rows],
                    )
                    if source is not None
                    else None
                )
                if current_fingerprint != source_fingerprint:
                    raise ValueError("AI notu profili kaydetme sırasında değişti")
                for (
                    scope,
                    sheet_id,
                    profile_fingerprint,
                    note_json,
                    note_text,
                    confidence,
                    priority,
                    context_char_budget,
                    review_after_days,
                ) in clean_notes:
                    connection.execute(
                        """
                        INSERT INTO sheet_ai_context_notes (
                            spreadsheet_id, scope, sheet_id, profile_fingerprint,
                            note_json, note_text, confidence, priority,
                            context_char_budget, review_after_days, model_name,
                            status, created_at, updated_at, next_review_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'CURRENT',
                            ?, ?, ?)
                        ON CONFLICT(spreadsheet_id, scope, sheet_id) DO UPDATE SET
                            profile_fingerprint = excluded.profile_fingerprint,
                            note_json = excluded.note_json,
                            note_text = excluded.note_text,
                            confidence = excluded.confidence,
                            priority = excluded.priority,
                            context_char_budget = excluded.context_char_budget,
                            review_after_days = excluded.review_after_days,
                            model_name = excluded.model_name,
                            status = 'CURRENT',
                            updated_at = excluded.updated_at,
                            next_review_at = excluded.next_review_at
                        """,
                        (
                            spreadsheet_id,
                            scope,
                            sheet_id,
                            profile_fingerprint,
                            note_json,
                            note_text,
                            confidence,
                            priority,
                            context_char_budget,
                            review_after_days,
                            clean_model,
                            now,
                            now,
                            now + review_after_days * 86400,
                        ),
                    )
                connection.commit()
            except Exception:
                connection.rollback()
                raise
        return len(clean_notes)

    def list_findings(self, limit: int = 50) -> list[dict]:
        if isinstance(limit, bool) or not isinstance(limit, int):
            raise ValueError("Bağlam bulgusu limiti tam sayı olmalıdır")
        bounded_limit = min(max(limit, 1), 100)
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            connection.row_factory = sqlite3.Row
            rows = connection.execute(
                """
                SELECT fingerprint, spreadsheet_id, sheet_id, sheet_name,
                    category, details_json, status, created_at, updated_at
                FROM sheet_context_findings
                WHERE status = 'OPEN'
                ORDER BY updated_at DESC
                LIMIT ?
                """,
                (bounded_limit,),
            ).fetchall()
        return [
            {
                "fingerprint": row["fingerprint"],
                "spreadsheet_id": row["spreadsheet_id"],
                "sheet_id": row["sheet_id"],
                "sheet_name": row["sheet_name"],
                "category": row["category"],
                "details": json.loads(row["details_json"]),
                "status": row["status"],
                "created_at": row["created_at"],
                "updated_at": row["updated_at"],
            }
            for row in rows
        ]
