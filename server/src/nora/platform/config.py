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
    gas_log_secret_key: str
    anthropic_api_key: str
    anthropic_model_ids: tuple[str, ...]
    gemini_api_key: str
    gemini_model_ids: tuple[str, ...]
    anthropic_haiku_model: str
    anthropic_sonnet_model: str
    anthropic_max_tokens: int
    clasp_deploy_token: str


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
        gas_log_secret_key=os.getenv("GAS_LOG_SECRET_KEY", ""),
        anthropic_api_key=os.getenv("ANTHROPIC_API_KEY", ""),
        anthropic_model_ids=tuple(
            dict.fromkeys(
                model_id.strip()
                for model_id in os.getenv("ANTHROPIC_ALLOWED_MODEL_IDS", "").split(",")
                if model_id.strip()
            )
        ),
        gemini_api_key=os.getenv("GEMINI_API_KEY", ""),
        gemini_model_ids=tuple(
            dict.fromkeys(
                model_id.strip()
                for model_id in os.getenv("GEMINI_ALLOWED_MODEL_IDS", "").split(",")
                if model_id.strip()
            )
        ),
        anthropic_haiku_model=os.getenv("ANTHROPIC_HAIKU_MODEL", ""),
        anthropic_sonnet_model=os.getenv("ANTHROPIC_SONNET_MODEL", ""),
        anthropic_max_tokens=max(1, int(os.getenv("ANTHROPIC_MAX_TOKENS", "4096"))),
        clasp_deploy_token=os.getenv("CLASP_DEPLOY_TOKEN", ""),
    )


settings = load_settings()
WORKSPACE_DIR = settings.workspace_dir
DATABASE_PATH = settings.database_path
STATIC_DIR = settings.static_dir
DIRECTIVES_DIR = settings.directives_dir
GAS_PROJECT_DIR = settings.gas_project_dir
