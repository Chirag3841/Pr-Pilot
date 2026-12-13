import asyncio, difflib, logging, shutil, time, uuid
from collections import Counter, defaultdict, deque
from contextlib import asynccontextmanager
from fastapi import FastAPI, Form, HTTPException, Request
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from langgraph.types import Command
from backend import database as db
from backend.agent.graph import build_graph
from backend.config import WORKSPACES, settings
import httpx
from backend.github_pr import open_pull_request
from backend.env_setup import env_dir, setup_env
from backend.repo_fetch import fetch_repo, parse_repo
from backend.guardrails import check_issue
from mcp_server.server import mcp
from mcp_server.tools.write_tools import apply_ast_patch_and_verify

mcp_app = mcp.http_app(path="/")

@asynccontextmanager
async def lifespan(app):
    await db.connect()
    # Work interrupted by a restart cannot finish, so mark it failed
    await db.pool.execute("UPDATE issues SET status='FAILED' WHERE status IN ('ANALYZING','APPLYING')")
    await db.pool.execute("UPDATE issues SET pr_url=NULL WHERE pr_url='pending'")
    async with AsyncPostgresSaver.from_conn_string(settings.database_url) as saver:
        await saver.setup()
        app.state.graph = build_graph(saver)
        async with mcp_app.lifespan(app):
            yield
    await db.pool.close()

app = FastAPI(title="PR-Pilot", lifespan=lifespan)
app.mount("/mcp", mcp_app)
app.mount("/static", StaticFiles(directory="static"), name="static")
templates = Jinja2Templates(directory="templates")

tasks: set[asyncio.Task] = set()
env_tasks: dict[str, asyncio.Task] = {}
hits: dict[str, deque] = defaultdict(deque)

def throttle(ip: str, limit=5, window=60):
    now, recent = time.monotonic(), hits[ip]
    while recent and now - recent[0] > window:
        recent.popleft()
    if len(recent) >= limit:
        raise HTTPException(429, "Too many issues. Wait a minute and try again.")
    recent.append(now)

async def run_agent(issue_id, state):
    try:
        if state["repo_id"]:
            # Runs in the background while the agent drafts; approval waits for it
            env_tasks[state["repo_id"]] = asyncio.create_task(asyncio.to_thread(setup_env, state["repo_id"]))
        await app.state.graph.ainvoke(state, config(issue_id))
        await db.set_status(issue_id, "PENDING_APPROVAL")
    except Exception:
        logging.exception("agent failed")
        await db.set_status(issue_id, "FAILED")

def config(thread_id):
    cfg = {"configurable": {"thread_id": str(thread_id)}, "recursion_limit": 10}
    if settings.langfuse_public_key:
        from langfuse.langchain import CallbackHandler
        cfg["callbacks"] = [CallbackHandler()]
    return cfg

def page(request, name, status=200, **ctx):
    return templates.TemplateResponse(request, name, ctx, status_code=status)

async def dashboard(request, error=None, status=200):
    rows = await db.pool.fetch("SELECT * FROM issues ORDER BY created_at DESC")
    return page(request, "index.html", status, issues=rows, error=error,
                counts=Counter(r["status"] for r in rows))

@app.get("/")
async def index(request: Request):
    return await dashboard(request)

@app.post("/api/v1/issues")
async def submit(request: Request, title: str = Form(..., max_length=255),
                 description: str = Form(..., max_length=5000),
                 repo: str = Form("", max_length=200)):
    throttle(request.client.host)
    if check_issue(f"{title}\n{description}"):
        return await dashboard(request, "Blocked: this issue looks like a prompt injection.", 403)
    issue_id, repo_id, repo_name = uuid.uuid4(), "", None
    if repo.strip():
        try:
            repo_name = parse_repo(repo)
            repo_id = str(issue_id)
            await fetch_repo(repo_name, repo_id)
        except (ValueError, httpx.HTTPError) as exc:
            return await dashboard(request, f"Could not load the repository: {exc}", 400)
    await db.pool.execute(
        "INSERT INTO issues(id, title, description, status, repo, repo_id) VALUES($1,$2,$3,'ANALYZING',$4,$5)",
        issue_id, title, description, repo_name, repo_id)
    state = {"issue_text": f"{title}\n{description}", "thread_id": str(issue_id), "repo_id": repo_id,
             "retrieved_context": [], "patch_proposal": None, "approval_status": "PENDING",
             "test_result": None, "step_count": 0, "error_message": None}
    task = asyncio.create_task(run_agent(issue_id, state))
    tasks.add(task)
    task.add_done_callback(tasks.discard)
    return RedirectResponse(f"/threads/{issue_id}", 303)

@app.get("/threads/{thread_id}")
async def review(request: Request, thread_id: uuid.UUID):
    issue = await db.pool.fetchrow("SELECT * FROM issues WHERE id=$1", thread_id)
    if not issue:
        raise HTTPException(404)
    state = (await app.state.graph.aget_state(config(thread_id))).values
    patch, diff = state.get("patch_proposal"), []
    if patch:
        diff = list(difflib.unified_diff(
            patch["original_code"].splitlines(), patch["replacement_code"].splitlines(),
            "current", "proposed", lineterm=""))
    return page(request, "review.html", issue=issue, state=state, diff=diff)

@app.post("/api/v1/threads/{thread_id}/resume")
async def resume(thread_id: uuid.UUID, decision: str = Form(..., pattern="^(APPROVE|APPROVE_PR|REJECT)$")):
    # Atomic claim stops a double click from applying a patch twice
    claimed = await db.pool.fetchval(
        "UPDATE issues SET status='APPLYING' WHERE id=$1 AND status='PENDING_APPROVAL' RETURNING id", thread_id)
    if not claimed:
        raise HTTPException(409, "This issue is not awaiting approval.")
    env_task = env_tasks.pop(str(thread_id), None)
    if env_task and decision != "REJECT":
        try:
            await env_task
        except Exception:
            logging.exception("environment setup failed")
    try:
        state = await app.state.graph.ainvoke(Command(resume={"decision": "REJECT" if decision == "REJECT" else "APPROVE"}), config(thread_id))
        patch, result = state["patch_proposal"], state.get("test_result") or {}
        passed = result.get("status") in ("PASSED", "SYNTAX_ONLY")
        await db.pool.execute(
            """INSERT INTO patch_audit_logs(issue_id, thread_id, target_file, target_function, root_cause,
               proposed_code, regression_test, approval_decision, pytest_passed, pytest_output)
               VALUES($1,$2,$3,$4,$5,$6,$7,$8,$9,$10)""",
            thread_id, str(thread_id), patch["target_file"], patch["target_function"], patch["root_cause"],
            patch["replacement_code"], patch["regression_test"], state["approval_status"],
            passed, result.get("pytest_output"))
        status = "REJECTED" if decision == "REJECT" else "RESOLVED" if passed else "FAILED"
        await db.set_status(thread_id, status)
        if status == "RESOLVED" and decision == "APPROVE_PR":
            try:
                await pull_request(thread_id)
            except HTTPException:
                logging.warning("automatic pull request failed; use the button on the page")
    except Exception:
        await db.set_status(thread_id, "FAILED")
        raise
    return RedirectResponse(f"/threads/{thread_id}", 303)

@app.post("/api/v1/threads/{thread_id}/pull-request")
async def pull_request(thread_id: uuid.UUID):
    # Atomic claim: one PR per resolved issue, even on a double click
    row = await db.pool.fetchrow(
        "UPDATE issues SET pr_url='pending' WHERE id=$1 AND status='RESOLVED' AND pr_url IS NULL RETURNING title, description, repo, repo_id",
        thread_id)
    if not row:
        raise HTTPException(409, "Only a resolved issue without a pull request can be pushed.")
    state = (await app.state.graph.aget_state(config(thread_id))).values
    try:
        url = await open_pull_request(row["title"], state["patch_proposal"], state["test_result"], thread_id,
                                     row["repo"] or "", row["repo_id"], row["description"])
    except Exception as exc:
        await db.pool.execute("UPDATE issues SET pr_url=NULL WHERE id=$1", thread_id)
        logging.exception("pull request failed")
        raise HTTPException(502, f"GitHub request failed: {exc}")
    await db.pool.execute("UPDATE issues SET pr_url=$2 WHERE id=$1", thread_id, url)
    return RedirectResponse(f"/threads/{thread_id}", 303)

@app.post("/api/v1/threads/{thread_id}/retest")
async def retest(thread_id: uuid.UUID):
    """Run the same fix and tests again, e.g. after a package or the repo itself was fixed."""
    state = (await app.state.graph.aget_state(config(thread_id))).values
    patch = state.get("patch_proposal")
    if not patch or not state.get("test_result"):
        raise HTTPException(409, "Nothing to retest for this issue.")
    row = await db.pool.fetchrow(
        "UPDATE issues SET status='APPLYING' WHERE id=$1 AND status='FAILED' RETURNING repo, repo_id", thread_id)
    if not row:
        raise HTTPException(409, "Only a failed issue can be retested.")
    rid = row["repo_id"]
    try:
        if rid:  # fresh download, then rebuild the environment if packages were missing
            shutil.rmtree(WORKSPACES / rid, ignore_errors=True)
            await fetch_repo(row["repo"], rid)
            (env_dir(rid) / ".ready").unlink(missing_ok=True)
            await asyncio.to_thread(setup_env, rid)
        result = await asyncio.to_thread(
            apply_ast_patch_and_verify, patch["target_file"], patch["target_function"],
            patch["replacement_code"], patch["regression_test"], rid)
    except Exception as exc:
        logging.exception("retest failed")
        result = {"status": "FAILED", "pytest_output": str(exc)}
    passed = result.get("status") in ("PASSED", "SYNTAX_ONLY")
    await app.state.graph.aupdate_state(config(thread_id), {"test_result": result}, as_node="human_approval_and_apply")
    await db.pool.execute(
        """INSERT INTO patch_audit_logs(issue_id, thread_id, target_file, target_function, root_cause,
           proposed_code, regression_test, approval_decision, pytest_passed, pytest_output)
           VALUES($1,$2,$3,$4,$5,$6,$7,'APPROVED',$8,$9)""",
        thread_id, str(thread_id), patch["target_file"], patch["target_function"], patch["root_cause"],
        patch["replacement_code"], patch["regression_test"], passed, result.get("pytest_output"))
    await db.set_status(thread_id, "RESOLVED" if passed else "FAILED")
    return RedirectResponse(f"/threads/{thread_id}", 303)

@app.get("/health")
async def health():
    await db.pool.fetchval("SELECT 1")
    return {"status": "ok"}

@app.get("/audit")
async def audit(request: Request):
    rows = await db.pool.fetch("SELECT * FROM patch_audit_logs ORDER BY created_at DESC")
    return page(request, "audit.html", logs=rows)