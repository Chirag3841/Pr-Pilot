import ast, textwrap
from retrieval.parser import has_error, symbols

def clean(code: str) -> str:
    """Return the function at column 0, whatever indentation the source or model used."""
    code = code.strip("\n")
    first, _, rest = code.partition("\n")
    for text in (textwrap.dedent(code), first.strip() + "\n" + textwrap.dedent(rest)):
        try:
            ast.parse(text)
            return text.strip()
        except SyntaxError:
            pass
    raise ValueError("the function is not valid Python")

def _function(code: str):
    body = ast.parse(clean(code)).body
    if len(body) != 1 or not isinstance(body[0], (ast.FunctionDef, ast.AsyncFunctionDef)):
        raise ValueError("replacement_code must be exactly one function")
    return body[0]

def validate(original: str, replacement: str, test: str, suffix: str = ".py") -> None:
    if suffix != ".py":
        return validate_other(original, replacement, test, suffix)
    _validate_python(original, replacement, test)

def _validate_python(original: str, replacement: str, test: str) -> None:
    """Static checks only: generated code is never executed before approval."""
    old, new = _function(original), _function(replacement)
    if type(old) is not type(new) or old.name != new.name:
        raise ValueError("function name and sync/async kind must not change")
    def signature(f):
        return ast.dump(f.args), ast.dump(f.returns) if f.returns else None
    if signature(old) != signature(new):
        raise ValueError("function signature must not change")
    if not any(isinstance(n, ast.FunctionDef) and n.name.startswith("test_") for n in ast.parse(test).body):
        raise ValueError("regression_test needs a test_ function")

def _one(code: str, suffix: str) -> dict:
    for text in (code, f"class W {{\n{code}\n}}"):  # methods need a class around them
        if not has_error(text.encode(), suffix):
            found = symbols(text.encode(), suffix)
            if len(found) == 1:
                return found[0]
    raise ValueError("replacement_code must be exactly one valid function")

def validate_other(original: str, replacement: str, test: str, suffix: str) -> None:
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