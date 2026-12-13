import ast, json, os, shutil, subprocess, textwrap, threading, uuid
from pathlib import Path
from backend.agent.validate import clean
from backend.agent.test_repair import JS_ASSERT_SHIM
from backend.config import repo_root
from backend.env_setup import env_python
from mcp_server.tools.paths import safe_path
from retrieval.parser import EXTENSIONS, has_error, symbols

lock = threading.Lock()
KEEP = ("PATH", "SYSTEMROOT", "HOME", "USERPROFILE", "LOCALAPPDATA", "APPDATA", "GOPATH", "GOCACHE", "TEMP", "TMP")

PY_IMPORT_SHIM = """import ast as _ast, importlib.abc as _abc, os as _os, sys as _sys
_os.environ.setdefault("MPLBACKEND", "Agg")

class _SafeRepoLoader(_abc.Loader):
    def __init__(self, orig_loader, filename):
        self.orig_loader = orig_loader
        self.filename = filename
    def create_module(self, spec):
        return self.orig_loader.create_module(spec) if hasattr(self.orig_loader, "create_module") else None
    def exec_module(self, module):
        try:
            self.orig_loader.exec_module(module)
        except Exception:
            with open(self.filename, "r", encoding="utf-8", errors="replace") as _f:
                src = _f.read()
            tree = _ast.parse(src, filename=self.filename)
            for node in tree.body:
                code = _ast.Module(body=[node], type_ignores=[])
                _ast.fix_missing_locations(code)
                compiled = compile(code, self.filename, "exec")
                if isinstance(node, (_ast.Import, _ast.ImportFrom, _ast.FunctionDef, _ast.AsyncFunctionDef, _ast.ClassDef)):
                    exec(compiled, module.__dict__)
                else:
                    try:
                        exec(compiled, module.__dict__)
                    except Exception:
                        pass

class _SafeRepoFinder(_abc.MetaPathFinder):
    def __init__(self, root_dir):
        self.root_dir = _os.path.abspath(root_dir)
    def find_spec(self, fullname, path, target=None):
        if path is not None:
            return None
        for finder in _sys.meta_path:
            if finder is self or not hasattr(finder, "find_spec"):
                continue
            spec = finder.find_spec(fullname, path, target)
            if spec and spec.origin and _os.path.abspath(spec.origin).startswith(self.root_dir + _os.sep):
                if spec.loader and not isinstance(spec.loader, _SafeRepoLoader):
                    spec.loader = _SafeRepoLoader(spec.loader, spec.origin)
                return spec
        return None

_sys.meta_path.insert(0, _SafeRepoFinder(_os.getcwd()))
"""

IMPORT_TO_PYPI = {
    "sklearn": "scikit-learn",
    "skimage": "scikit-image",
    "cv2": "opencv-python-headless",
    "PIL": "Pillow",
    "yaml": "PyYAML",
    "bs4": "beautifulsoup4",
    "imblearn": "imbalanced-learn",
    "dotenv": "python-dotenv",
    "genai": "google-genai",
    "fitz": "PyMuPDF",
    "docx": "python-docx",
    "pptx": "python-pptx",
    "dateutil": "python-dateutil",
    "psycopg2": "psycopg2-binary",
    "Crypto": "pycryptodome",
    "jwt": "PyJWT",
    "jose": "python-jose",
    "faiss": "faiss-cpu",
    "git": "GitPython",
    "serial": "pyserial",
    "OpenSSL": "pyOpenSSL",
    "googleapiclient": "google-api-python-client",
}

def _inject_py_shim(test_code: str) -> str:
    lines = test_code.splitlines(keepends=True)
    idx = 0
    while idx < len(lines) and (
        not lines[idx].strip()
        or lines[idx].lstrip().startswith("#")
        or lines[idx].lstrip().startswith("from __future__")
    ):
        idx += 1
    return "".join(lines[:idx]) + PY_IMPORT_SHIM + "".join(lines[idx:])

def _ensure_missing_imports(py: str, root: Path, sources: list[str], env: dict) -> None:
    """Auto-install third-party imports missing from the repo's isolated Python env."""
    local_mods = {p.stem for p in root.glob("*.py")} | {
        p.name for p in root.iterdir() if p.is_dir() and not p.name.startswith(".")
    }
    roots = {"pytest"}
    for src in sources:
        try:
            tree = ast.parse(src)
        except SyntaxError:
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    roots.add(alias.name.split(".")[0])
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                roots.add(node.module.split(".")[0])

    candidates = sorted(m for m in roots if m and m not in local_mods)
    if not candidates:
        return

    probe = (
        "import importlib.util, json, sys; "
        "stdlib = getattr(sys, 'stdlib_module_names', set()); "
        "print(json.dumps([m for m in sys.argv[1:] if m not in stdlib and importlib.util.find_spec(m) is None]))"
    )
    check = subprocess.run([py, "-c", probe, *candidates], cwd=root, env=env, capture_output=True, text=True, timeout=30)
    if check.returncode != 0 or not check.stdout.strip():
        return

    missing_roots = json.loads(check.stdout.strip())
    if not missing_roots:
        return

    packages = list(dict.fromkeys(IMPORT_TO_PYPI.get(m, m) for m in missing_roots))
    uv = shutil.which("uv")
    base_cmd = [uv, "pip", "install", "--python", py, "-q"] if uv else [py, "-m", "pip", "install", "-q"]

    batch = subprocess.run([*base_cmd, *packages], cwd=root, env=env, capture_output=True, text=True, timeout=180)
    if batch.returncode != 0 and len(packages) > 1:
        for pkg in packages:
            subprocess.run([*base_cmd, pkg], cwd=root, env=env, capture_output=True, text=True, timeout=90)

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
    """Replace one function (or module script) by byte offset, test it, and roll back on failure."""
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
        if original.endswith(b"\n") and not code.endswith("\n") and node["end_byte"] == len(original):
            code += "\n"
        patched = original[:node["start_byte"]] + code.encode() + original[node["end_byte"]:]
        if has_error(patched, path.suffix):
            raise ValueError("The patched file has a syntax error.")
        py = env_python(repo_id)
        plan = _plan(path.suffix, root, path, py)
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
            elif path.suffix == ".py":
                test_code = _inject_py_shim(test_code)
            test.write_text(test_code, encoding="utf-8")
            args = [] if path.suffix == ".go" else [str(test)]
            existing = root / "tests" / f"test_{path.stem}.py"
            if path.suffix == ".py" and existing.exists():
                args.append(str(existing))
            # Secrets are not passed to generated code
            env = {k: v for k, v in os.environ.items() if k in KEEP}
            env["PYTHONDONTWRITEBYTECODE"] = "1"
            env["MPLBACKEND"] = "Agg"
            if path.suffix == ".py":
                _ensure_missing_imports(py, root, [patched.decode(errors="replace"), test_code], env)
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