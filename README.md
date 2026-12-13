# PR-Pilot

An AI agent that triages a bug report, finds the code responsible, drafts a verified fix with a regression test, waits for a human to approve it, and opens a GitHub pull request.

Paste a GitHub repository, describe a bug in plain English, and review a ready-to-merge patch.

## How it works

```mermaid
flowchart LR
    A[Bug report + repo] --> B[Guardrail check]
    B --> C[Download repo]
    C --> D[Parse functions<br/>Tree-sitter]
    D --> E[Keyword shortlist<br/>+ FAISS ranking]
    E --> F[Gemini drafts patch<br/>and regression test]
    F --> G{Static checks<br/>signature, syntax}
    G -- fail, up to 3 tries --> F
    G -- pass --> H[Human approval]
    H -- approve --> I[Patch by byte offset<br/>run tests]
    I -- fail --> J[Automatic rollback]
    I -- pass --> K[GitHub pull request]
```

1. **Report:** enter a repository (`owner/repo`) and describe the bug. Leave the repo empty to try the built-in demo repo.
2. **Investigate:** the repo is downloaded, every function is parsed locally, and a keyword shortlist is ranked semantically with FAISS.
3. **Draft:** Gemini returns a structured patch, root cause, risk level and a regression test. Invalid drafts are sent back automatically, up to three times.
4. **Approve:** nothing in the repo changes and no generated code runs until a human clicks approve.
5. **Verify:** the function is replaced by its exact byte range, the tests run, and any failure rolls the file back.
6. **Ship:** one click opens a pull request with a full description, the diff, and the new test.

## Features

- Works on any public GitHub repo, or a private one with a token.
- 10 languages: Python, JavaScript, TypeScript, Java, Go, Rust, C, C++, HTML, CSS.
- Scales to about 20,000 functions per repository, since only a shortlist of 100 is embedded.
- Per-repo virtual environments, shared between repos with identical `requirements.txt`.
- Retest button for failed runs, which downloads the repo again first.
- One-click **Approve, test and open PR**.
- Audit log of every decision, with the proposed code and test output.
- Optional Langfuse tracing.

## Tech stack

| Area | Technology |
| --- | --- |
| Backend | FastAPI, Pydantic v2, asyncpg |
| Agent | LangGraph with human-in-the-loop interrupts |
| Tools | FastMCP |
| Code parsing | Tree-sitter |
| Retrieval | FAISS, Gemini embeddings |
| Model | Google Gemini |
| Database | PostgreSQL (Supabase) with LangGraph checkpoints |
| Frontend | Jinja2, HTML, CSS |
| Observability | Langfuse (optional) |

## Supported languages

| Language | Files | How a fix is checked |
| --- | --- | --- |
| Python | `.py` | pytest |
| JavaScript | `.js` `.jsx` | `node --test` (Node required) |
| Go | `.go` | `go test` (Go required) |
| TypeScript, Java, Rust | `.ts` `.tsx` `.java` `.rs` | Syntax check only |
| C, C++ | `.c` `.cpp` `.cc` `.h` `.hpp` | Syntax check only |
| HTML, CSS | `.html` `.htm` `.css` | Syntax check only |

In HTML the unit of change is a page element (anything with an `id`, or a major section). In CSS it is a single rule.

## Quick start

You need Python 3.11 or newer, a free [Supabase](https://supabase.com) project, and a free [Gemini API key](https://aistudio.google.com/apikey).

```bash
git clone https://github.com/Chirag3841/pr-pilot.git
cd pr-pilot
python -m venv .venv
# Windows: .venv\Scripts\Activate.ps1      macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env      # Windows: copy .env.example .env
```

Fill in `.env`, then:

```bash
python -m pytest tests
python run.py
```

Open http://localhost:8000.

### Configuration

| Variable | Required | Purpose |
| --- | --- | --- |
| `DATABASE_URL` | Yes | Supabase **Session pooler** connection string (port 5432) |
| `GOOGLE_API_KEY` | Yes | Gemini API key |
| `LLM_MODEL` | Yes | Gemini model name |
| `GITHUB_TOKEN` | For PRs and private repos | Fine-grained token with Contents and Pull requests set to read and write |
| `GITHUB_REPO`, `GITHUB_PATH_PREFIX` | Demo repo only | Where the built-in demo repo lives on GitHub |
| `SANDBOX_PATH` | No | Folder used when the repo field is empty |
| `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY`, `LANGFUSE_HOST` | No | Tracing |

Use the Session pooler string from Supabase. The direct connection needs IPv6 and fails on many networks.

## Try it

1. Leave the repo field empty and click the **Zero division** example.
2. Review the diff and the regression test.
3. Click **Approve, test and open PR**.

For a real repository, enter `owner/repo` and name the file or function in your description. That makes the code search far more accurate.

## Project structure

```
pr-pilot/
├── run.py                  Start script (also handles Windows event loops)
├── backend/
│   ├── main.py             Routes, background runs, approval, retest, PR
│   ├── agent/              LangGraph flow, prompts, patch validation
│   ├── repo_fetch.py       Download a GitHub repo
│   ├── env_setup.py        Per-repo virtual environments
│   ├── github_pr.py        Branch, commit and PR with description
│   ├── guardrails.py       Prompt-injection screen
│   └── schema.sql          Tables
├── mcp_server/             FastMCP read tools and the patch-and-verify tool
├── retrieval/              Tree-sitter parser, indexer, FAISS ranking
├── templates/ static/      Jinja2 pages and CSS
├── sandbox_repo/           Demo repo with three planted bugs
├── evals/                  Retrieval and guardrail checks
└── tests/                  Safety tests
```

## Safety design

- **Human approval first.** The agent pauses at a LangGraph interrupt. Generated code never runs before approval.
- **The write tool is not exposed over HTTP.** Only the read tools are on `/mcp`, so no client can skip the approval gate.
- **Exact edits.** Only one function is replaced, by byte range. The signature must not change, and the result must still parse.
- **Automatic rollback** on any failed test or timeout.
- **Path and workspace checks** stop access outside the repo.
- **Secrets stay out of tests.** The test process receives only the environment variables it needs.
- **Double-click protection** with atomic status claims, plus rate limiting on issue submission.

## Limitations

- Tests and AI-written code run on your own machine. This is **not** a real sandbox, so use repositories you trust.
- The repo's dependencies come from `requirements.txt` (and `package.json` for JavaScript). Other setups may need manual fixes.
- Code that does work at import time, such as reading a local data file, can break tests. Keep it under `if __name__ == "__main__":`.
- The keyword shortlist can miss the right function if your description shares no words with it.
- A pull request needs a token with write access, so fork other people's repositories first.
- Only one function is patched per issue.
- There is no login. Run it locally.

## Tests

```bash
python -m pytest tests          # injection, path traversal, signature and rollback checks
python -m evals.eval_runner     # retrieval and guardrail evaluation
```

