import uuid
from pathlib import Path
from dotenv import load_dotenv
from pydantic_settings import BaseSettings

load_dotenv()

class Settings(BaseSettings):
    database_url: str = "postgresql://postgres:postgres@localhost:5432/prpilot"
    llm_model: str = "gemini-3.5-flash-lite"
    sandbox_path: str = "./sandbox_repo"
    langfuse_public_key: str = ""
    github_token: str = ""
    github_repo: str = ""
    github_path_prefix: str = ""

settings = Settings()
SANDBOX = Path(settings.sandbox_path).resolve()
WORKSPACES = Path("workspaces").resolve()

def repo_root(repo_id: str = "") -> Path:
    """The demo repo, or the downloaded workspace of one issue."""
    if not repo_id:
        return SANDBOX
    uuid.UUID(repo_id)  # raises ValueError for anything that is not a UUID
    path = WORKSPACES / repo_id
    if not path.is_dir():
        raise FileNotFoundError("Unknown repository workspace")
    return path