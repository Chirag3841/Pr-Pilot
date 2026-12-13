import os, subprocess, textwrap, threading, uuid
from backend.agent.validate import clean
from backend.agent.test_repair import JS_ASSERT_SHIM
from backend.config import repo_root
from backend.env_setup import env_python
from mcp_server.tools.paths import safe_path
from retrieval.parser import EXTENSIONS, has_error, symbols

lock = threading.Lock()
KEEP = ("PATH", "SYSTEMROOT", "HOME", "USERPROFILE", "LOCALAPPDATA", "APPDATA", "GOPATH", "GOCACHE", "TEMP", "TMP")

def _plan(suffix, root, path, py):
    """(temporary test file, command, working dir), or None if the language has no runner."""
    if suffix == ".py":
        return "tests/test_tmp_patch.py", [py, "-m", "pytest", "-v", "--tb=short", "-p", "no:cacheprovider"], root
    if suffix in (".js", ".jsx"):
        return "tests/prpilot_tmp.test.js", ["node", "--test"], root
    if suffix == ".go":
        return (path.parent.relative_to(root) / "prpilot_tmp_test.go").as_posix(), ["go", "test", "./..."], path.parent
    return None

def apply_ast_patch_and_verify(file_path: str, function_name: str, new_code: str,
                               test_code: str, repo_id: str = "") -> dict:
    """Replace one function by byte offset, test it, and roll back on failure."""
    with lock:
        root = repo_root(repo_id)
        path = safe_path(file_path, repo_id)
        if path.suffix not in EXTENSIONS or {"tests", "test", "__tests__"} & set(path.relative_to(root).parts):
            raise PermissionError("Only non-test source files can be patched.")
        original = path.read_bytes()
        found = [s for s in symbols(original, path.suffix) if s["symbol_name"] == function_name]
        if len(found) != 1:
            raise ValueError(f"Function {function_name!r} not found uniquely in {file_path}")
        node, pad = found[0], " " * found[0]["column"]
        body = clean(new_code) if path.suffix == ".py" else textwrap.dedent(new_code).strip()
        code = textwrap.indent(body, pad)[len(pad):]
        patched = original[:node["start_byte"]] + code.encode() + original[node["end_byte"]:]
        if has_error(patched, path.suffix):
            raise ValueError("The patched file has a syntax error.")
        plan = _plan(path.suffix, root, path, env_python(repo_id))
        if plan is None:
            path.write_bytes(patched)
            return {"status": "SYNTAX_ONLY", "rollback_status": "not needed", "test_path": None,
                    "pytest_output": "Syntax check passed. No test runner for this language, so no tests were run."}
        test = root / plan[0]
        test.parent.mkdir(parents=True, exist_ok=True)
        passed, final, output = False, None, ""
        try:
            path.write_bytes(patched)
            if path.suffix in (".js", ".jsx"):
                if "node:test" not in test_code:
                    test_code = "const { describe, it, test } = require('node:test');\n" + test_code
                test_code = JS_ASSERT_SHIM + test_code
            test.write_text(test_code, encoding="utf-8")
            args = [] if path.suffix == ".go" else [str(test)]
            existing = root / "tests" / f"test_{path.stem}.py"
            if path.suffix == ".py" and existing.exists():
                args.append(str(existing))
            # Secrets are not passed to generated code
            env = {k: v for k, v in os.environ.items() if k in KEEP}
            env["PYTHONDONTWRITEBYTECODE"] = "1"
            run = subprocess.run([*plan[1], *args], cwd=plan[2], env=env, capture_output=True, text=True, timeout=300)
            passed, output = run.returncode == 0, (run.stdout + run.stderr)[-6000:]
        except subprocess.TimeoutExpired:
            output = "Tests timed out after 5 minutes"
        except FileNotFoundError as exc:
            output = f"Required tool is not installed on this machine: {exc.filename or plan[1][0]}"
        finally:
            if passed:
                final = test.with_name(test.name.replace("tmp", uuid.uuid4().hex[:8]))
                test.rename(final)
            else:
                path.write_bytes(original)
                test.unlink(missing_ok=True)
        return {"status": "PASSED" if passed else "FAILED", "pytest_output": output,
                "rollback_status": "not needed" if passed else "original restored",
                "test_path": final.relative_to(root).as_posix() if final else None}