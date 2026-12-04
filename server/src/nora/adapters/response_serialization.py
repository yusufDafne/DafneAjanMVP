import json
from enum import Enum
from typing import Any


def _json_value(value: Any) -> Any:
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, dict):
        return {str(key): _json_value(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_value(item) for item in value]
    model_dump = getattr(value, "model_dump", None)
    if callable(model_dump):
        try:
            return _json_value(model_dump(mode="json", exclude_none=True))
        except TypeError:
            return _json_value(model_dump(exclude_none=True))
    attributes = getattr(value, "__dict__", None)
    if isinstance(attributes, dict):
        return {
            key: _json_value(item)
            for key, item in attributes.items()
            if not key.startswith("_")
        }
    return str(value)


def serialize_api_response(response: Any) -> str:
    return json.dumps(
        _json_value(response),
        ensure_ascii=False,
        separators=(",", ":"),
    )
