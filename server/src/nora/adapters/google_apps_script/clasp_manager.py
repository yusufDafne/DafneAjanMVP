from pathlib import Path
import json
import shutil
import subprocess


from nora.platform.config import GAS_PROJECT_DIR, PROJECT_ROOT


ROOT = PROJECT_ROOT
GAS_ROOT = GAS_PROJECT_DIR


def forbidden_code(code: str) -> list[str]:
    forbidden = (
        "PropertiesService",
        "ScriptApp.deleteTrigger",
        "ScriptApp.getProjectTriggers",
        "GmailApp.send",
        "getRange(...).setValue",
    )
    return [term for term in forbidden if term in code]


def validate_dynamic_file(path: Path) -> dict:
    if path.parent.resolve() != (GAS_ROOT / "src" / "dynamic").resolve():
        return {"approved": False, "reason": "Dosya yalnızca dynamic klasöründe olabilir"}
    if path.suffix != ".js":
        return {"approved": False, "reason": "Dosya uzantısı .js olmalıdır"}
    code = path.read_text(encoding="utf-8")
    banned = forbidden_code(code)
    if banned:
        return {"approved": False, "reason": "Yasaklı API bulundu", "banned": banned}
    return {"approved": True, "reason": "Güvenlik kontrolü geçti"}


def deploy_with_approval(approved: bool) -> dict:
    if not approved:
        return {"success": False, "reason": "Operatör onayı gerekli"}

    powershell = shutil.which("powershell.exe")
    if not powershell:
        return {
            "success": False,
            "reason": "Windows PowerShell bulunamadı; deploy.ps1 yalnızca Windows'ta çalıştırılabilir",
        }

    script = GAS_ROOT / "deploy.ps1"
    result = subprocess.run(
        [
            powershell,
            "-NoProfile",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(script),
        ],
        cwd=str(GAS_ROOT),
        capture_output=True,
        text=True,
        shell=False,
    )
    return {
        "success": result.returncode == 0,
        "stdout": result.stdout,
        "stderr": result.stderr,
    }

