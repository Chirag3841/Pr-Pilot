from mcp_server.tools.paths import safe_path
from retrieval import faiss_store
from retrieval.parser import symbols

def search_code_faiss(query: str, top_k: int = 5, repo_id: str = "") -> list[dict]:
    """Semantic search over repository functions."""
    return faiss_store.search(query, top_k, repo_id)

def parse_ast_symbols(file_path: str, repo_id: str = "") -> list[dict]:
    """List classes and functions with byte offsets."""
    return symbols(safe_path(file_path, repo_id).read_bytes())

def read_repo_spec_and_lines(file_path: str = "AGENTS.md", start_line: int = 1,
                             end_line: int = 200, repo_id: str = "") -> str:
    """Read lines from a repository file (defaults to AGENTS.md)."""
    path = safe_path(file_path, repo_id)
    if not path.exists() and file_path == "AGENTS.md":
        return "No AGENTS.md found. Follow the existing code style and keep function signatures unchanged."
    lines = path.read_text(errors="replace").splitlines()
    return "\n".join(lines[max(start_line - 1, 0):end_line])

