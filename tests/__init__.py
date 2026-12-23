import json
import os
import sys
import tempfile
from pathlib import Path


_SERVER_SOURCE = str(Path(__file__).resolve().parents[1] / "server" / "src")
if _SERVER_SOURCE not in sys.path:
    sys.path.insert(0, _SERVER_SOURCE)

_TEST_WORKSPACE = tempfile.TemporaryDirectory(prefix="nora-tests-")
_TEST_WORKSPACE_PATH = Path(_TEST_WORKSPACE.name)
os.environ["NORA_WORKSPACE_DIR"] = str(_TEST_WORKSPACE_PATH)
os.environ["NORA_DATABASE_PATH"] = str(_TEST_WORKSPACE_PATH / "nora.sqlite3")
os.environ["NORA_MAIL_BUDGET"] = "off"
os.environ["NORA_ANSWER_CHECK"] = "off"  # sohbet testleri model çağrı sayısını sayar; Plan 03 testleri açar
(_TEST_WORKSPACE_PATH / "agent_profile.json").write_text(
    json.dumps({
        "displayName": "Nora",
        "persona": "A helpful, professional assistant.",
        "role": "Corporate assistant",
    }),
    encoding="utf-8",
)
