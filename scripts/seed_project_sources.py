"""Proje kaynaklarını tohumla: SistemDafne'den derlenen SSID'leri GAS ile doğrula, açılabilenleri kaydet.

Kullanım (repo kökünden): venv\\Scripts\\python.exe scripts\\seed_project_sources.py [tohum.json]
Varsayılan liste `workspace/seeds/project_sources_seed.json` (commit edilmez). Açılamayanlar
`AgentPlans/ErisimBekleyenSSID.md` notuna yazılır. Ardından kayıtlı Projects kayıt defteri senkronlanır.
"""
import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server" / "src"))

from nora.adapters.google_apps_script.mcp_bridge import gas  # noqa: E402
from nora.modules.administration.admin_registry import AdminRegistryStore  # noqa: E402
from nora.modules.reports.project_sources import (  # noqa: E402
    ProjectSourceStore,
    sync_from_registry,
    verify_and_register,
    write_access_note,
)
from nora.platform.config import WORKSPACE_DIR  # noqa: E402


async def main(seed_path: Path) -> None:
    candidates = json.loads(seed_path.read_text(encoding="utf-8"))["candidates"]
    registry = AdminRegistryStore()
    store = ProjectSourceStore(registry.db_path)
    counts = {"accessible": 0, "inaccessible": 0}
    for candidate in candidates:
        ok = await verify_and_register(gas, registry, store, {**candidate, "origin": "seed"})
        counts["accessible" if ok else "inaccessible"] += 1
        print(f"{'OK ' if ok else 'YOK'} {candidate['project']:<24} {candidate['role']:<12} "
              f"{candidate['spreadsheetId'][:6]}…{' (test)' if candidate.get('isTest') else ''}")
    sync = await sync_from_registry(gas, registry, store)
    pending = write_access_note(store)
    print(json.dumps({"seed": counts, "registrySync": sync, "accessNoteRows": pending}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    default = Path(WORKSPACE_DIR) / "seeds" / "project_sources_seed.json"
    asyncio.run(main(Path(sys.argv[1]) if len(sys.argv) > 1 else default))
