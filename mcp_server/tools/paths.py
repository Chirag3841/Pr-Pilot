from pathlib import Path
from backend.config import repo_root

def safe_path(rel: str, repo_id: str = "") -> Path:
    root = repo_root(repo_id)
    path = (root / rel).resolve()
    if not path.is_relative_to(root):
        raise PermissionError("Access outside the repository is denied.")
    return path
