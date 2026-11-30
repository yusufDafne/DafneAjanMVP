import json
import os
import tempfile
from pathlib import Path


_TEST_WORKSPACE = tempfile.TemporaryDirectory(prefix="nora-tests-")
_TEST_WORKSPACE_PATH = Path(_TEST_WORKSPACE.name)
os.environ["NORA_WORKSPACE_DIR"] = str(_TEST_WORKSPACE_PATH)
os.environ["NORA_DATABASE_PATH"] = str(_TEST_WORKSPACE_PATH / "nora.sqlite3")
(_TEST_WORKSPACE_PATH / "agent_profile.json").write_text(
    json.dumps({
        "displayName": "Nora",
        "persona": "A helpful, professional assistant.",
        "role": "Corporate assistant",
    }),
    encoding="utf-8",
)
