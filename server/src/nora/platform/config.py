import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv


PROJECT_ROOT = Path(__file__).resolve().parents[4]
PACKAGE_ROOT = Path(__file__).resolve().parents[1]
load_dotenv(PROJECT_ROOT / ".env")


def _configured_path(name: str, default: Path) -> Path:
    raw_value = os.getenv(name)
    if not raw_value:
        return default.resolve()
    value = Path(raw_value).expanduser()
    return (value if value.is_absolute() else PROJECT_ROOT / value).resolve()


@dataclass(frozen=True)
class Settings:
    project_root: Path
    workspace_dir: Path
    database_path: Path
    static_dir: Path
    directives_dir: Path
    gas_project_dir: Path
    gas_webapp_url: str
    gas_secret_key: str
    gemini_api_key: str
    gemini_model: str
    gemini_enabled_models: str
    gemini_model_quotas_json: str
    clasp_deploy_token: str
    gmail_send_approval_token: str


def load_settings() -> Settings:
    workspace_dir = _configured_path("NORA_WORKSPACE_DIR", PROJECT_ROOT / "workspace")
    database_path = _configured_path(
        "NORA_DATABASE_PATH",
        workspace_dir / "nora.sqlite3",
    )
    return Settings(
        project_root=PROJECT_ROOT,
        workspace_dir=workspace_dir,
        database_path=database_path,
        static_dir=PACKAGE_ROOT / "web" / "static",
        directives_dir=PROJECT_ROOT / "directives",
        gas_project_dir=PROJECT_ROOT / "gas_project",
        gas_webapp_url=os.getenv("GAS_WEBAPP_URL", ""),
        gas_secret_key=os.getenv("GAS_SECRET_KEY", ""),
        gemini_api_key=os.getenv("GEMINI_API_KEY", ""),
        gemini_model=os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite"),
        gemini_enabled_models=os.getenv("GEMINI_ENABLED_MODELS", ""),
        gemini_model_quotas_json=os.getenv("GEMINI_MODEL_QUOTAS_JSON", ""),
        clasp_deploy_token=os.getenv("CLASP_DEPLOY_TOKEN", ""),
        gmail_send_approval_token=os.getenv("GMAIL_SEND_APPROVAL_TOKEN", ""),
    )


settings = load_settings()
WORKSPACE_DIR = settings.workspace_dir
DATABASE_PATH = settings.database_path
STATIC_DIR = settings.static_dir
DIRECTIVES_DIR = settings.directives_dir
GAS_PROJECT_DIR = settings.gas_project_dir
