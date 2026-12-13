import io, re, shutil, zipfile
import httpx
from backend.config import WORKSPACES, settings

MAX_BYTES = 50 * 1024 * 1024

def parse_repo(text: str) -> str:
    m = re.fullmatch(r"(?:https?://github\.com/)?([\w.-]+/[\w.-]+?)(?:\.git)?/?", text.strip())
    if not m:
        raise ValueError("Use owner/repo or a github.com URL.")
    return m.group(1)

async def fetch_repo(repo: str, repo_id: str) -> None:
    """Download the default branch as a zip into workspaces/<repo_id>."""
    headers = {"Accept": "application/vnd.github+json"}
    if settings.github_token:
        headers["Authorization"] = f"Bearer {settings.github_token}"
    data = bytearray()
    async with httpx.AsyncClient(headers=headers, follow_redirects=True, timeout=60) as http:
        async with http.stream("GET", f"https://api.github.com/repos/{repo}/zipball") as resp:
            if resp.status_code in (401, 403, 404):
                raise ValueError("Repository not found, or the token cannot read it.")
            resp.raise_for_status()
            async for chunk in resp.aiter_bytes():
                data += chunk
                if len(data) > MAX_BYTES:
                    raise ValueError("Repository is larger than 50 MB.")
    tmp = WORKSPACES / f"{repo_id}.tmp"
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True)
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        if any(not (tmp / n).resolve().is_relative_to(tmp.resolve()) for n in archive.namelist()):
            raise ValueError("Unsafe archive.")
        archive.extractall(tmp)
    (top,) = list(tmp.iterdir())
    top.rename(WORKSPACES / repo_id)
    shutil.rmtree(tmp, ignore_errors=True)
