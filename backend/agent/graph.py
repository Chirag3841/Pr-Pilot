import asyncio, json, re, textwrap
from pathlib import Path
from fastmcp import Client
from langchain_google_genai import ChatGoogleGenerativeAI
from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt
from backend.agent.prompts import SYSTEM, PatchProposal
from backend.agent.validate import validate
from backend.agent.test_repair import run_with_repair
from backend.agent.state import AgentState
from backend.config import repo_root, settings
from mcp_server.server import mcp
from mcp_server.tools.write_tools import apply_ast_patch_and_verify
from retrieval import indexer
from retrieval.parser import EXTENSIONS, symbols

JS_TEST_RULE = (
    "\n\nJavaScript test rule: `.js`/`.jsx` regression tests run under Node.js built-in "
    "`node --test` (NOT Jest or Mocha). Start JS tests with "
    "`const { describe, it } = require('node:test');` and "
    "`const assert = require('node:assert/strict');`. "
    "NEVER write trivial placeholder assertions like `assert.strictEqual(true, true)`. "
    "Instead, define lightweight mock stubs for any DOM helpers (such as `global.$`, `global.document`, `global.window`) "
    "and execute the patched function directly (e.g., via `vm.runInThisContext` or defining it in the test) "
    "to assert actual state changes like disabled buttons, input bounds, or error text."
)

PYTHON_TEST_RULE = (
    "\n\nPython script & test rule:\n"
    "- Return `replacement_code` with an actual bug fix; if the issue names a specific file, patch that file.\n"
    "- If a retrieved chunk has `symbol_name == \"__module__\"`, the target file is a procedural script without `def` functions: set `target_function` to `\"__module__\"` and return the complete updated script in `replacement_code`.\n"
    "- In Python `regression_test` files, set `os.environ.setdefault('MPLBACKEND', 'Agg')` before importing `matplotlib`.\n"
    "- When testing a `def` function inside a file that has top-level UI/I/O (like Streamlit `app.py`), mock `sys.modules['streamlit']` (with `cache_data = lambda f: f` and `cache_resource = lambda f: f`) and load only imports, uppercase constants, and `def`/`class` definitions via `ast.parse` + `exec` into an isolated namespace before calling the function on a small synthetic DataFrame/array.\n"
    "- When testing a `__module__` procedural script (which executes top-level statements on import), mock `pandas.read_csv`, `sklearn.model_selection.GridSearchCV`, `joblib.dump`, and `matplotlib.pyplot.show` BEFORE importing the target module so `import` finishes in seconds without disk I/O or slow training, then assert on module-level variables.\n"
    "- Every `test_*` function must contain real `assert` statements verifying the fix—do not write `pass` or `assert True`."
)

async def call(client, name, **args):
    result = await client.call_tool(name, args)
    blocks = getattr(result, "content", result)
    text = blocks[0].text if blocks else "[]"
    return text if name == "read_repo_spec_and_lines" else json.loads(text)

async def investigate_and_retrieve(state: AgentState):
    await asyncio.to_thread(indexer.build, state.get("repo_id", ""))  # keeps byte offsets current after earlier patches
    rid = state.get("repo_id", "")
    root = repo_root(rid)
    async with Client(mcp) as client:
        context = [{"file_path": "AGENTS.md", "content": await call(client, "read_repo_spec_and_lines", repo_id=rid)}]

        explicit = []
        seen = set()
        mentioned = {m.replace("\\", "/").lower() for m in re.findall(r"[\w./\\-]+\.[a-zA-Z0-9]+", state["issue_text"])}
        if mentioned:
            for p in root.rglob("*"):
                if not p.is_file() or p.suffix not in EXTENSIONS:
                    continue
                rel = p.relative_to(root).as_posix()
                if any(part.startswith(".") or part in {"tests", "test", "__tests__", "node_modules", "__pycache__"} for part in p.parts):
                    continue
                if rel.lower() in mentioned or p.name.lower() in mentioned:
                    for sym in symbols(p.read_bytes(), p.suffix):
                        seen.add((rel, sym["symbol_name"]))
                        explicit.append({"file_path": rel, **sym})

        hits = await call(client, "search_code_faiss", query=state["issue_text"], top_k=10, repo_id=rid)
        context += explicit + [h for h in hits if (h.get("file_path"), h.get("symbol_name")) not in seen]

        for stem in {Path(h["file_path"]).stem for h in context[1:] if "file_path" in h}:
            test = f"tests/test_{stem}.py"
            if (root / test).exists():
                context.append({"file_path": test, "content": await call(
                    client, "read_repo_spec_and_lines", file_path=test, repo_id=rid)})
    return {"retrieved_context": context, "step_count": 1}

async def draft_structured_patch(state: AgentState):
    spec, *code = state["retrieved_context"]
    llm = ChatGoogleGenerativeAI(model=settings.llm_model, max_retries=1).with_structured_output(PatchProposal)
    system_prompt = SYSTEM.format(spec=spec["content"]) + JS_TEST_RULE + PYTHON_TEST_RULE
    messages = [
        ("system", system_prompt),
        ("human", f"ISSUE:\n{state['issue_text']}\n\nCODE:\n{json.dumps(code)}"),
    ]
    for attempt in range(1, 4):
        proposal = None
        try:
            result = await llm.ainvoke(messages)
            if result is None:
                raise ValueError("the model returned no structured patch")
            proposal = result.model_dump()
            original = next((textwrap.dedent(" " * c["column"] + c["content"]) for c in code
                             if c.get("symbol_name") == proposal["target_function"]
                             and c["file_path"] == proposal["target_file"]), None)
            if original is None:
                raise ValueError("target must be one of the retrieved functions")
            validate(original, proposal["replacement_code"], proposal["regression_test"],
                     Path(proposal["target_file"]).suffix)
            return {"patch_proposal": {**proposal, "original_code": original, "attempts": attempt},
                    "step_count": 2}
        except (ValueError, SyntaxError) as exc:
            error = str(exc)
            if proposal:
                messages += [("ai", json.dumps(proposal)), ("human", f"Rejected: {error}. Fix it.")]
    raise ValueError(f"No valid patch after 3 attempts: {error}")

async def human_approval_and_apply(state: AgentState):
    patch = state["patch_proposal"]
    decision = interrupt({"action": "REQUIRE_HUMAN_REVIEW", "patch_proposal": patch})
    if decision.get("decision") not in ("APPROVE", "APPROVE_PR"):
        return {"approval_status": "REJECTED"}
    result, test, repairs = await run_with_repair(apply_ast_patch_and_verify, patch, state.get("repo_id", ""))
    return {"approval_status": "APPROVED", "test_result": result, "step_count": 3,
            "patch_proposal": {**patch, "regression_test": test, "repairs": repairs}}

def build_graph(checkpointer):
    flow = StateGraph(AgentState)
    nodes = [investigate_and_retrieve, draft_structured_patch, human_approval_and_apply]
    for node in nodes:
        flow.add_node(node.__name__, node)
    names = [START, *[n.__name__ for n in nodes], END]
    for a, b in zip(names, names[1:]):
        flow.add_edge(a, b)
    return flow.compile(checkpointer=checkpointer)