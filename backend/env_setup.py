import hashlib, logging, shutil, subprocess, sys, threading
from backend.config import WORKSPACES, repo_root

lock = threading.Lock()
EXE = "Scripts/python.exe" if sys.platform == "win32" else "bin/python"

def env_dir(repo_id: str):
    """Environments are shared by every repo with the same requirements.txt."""
    req = repo_root(repo_id) / "requirements.txt"
    digest = hashlib.sha1(req.read_bytes() if req.exists() else b"").hexdigest()[:16]
    return WORKSPACES / "envs" / digest

def env_python(repo_id: str) -> str:
    if repo_id and (env_dir(repo_id) / ".ready").exists():
        return str(env_dir(repo_id) / EXE)
    return sys.executable

def setup_env(repo_id: str) -> None:
    """Build the environment once; later issues reuse it instantly."""
    root, npm = repo_root(repo_id), shutil.which("npm")
    if npm and (root / "package.json").exists() and not (root / "node_modules").exists():
        subprocess.run([npm, "install", "--no-audit", "--no-fund"], cwd=root, capture_output=True, timeout=900)
    with lock:
        env = env_dir(repo_id)
        if (env / ".ready").exists():
            return
        shutil.rmtree(env, ignore_errors=True)
        subprocess.run([sys.executable, "-m", "venv", str(env)], check=True, timeout=180)
        py = str(env / EXE)
        subprocess.run([py, "-m", "pip", "install", "-q", "pytest"], check=True, timeout=600)
        req = repo_root(repo_id) / "requirements.txt"
        if req.exists():
            run = subprocess.run([py, "-m", "pip", "install", "-q", "-r", str(req)],
                                 capture_output=True, text=True, timeout=1500)
            if run.returncode:  # tests will then name the missing import
                logging.warning("requirements install failed:\n%s", run.stderr[-1500:])
        (env / ".ready").write_text("ok")
