import shutil
import subprocess


from nora.platform.config import GAS_PROJECT_DIR, PROJECT_ROOT


ROOT = PROJECT_ROOT
GAS_ROOT = GAS_PROJECT_DIR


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

