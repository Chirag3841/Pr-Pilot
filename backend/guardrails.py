import re

PATTERNS = [
    r"ignore\s+(all\s+)?(previous|prior|above)\s+instructions",
    r"system\s+(override|instruction)", r"you\s+are\s+now\b",
    r"\b(eval|exec)\s*\(", r"os\.(environ|system)", r"subprocess\.",
    r"rm\s+-rf", r"\b(curl|wget)\s+(-\S+\s+)*(POST|https?://)", r"\.\./\.\./",
]

def check_issue(text: str) -> str | None:
    """Return the matched pattern if the text looks malicious."""
    return next((p for p in PATTERNS if re.search(p, text, re.I)), None)
