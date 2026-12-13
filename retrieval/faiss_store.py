import json, re
from collections import Counter
from pathlib import Path
import faiss
import numpy as np
from langchain_google_genai import GoogleGenerativeAIEmbeddings

BASE = Path(__file__).with_name("faiss_index")
SHORTLIST = 100  # only these are embedded, so repo size barely matters

def words(text: str) -> list[str]:
    parts = re.findall(r"[A-Za-z][A-Za-z0-9]*", text.replace("_", " "))
    return [w.lower() for p in parts for w in re.findall(r"[A-Z]?[a-z0-9]+|[A-Z]+(?![a-z])", p)]

def save(chunks: list[dict], repo_id: str = ""):
    BASE.mkdir(exist_ok=True)
    (BASE / f"{repo_id or 'default'}.json").write_text(json.dumps(chunks))

def _exact(c: dict, text: str) -> bool:
    name = c["symbol_name"].split(".")[-1].lower()
    return len(name) >= 4 and name in text

def _score(c: dict, query: set, text: str) -> float:
    names = set(words(c["symbol_name"]) + words(c["file_path"]))
    body = Counter(words(c["content"]))
    return 5 * len(query & names) + sum(min(body[w], 3) for w in query) + (50 if _exact(c, text) else 0)

def embed(texts: list[str]) -> np.ndarray:
    vectors = np.array(GoogleGenerativeAIEmbeddings(model="models/gemini-embedding-001").embed_documents(texts), dtype="float32")
    faiss.normalize_L2(vectors)
    return vectors

def search(query: str, top_k: int, repo_id: str = "") -> list[dict]:
    """Keyword shortlist of the whole repo, then FAISS ranking of the shortlist."""
    chunks = json.loads((BASE / f"{repo_id or 'default'}.json").read_text())
    text, terms = query.lower(), {w for w in words(query) if len(w) > 2}
    short = sorted(chunks, key=lambda c: _score(c, terms, text), reverse=True)[:SHORTLIST]
    vectors = embed([f"{c['file_path']} {c['symbol_name']}\n{c['content'][:2000]}" for c in short])
    index = faiss.IndexFlatIP(vectors.shape[1])
    index.add(vectors)
    scores, ids = index.search(embed([query]), min(top_k * 2, len(short)))
    hits = sorted(((float(s) + (0.3 if _exact(short[i], text) else 0), i) for s, i in zip(scores[0], ids[0])), reverse=True)
    return [{**short[i], "score": s} for s, i in hits[:top_k]]
