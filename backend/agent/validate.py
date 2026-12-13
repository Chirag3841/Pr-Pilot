import ast, textwrap
from retrieval.parser import has_error, symbols

def clean(code: str) -> str:
    """Return the code at column 0, whatever indentation the source or model used."""
    code = code.strip("\n")
    first, _, rest = code.partition("\n")
    for text in (textwrap.dedent(code), first.strip() + "\n" + textwrap.dedent(rest)):
        try:
            ast.parse(text)
            return text.strip()
        except SyntaxError:
            pass
    raise ValueError("the Python code is not valid syntax")

def _function(code: str):
    body = ast.parse(clean(code)).body
    if len(body) != 1 or not isinstance(body[0], (ast.FunctionDef, ast.AsyncFunctionDef)):
        raise ValueError("replacement_code must be exactly one function")
    return body[0]

def _is_single_function(code: str) -> bool:
    try:
        body = ast.parse(clean(code)).body
        return len(body) == 1 and isinstance(body[0], (ast.FunctionDef, ast.AsyncFunctionDef))
    except ValueError:
        return False

def _has_real_python_assertions(test_tree: ast.Module) -> bool:
    test_fns = [
        n for n in test_tree.body
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name.startswith("test_")
    ]
    if not test_fns:
        return False
    for fn in test_fns:
        has_assert = False
        for node in ast.walk(fn):
            if isinstance(node, ast.Assert):
                if isinstance(node.test, ast.Constant) and node.test.value is True:
                    continue
                has_assert = True
            elif isinstance(node, ast.Call):
                fn_name = getattr(node.func, "attr", None) or getattr(node.func, "id", "")
                if fn_name == "raises" or fn_name.startswith("assert"):
                    has_assert = True
        if not has_assert:
            return False
    return True

def validate(original: str, replacement: str, test: str, suffix: str = ".py") -> None:
    if suffix != ".py":
        return validate_other(original, replacement, test, suffix)
    _validate_python(original, replacement, test)

def _validate_python(original: str, replacement: str, test: str) -> None:
    """Static checks only: generated code is never executed before approval."""
    try:
        test_tree = ast.parse(test)
    except SyntaxError as exc:
        raise ValueError(f"regression_test has a syntax error: {exc}") from exc
    if not _has_real_python_assertions(test_tree):
        raise ValueError("regression_test needs a test_ function with real assert statements (no 'pass' or 'assert True')")

    cleaned_orig = clean(original)
    cleaned_new = clean(replacement)
    if cleaned_orig == cleaned_new:
        raise ValueError("replacement_code makes no changes to original_code; pick the function that actually contains the bug and modify it")

    if _is_single_function(original):
        old, new = _function(original), _function(replacement)
        if type(old) is not type(new) or old.name != new.name:
            raise ValueError("function name and sync/async kind must not change")
        def signature(f):
            return ast.dump(f.args), ast.dump(f.returns) if f.returns else None
        if signature(old) != signature(new):
            raise ValueError("function signature must not change")
    else:
        ast.parse(cleaned_new)
        orig_lines = len(cleaned_orig.splitlines())
        new_lines = len(cleaned_new.splitlines())
        if orig_lines > 10 and new_lines < int(orig_lines * 0.5):
            raise ValueError("replacement_code appears truncated; return the complete updated script")

def _one(code: str, suffix: str) -> dict:
    for text in (code, f"class W {{\n{code}\n}}"):  # methods need a class around them
        if not has_error(text.encode(), suffix):
            found = symbols(text.encode(), suffix)
            if len(found) == 1:
                return found[0]
    raise ValueError("replacement_code must be exactly one valid function")

def validate_other(original: str, replacement: str, test: str, suffix: str) -> None:
    if textwrap.dedent(original).strip() == textwrap.dedent(replacement).strip():
        raise ValueError("replacement_code makes no changes to original_code")
    old, new = _one(original, suffix), _one(replacement, suffix)
    if old["symbol_name"].split(".")[-1] != new["symbol_name"].split(".")[-1]:
        raise ValueError("function name must not change")
    if old["params"] != new["params"]:
        raise ValueError("function signature must not change")
    if suffix in (".js", ".jsx", ".go"):
        if not test.strip():
            raise ValueError("a regression test is required")
        if has_error(test.encode(), suffix):
            raise ValueError("regression_test has a syntax error")
    if suffix in (".js", ".jsx"):
        compact = "".join(test.split())
        if "strictEqual(true,true)" in compact or "equal(true,true)" in compact:
            raise ValueError("regression_test must test actual function behavior instead of a placeholder assertion")