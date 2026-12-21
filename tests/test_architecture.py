"""The import rules in docs/architecture.md. A failure names the import that breaks a rule."""

from __future__ import annotations

import ast
from pathlib import Path

APP = Path(__file__).resolve().parent.parent / "app"

# Which feature may call which (services and models). Routes (the screens) may use any feature.
ALLOWED = {
    "core": set(),
    "people": {"core"},
    "capture": {"core"},
    "bank": {"core", "people"},
    "payments": {"core", "people", "bank", "suppliers", "bills"},
    "suppliers": {"core", "people", "payments", "bills"},
    "bills": {"core", "people", "suppliers", "payments", "capture", "ocr"},
    "ocr": {"core", "people", "capture", "suppliers", "bills"},
    "reports": {"core", "people", "bank", "suppliers", "payments", "bills"},
    "web": {"core", "people", "bank", "suppliers", "payments", "bills", "reports", "capture", "ocr"},
}
# A feature may read another feature's tables (models.py); only these may call its services.
MODELS_ONLY = {("payments", "suppliers"), ("payments", "bills"), ("suppliers", "bills"), ("bills", "ocr")}


def _module(path: Path) -> str:
    parts = list(path.relative_to(APP.parent).with_suffix("").parts)
    return ".".join(parts[:-1] if parts[-1] == "__init__" else parts)


def _imports() -> dict[str, list[tuple[str, list[str], int]]]:
    """module -> [(imported module, names, line)], counting imports inside functions too."""
    out: dict[str, list[tuple[str, list[str], int]]] = {}
    for path in APP.rglob("*.py"):
        mod = _module(path)
        found = []
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.ImportFrom) and node.module and node.module.startswith("app"):
                found.append((node.module, [a.name for a in node.names], node.lineno))
            elif isinstance(node, ast.Import):
                found += [(a.name, [], node.lineno) for a in node.names if a.name.startswith("app")]
        out[mod] = found
    return out


def _feature(mod: str) -> str:
    return mod.split(".")[1] if mod.count(".") else mod


def _is_screen(mod: str) -> bool:
    return mod in {"app.main", "app.web.home", "app.people.access"} or ".routes" in mod


def _target(imported: str, name: str, modules: set[str]) -> str:
    sub = f"{imported}.{name}"
    return sub if sub in modules else imported


def test_core_imports_no_feature() -> None:
    bad = [(m, i, ln) for m, imps in _imports().items() if _feature(m) == "core" for i, _, ln in imps
           if _feature(i) != "core"]
    assert not bad, "\n".join(map(str, bad))


def test_models_import_only_core() -> None:
    bad = [(m, i, ln) for m, imps in _imports().items() if m.endswith(".models") for i, _, ln in imps
           if _feature(i) != "core"]
    assert not bad, "\n".join(map(str, bad))


def test_features_depend_one_way() -> None:
    bad = []
    for mod, imps in _imports().items():
        if _is_screen(mod) or mod == "app":
            continue
        src = _feature(mod)
        for imported, _, line in imps:
            dst = _feature(imported)
            if dst == src or dst == "app":
                continue
            if (src, dst) in MODELS_ONLY and not imported.endswith(".models"):
                bad.append(f"{mod}:{line} may only read {dst}.models, not {imported}")
            elif dst not in ALLOWED.get(src, set()):
                bad.append(f"{mod}:{line} imports {imported} ({src} -> {dst} is not allowed)")
    assert not bad, "\n".join(map(str, bad))


def test_allowed_graph_has_no_cycle() -> None:
    graph = {src: {d for d in dsts if (src, d) not in MODELS_ONLY} for src, dsts in ALLOWED.items()}
    seen: dict[str, int] = {}

    def visit(node: str, path: list[str]) -> None:
        assert seen.get(node) != 1, f"cycle: {' -> '.join(path + [node])}"
        if seen.get(node) == 2:
            return
        seen[node] = 1
        for nxt in graph[node]:
            visit(nxt, path + [node])
        seen[node] = 2

    for feature in graph:
        visit(feature, [])


def test_no_import_cycle_between_modules() -> None:
    imports = _imports()
    modules = set(imports)
    graph = {m: {_target(i, n, modules) for i, names, _ in imps for n in (names or [""])} & modules
             for m, imps in imports.items()}
    state: dict[str, int] = {}

    def visit(node: str, path: list[str]) -> None:
        assert state.get(node) != 1, f"import cycle: {' -> '.join(path + [node])}"
        if state.get(node) == 2:
            return
        state[node] = 1
        for nxt in sorted(graph[node]):
            if nxt != node and not node.startswith(nxt + "."):  # a package importing its own module
                visit(nxt, path + [node])
        state[node] = 2

    for mod in sorted(graph):
        visit(mod, [])


def test_no_private_names_across_features_and_no_routes_imported() -> None:
    bad = []
    for mod, imps in _imports().items():
        for imported, names, line in imps:
            if _feature(imported) != _feature(mod):
                bad += [f"{mod}:{line} uses private {imported}.{n}" for n in names if n.startswith("_")]
            if ".routes" in imported and not (mod == "app.main" or mod.startswith(imported.rsplit(".", 1)[0])):
                bad.append(f"{mod}:{line} imports screens from {imported}")
    assert not bad, "\n".join(map(str, bad))


def test_template_names_are_unique_across_features() -> None:
    names = [p.name for p in APP.glob("*/templates/*.html")]
    assert len(names) == len(set(names)), sorted(n for n in names if names.count(n) > 1)
