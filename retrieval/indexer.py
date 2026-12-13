import os
from pathlib import Path
from backend.config import repo_root
from retrieval import faiss_store
from retrieval.parser import EXTENSIONS, symbols

SKIP = {"node_modules", "site-packages", "__pycache__", "build", "dist", "out", "target", "vendor",
        "env", "venv", "tests", "test", "__tests__", "coverage"}
TEST_SUFFIXES = ("_test.go", ".test.js", ".spec.js", ".test.ts", ".spec.ts", ".test.tsx", "Test.java")
MAX_SYMBOLS = 20000

def build(repo_id: str = ""):
    """Parse every function (fast, local). Embedding happens later, only for a shortlist."""
    root = repo_root(repo_id)
    chunks = []
    for folder, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d not in SKIP and not d.startswith(".")]
        for name in files:
            p = Path(folder) / name
            if p.suffix in EXTENSIONS and not name.endswith(TEST_SUFFIXES):
                rel = p.relative_to(root).as_posix()
                chunks += [{**s, "file_path": rel} for s in symbols(p.read_bytes(), p.suffix)
                           if s["end_line"] - s["start_line"] < 150]
    if not chunks or len(chunks) > MAX_SYMBOLS:
        raise ValueError(f"Found {len(chunks)} functions; this tool supports 1 to {MAX_SYMBOLS}.")
    faiss_store.save(chunks, repo_id)
    return len(chunks)

if __name__ == "__main__":
    print(f"Parsed {build()} functions")
