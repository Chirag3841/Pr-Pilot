import tree_sitter_go, tree_sitter_java, tree_sitter_javascript, tree_sitter_python
import tree_sitter_rust, tree_sitter_typescript
import tree_sitter_c, tree_sitter_cpp, tree_sitter_css, tree_sitter_html
from tree_sitter import Language, Parser

GRAMMARS = {
    ".py": tree_sitter_python.language, ".js": tree_sitter_javascript.language,
    ".jsx": tree_sitter_javascript.language, ".ts": tree_sitter_typescript.language_typescript,
    ".tsx": tree_sitter_typescript.language_tsx, ".java": tree_sitter_java.language,
    ".go": tree_sitter_go.language, ".rs": tree_sitter_rust.language,
    ".c": tree_sitter_c.language, ".h": tree_sitter_cpp.language, ".cpp": tree_sitter_cpp.language,
    ".cc": tree_sitter_cpp.language, ".cxx": tree_sitter_cpp.language, ".hpp": tree_sitter_cpp.language,
    ".hh": tree_sitter_cpp.language, ".html": tree_sitter_html.language, ".htm": tree_sitter_html.language,
    ".css": tree_sitter_css.language,
}
SECTIONS = {"header", "nav", "main", "section", "footer", "form", "aside", "table", "article"}
EXTENSIONS = tuple(GRAMMARS)
FUNCS = {"function_definition", "function_declaration", "method_definition",
         "method_declaration", "constructor_declaration", "function_item"}
CONTAINERS = {"class_definition", "class_declaration", "interface_declaration", "impl_item",
              "class_specifier", "struct_specifier", "namespace_definition"}
ARROWS = {"arrow_function", "function_expression", "function"}
DECLS = {"lexical_declaration", "variable_declaration"}
_parsers: dict = {}

def _parser(suffix: str) -> Parser:
    if suffix not in _parsers:
        _parsers[suffix] = Parser(Language(GRAMMARS[suffix]()))
    return _parsers[suffix]

def has_error(source: bytes, suffix: str = ".py") -> bool:
    return _parser(suffix).parse(source).root_node.has_error

def _declarator(node):
    d = node.child_by_field_name("declarator")
    while d is not None and d.type != "function_declarator":
        d = d.child_by_field_name("declarator")
    return d

def _name(node):
    n = node.child_by_field_name("name")
    n = n if n is not None else node.child_by_field_name("type")
    if n is None and node.type == "function_definition":  # C and C++ keep the name in the declarator
        n = _declarator(node)
        n = n.child_by_field_name("declarator") if n is not None else None
    return n.text.decode() if n is not None else None

def _html_name(el):
    """HTML 'functions' are page elements: anything with an id, plus major sections."""
    tag = next((c for c in el.children if c.type in ("start_tag", "self_closing_tag")), None)
    t = next((c for c in tag.children if c.type == "tag_name"), None) if tag is not None else None
    if t is None:
        return None
    for a in tag.children:
        if a.type == "attribute" and len(a.children) > 1 and a.children[0].text == b"id":
            return f"{t.text.decode()}#{a.children[-1].text.decode().strip(chr(34) + chr(39))}"
    return f"{t.text.decode()}@L{el.start_point[0] + 1}" if t.text.decode() in SECTIONS else None

def symbols(source: bytes, suffix: str = ".py") -> list[dict]:
    """Every function or method with byte offsets, in any supported language."""
    out = []
    def add(fn, outer, prefix, name=None):
        name = name or _name(fn)
        value = fn.child_by_field_name("value")
        params = (value if value is not None else fn).child_by_field_name("parameters")
        if params is None and fn.type == "function_definition":
            d = _declarator(fn)
            params = d.child_by_field_name("parameters") if d is not None else None
        if name:
            out.append({
                "symbol_name": prefix + name, "type": "function_definition",
                "start_byte": outer.start_byte, "end_byte": outer.end_byte,
                "column": outer.start_point[1], "start_line": outer.start_point[0] + 1,
                "end_line": outer.end_point[0] + 1,
                "params": " ".join(params.text.decode().split()) if params is not None else "",
                "content": source[outer.start_byte:outer.end_byte].decode(errors="replace")})
    def visit(node, prefix=""):
        for child in node.children:
            fn = child
            if child.type == "decorated_definition":
                fn = child.child_by_field_name("definition") or child
            value = fn.child_by_field_name("value") if fn.type == "variable_declarator" else None
            if fn.type in FUNCS:
                add(fn, child, prefix)
                visit(fn, prefix + (_name(fn) or "") + ".")
            elif fn.type in CONTAINERS:
                visit(fn, prefix + (_name(fn) or "") + ".")
            elif value is not None and value.type in ARROWS:
                add(fn, fn.parent if fn.parent.type in DECLS else fn, prefix)
            elif fn.type == "rule_set" and fn.children:  # CSS rule, named by its selector
                add(fn, child, prefix, " ".join(fn.children[0].text.decode().split()))
            elif fn.type == "element" and _html_name(fn):
                add(fn, child, prefix, _html_name(fn))
                visit(fn, prefix)
            else:
                visit(child, prefix)
    visit(_parser(suffix).parse(source).root_node)

    # Fallback for procedural Python scripts without top-level def functions
    if suffix == ".py" and not out and source.strip():
        text = source.decode(errors="replace")
        out.append({
            "symbol_name": "__module__",
            "type": "module",
            "start_byte": 0,
            "end_byte": len(source),
            "column": 0,
            "start_line": 1,
            "end_line": max(1, len(text.splitlines())),
            "params": "",
            "content": text,
        })
    return out