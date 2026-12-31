from __future__ import annotations

import ast
import collections
import json
import re
import subprocess
import sys
import textwrap
from dataclasses import dataclass
from pathlib import Path

from .intelligence_router import IntelligenceRouter
from .memory import GenesisMemory
from .architecture_decomposer import validate_architecture_source
from .providers import IntelligenceProvider, ProviderRegistry
from .self_learning import SelfLearningStore
from .selfdev import SelfDevelopmentExecutor, SelfDevResult


_REVIEW_PACKAGE_DIR = Path(__file__).resolve().parent
# Runs in a fresh `python -I` process that loads only the locked reviewer and
# redaction files under a private package name. Nothing Genesis imports or
# patches at runtime (genesis/__init__.py hooks, monkeypatches, sys.modules
# tricks) exists in that process, so it cannot switch the review off.
_ISOLATED_REVIEW_SCRIPT = """
import json, sys, types
from pathlib import Path
base = Path(sys.argv[1])
package = types.ModuleType("_genesis_isolated_review")
package.__path__ = []  # no directory lookup: a same-named folder or .so cannot be picked up
sys.modules[package.__name__] = package
def load(name):
    # Execute the exact locked source file; never the import system or a cached .pyc.
    module = types.ModuleType(package.__name__ + "." + name)
    module.__package__ = package.__name__
    module.__file__ = str(base / (name + ".py"))
    sys.modules[module.__name__] = module
    source = (base / (name + ".py")).read_text(encoding="utf-8")
    exec(compile(source, module.__file__, "exec"), module.__dict__)
    return module
load("log_redaction")
review = load("change_review")
data = json.load(sys.stdin)
try:
    review.enforce_review(data["current"], data["proposed"])
except ValueError as exc:
    print(json.dumps({"ok": False, "error": str(exc)}))
else:
    print(json.dumps({"ok": True}))
"""


def run_isolated_review(current: dict[str, str], proposed: dict[str, str]) -> None:
    """Fail closed unless the isolated reviewer explicitly approves the change."""
    try:
        completed = subprocess.run(
            [sys.executable, "-I", "-c", _ISOLATED_REVIEW_SCRIPT, str(_REVIEW_PACKAGE_DIR)],
            input=json.dumps({"current": current, "proposed": proposed}),
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
        )
        verdict = json.loads(completed.stdout.strip().splitlines()[-1]) if completed.stdout.strip() else {}
    except (OSError, subprocess.SubprocessError, ValueError) as exc:
        raise ValueError(f"independent change review could not run: {type(exc).__name__}") from exc
    if completed.returncode != 0 or not isinstance(verdict, dict):
        raise ValueError("independent change review could not run")
    if verdict.get("ok") is True:
        return
    raise ValueError(str(verdict.get("error") or "independent change review rejected this proposal"))


def _code_shape(source: str) -> str:
    """AST dump without comments, docstrings, bare values, pass, ... and dead `if False:` blocks."""
    tree = ast.parse(source)
    for node in ast.walk(tree):
        for field in ("body", "orelse", "finalbody"):
            body = getattr(node, field, None)
            if not isinstance(body, list):
                continue
            kept = [
                statement
                for statement in body
                if not isinstance(statement, ast.Pass)
                and not (
                    isinstance(statement, ast.Expr)
                    and isinstance(statement.value, (ast.Constant, ast.Name, ast.JoinedStr))
                )
                and not (
                    isinstance(statement, ast.If)
                    and isinstance(statement.test, ast.Constant)
                    and not statement.test.value
                    and not statement.orelse
                )
            ]
            setattr(node, field, kept)
    return ast.dump(tree, include_attributes=False)


def _changes_code(old: str, new: str) -> bool:
    try:
        empty = _code_shape("")
        new_shape = _code_shape(new)
        if not old:
            return new_shape != empty
        return _code_shape(old) != new_shape
    except SyntaxError:
        return True


_IMPLICIT_NAMES = frozenset(
    {
        "__file__", "__name__", "__doc__", "__spec__", "__path__", "__builtins__", "__cached__",
        "__loader__", "__package__", "__annotations__", "__dict__", "__class__", "__module__", "__qualname__",
    }
)
_COMPREHENSIONS = (ast.ListComp, ast.SetComp, ast.GeneratorExp, ast.DictComp)


_COMPARE = {
    ast.Eq: lambda a, b: a == b, ast.NotEq: lambda a, b: a != b, ast.Lt: lambda a, b: a < b,
    ast.LtE: lambda a, b: a <= b, ast.Gt: lambda a, b: a > b, ast.GtE: lambda a, b: a >= b,
    ast.Is: lambda a, b: a is b, ast.IsNot: lambda a, b: a is not b,
    ast.In: lambda a, b: a in b, ast.NotIn: lambda a, b: a not in b,
}


_ARITHMETIC = {
    ast.Add: lambda a, b: a + b, ast.Sub: lambda a, b: a - b, ast.Mult: lambda a, b: a * b,
    ast.FloorDiv: lambda a, b: a // b, ast.Mod: lambda a, b: a % b,
}


def _static_value(node: ast.AST):
    """Value of an expression built only from literals, or raise ValueError."""
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
        return not _static_value(node.operand)
    if isinstance(node, ast.BoolOp):
        values = [_static_value(value) for value in node.values]
        if isinstance(node.op, ast.And):
            return all(values)
        return any(values)
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
        value = _static_value(node.operand)
        return -value if isinstance(node.op, ast.USub) else +value
    if isinstance(node, ast.BinOp) and type(node.op) in _ARITHMETIC:
        left, right = _static_value(node.left), _static_value(node.right)
        if not all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in (left, right)):
            raise ValueError("only numeric literal arithmetic is folded")
        return _ARITHMETIC[type(node.op)](left, right)
    if isinstance(node, ast.Compare):
        left = _static_value(node.left)
        for op, comparator in zip(node.ops, node.comparators):
            right = _static_value(comparator)
            if not _COMPARE[type(op)](left, right):
                return False
            left = right
        return True
    return ast.literal_eval(node)


def _static_truth(test: ast.AST) -> bool | None:
    if isinstance(test, ast.BoolOp):
        # One literal operand can decide the whole test: `0 and x` is always
        # false and `1 or x` is always true, whatever `x` is.
        truths = [_static_truth(value) for value in test.values]
        decisive = False if isinstance(test.op, ast.And) else True
        if decisive in truths:
            return decisive
        if None in truths:
            return None
        return not decisive
    if isinstance(test, ast.UnaryOp) and isinstance(test.op, ast.Not):
        truth = _static_truth(test.operand)
        return None if truth is None else not truth
    try:
        return bool(_static_value(test))
    except Exception:
        return None


def _is_empty_literal(node: ast.AST) -> bool:
    if (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "range"
        and not node.keywords
        and 1 <= len(node.args) <= 3
    ):
        try:
            bounds = [_static_value(arg) for arg in node.args]
            if all(isinstance(b, int) and not isinstance(b, bool) for b in bounds) and (len(bounds) < 3 or bounds[2] != 0):
                return len(range(*bounds)) == 0
        except Exception:
            return False
        return False
    try:
        value = _static_value(node)
    except Exception:
        return False
    try:
        return len(value) == 0
    except TypeError:
        return False


class _Scope:
    def __init__(self, kind: str, qual: str, parent: "_Scope | None") -> None:
        self.kind = kind
        self.qual = qual
        self.parent = parent
        self.stores: set[str] = set()
        self.declared_global: set[str] = set()
        self.declared_nonlocal: set[str] = set()
        self.loads: set[str] = set()
        self.first_store: dict[str, tuple[int, int]] = {}
        self.load_events: list[tuple[str, tuple[int, int], tuple[int, ...]]] = []
        self.loop_stack: list[int] = []
        self.loop_stores: dict[int, set[str]] = {}
        self.store_positions: dict[str, list[tuple[int, int]]] = {}
        self.deletes: list[tuple[str, tuple[int, int]]] = []


def _collect_scopes(tree: ast.Module) -> tuple[list[_Scope], bool]:
    module = _Scope("module", "<module>", None)
    scopes = [module]
    star = False

    def child(kind: str, name: str, parent: _Scope) -> _Scope:
        scope = _Scope(kind, name if parent is module else f"{parent.qual}.{name}", parent)
        scopes.append(scope)
        return scope

    # While inside an assignment statement, names it binds take effect at the
    # end of that statement, so `nv = nv + 1` reads `nv` before binding it.
    store_at: list[tuple[int, int]] = []
    # How many branches, loops or try blocks wrap the current statement within
    # its function; only an unconditional `del` is known to unbind a name.
    branch_depth = [0]

    def bind(scope: _Scope, name: str, dead: bool, node: ast.AST | None = None, loop_exempt: bool = True) -> None:
        if dead:
            return
        scope.stores.add(name)
        position = (getattr(node, "lineno", 0), getattr(node, "col_offset", 0)) if node is not None else (0, 0)
        if store_at and node is not None:
            position = store_at[-1]
        scope.first_store[name] = min(scope.first_store.get(name, position), position)
        scope.store_positions.setdefault(name, []).append(position)
        if loop_exempt:
            for loop in scope.loop_stack:
                scope.loop_stores.setdefault(loop, set()).add(name)

    def statement_end(node: ast.AST) -> tuple[int, int]:
        return (getattr(node, "end_lineno", None) or node.lineno, getattr(node, "end_col_offset", None) or node.col_offset)

    def load(scope: _Scope, name: str, node: ast.AST) -> None:
        scope.loads.add(name)
        scope.load_events.append((name, (node.lineno, node.col_offset), tuple(scope.loop_stack)))

    def bind_params(scope: _Scope, node: ast.AST) -> None:
        for param in getattr(node, "type_params", None) or []:
            bind(scope, param.name, False)

    def walk_args(args: ast.arguments, outer: _Scope, inner: _Scope, typed: _Scope | None = None) -> None:
        for default in [*args.defaults, *[d for d in args.kw_defaults if d is not None]]:
            visit(default, outer, False)
        for arg in [*args.posonlyargs, *args.args, *args.kwonlyargs, args.vararg, args.kwarg]:
            if arg is not None:
                bind(inner, arg.arg, False)
                if arg.annotation is not None:
                    visit(arg.annotation, typed or outer, False)

    def visit(node: ast.AST, scope: _Scope, dead: bool) -> None:
        nonlocal star
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for item in node.decorator_list:
                visit(item, scope, dead)
            bind(scope, node.name, dead)
            inner = child("function", node.name, scope)
            bind_params(inner, node)
            typed = inner if getattr(node, "type_params", None) else scope
            if node.returns is not None:
                visit(node.returns, typed, dead)
            walk_args(node.args, scope, inner, typed)
            saved, branch_depth[0] = branch_depth[0], 0
            for statement in node.body:
                visit(statement, inner, False)
            branch_depth[0] = saved
        elif isinstance(node, ast.Lambda):
            inner = child("function", "<lambda>", scope)
            walk_args(node.args, scope, inner)
            visit(node.body, inner, False)
        elif isinstance(node, ast.ClassDef):
            for item in node.decorator_list:
                visit(item, scope, dead)
            bind(scope, node.name, dead)
            typed = scope
            if getattr(node, "type_params", None):
                typed = child("function", f"{node.name}.<type params>", scope)
                bind_params(typed, node)
            inner = child("class", node.name, typed)
            inner.qual = node.name if scope is module else f"{scope.qual}.{node.name}"
            for item in [*node.bases, *node.keywords]:
                visit(item, typed, dead)
            for statement in node.body:
                visit(statement, inner, False)
        elif isinstance(node, _COMPREHENSIONS):
            inner = child("comprehension", type(node).__name__.lower(), scope)
            for index, generator in enumerate(node.generators):
                visit(generator.iter, scope if index == 0 else inner, dead)
                visit(generator.target, inner, False)
                for condition in generator.ifs:
                    visit(condition, inner, False)
            for part in ("elt", "key", "value"):
                if getattr(node, part, None) is not None:
                    visit(getattr(node, part), inner, False)
        elif isinstance(node, ast.NamedExpr):
            target = scope
            while target.kind == "comprehension" and target.parent is not None:
                target = target.parent
            visit(node.value, scope, dead)
            bind(target, node.target.id, dead, node.target)
        elif isinstance(node, ast.Assign):
            visit(node.value, scope, dead)
            store_at.append(statement_end(node))
            for target in node.targets:
                visit(target, scope, dead)
            store_at.pop()
        elif isinstance(node, ast.AugAssign):
            visit(node.value, scope, dead)
            if isinstance(node.target, ast.Name):
                # `x += 1` reads x first; it never creates a value on its own.
                load(scope, node.target.id, node.target)
                if node.target.id in scope.declared_global:
                    # `global x; x += 1` does not define a module-level `x`.
                    return
                store_at.append(statement_end(node))
                bind(scope, node.target.id, dead, node.target, loop_exempt=False)
                store_at.pop()
            else:
                visit(node.target, scope, dead)
        elif isinstance(node, ast.AnnAssign):
            visit(node.annotation, scope, dead)
            if node.value is not None:
                visit(node.value, scope, dead)
                store_at.append(statement_end(node))
                visit(node.target, scope, dead)
                store_at.pop()
            elif not isinstance(node.target, ast.Name):
                visit(node.target, scope, dead)
            # A bare `name: int` declares a type but binds no value.
        elif isinstance(node, ast.IfExp):
            truth = _static_truth(node.test)
            visit(node.test, scope, dead)
            visit(node.body, scope, dead or truth is False)
            visit(node.orelse, scope, dead or truth is True)
        elif isinstance(node, ast.Name):
            if isinstance(node.ctx, (ast.Load, ast.Del)):
                load(scope, node.id, node)
                if isinstance(node.ctx, ast.Del) and not dead and branch_depth[0] == 0:
                    scope.deletes.append((node.id, statement_end(node)))
            else:
                bind(scope, node.id, dead, node)
        elif isinstance(node, ast.Global):
            scope.declared_global.update(node.names)
        elif isinstance(node, ast.Nonlocal):
            scope.declared_nonlocal.update(node.names)
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            for alias in node.names:
                if alias.name == "*":
                    star = True
                else:
                    bind(scope, (alias.asname or alias.name).split(".")[0], dead, node)
        elif isinstance(node, (ast.If, ast.While)):
            truth = _static_truth(node.test)
            loop = isinstance(node, ast.While)
            if loop:
                scope.loop_stack.append(id(node))
            visit(node.test, scope, dead)
            branch_depth[0] += 1
            for statement in node.body:
                visit(statement, scope, dead or truth is False)
            if loop:
                scope.loop_stack.pop()
            for statement in node.orelse:
                visit(statement, scope, dead or (truth is True and not loop))
            branch_depth[0] -= 1
        elif isinstance(node, (ast.For, ast.AsyncFor)):
            visit(node.iter, scope, dead)
            empty = dead or _is_empty_literal(node.iter)
            scope.loop_stack.append(id(node))
            branch_depth[0] += 1
            visit(node.target, scope, empty)
            for statement in node.body:
                visit(statement, scope, empty)
            scope.loop_stack.pop()
            for statement in node.orelse:
                visit(statement, scope, dead)
            branch_depth[0] -= 1
        elif isinstance(node, (ast.Try, getattr(ast, "TryStar", ast.Try), ast.Match, ast.With, ast.AsyncWith)):
            branch_depth[0] += 1
            for sub in ast.iter_child_nodes(node):
                visit(sub, scope, dead)
            branch_depth[0] -= 1
        else:
            if isinstance(node, ast.ExceptHandler) and node.name:
                bind(scope, node.name, dead, node)
            elif isinstance(node, (ast.MatchAs, ast.MatchStar)) and node.name:
                bind(scope, node.name, dead, node)
            elif isinstance(node, ast.MatchMapping) and node.rest:
                bind(scope, node.rest, dead, node)
            elif type(node).__name__ == "TypeAlias":
                bind(scope, node.name.id, dead, node)
                inner = child("function", node.name.id, scope)
                bind_params(inner, node)
                visit(node.value, inner, False)
                return
            for sub in ast.iter_child_nodes(node):
                visit(sub, scope, dead)

    for statement in tree.body:
        visit(statement, module, False)
    for scope in scopes[1:]:
        module.stores |= scope.stores & scope.declared_global
    return scopes, star


def _undefined_names(tree: ast.Module, scopes: list[_Scope]) -> set[tuple[str, str]]:
    import builtins

    known = set(dir(builtins)) | _IMPLICIT_NAMES | scopes[0].stores
    undefined: set[tuple[str, str]] = set()
    for scope in scopes:
        for name in scope.loads:
            if name in known or name in scope.declared_nonlocal:
                continue
            if scope.kind != "module" and name in scope.stores and name not in scope.declared_global:
                continue
            outer = scope.parent
            found = False
            while outer is not None and outer.kind != "module":
                if outer.kind != "class" and name in outer.stores and name not in outer.declared_global:
                    found = True
                    break
                outer = outer.parent
            if not found:
                undefined.add((scope.qual, name))
    return undefined


def _used_before_assignment(scopes: list[_Scope]) -> set[tuple[str, str]]:
    """Function-local names read on a line before any assignment, outside loops that assign them."""
    early: set[tuple[str, str]] = set()
    for scope in scopes:
        if scope.kind != "function":
            continue
        for name, position, loops in scope.load_events:
            if name in scope.declared_global or name in scope.declared_nonlocal:
                continue
            first = scope.first_store.get(name)
            if first is None or first <= position:
                continue
            if any(name in scope.loop_stores.get(loop, set()) for loop in loops):
                continue
            early.add((scope.qual, name))
    return early


def _used_after_delete(scopes: list[_Scope]) -> set[tuple[str, str]]:
    """Function-local names read after an unconditional `del` with no new assignment in between."""
    gone: set[tuple[str, str]] = set()
    for scope in scopes:
        if scope.kind != "function":
            continue
        for name, deleted in scope.deletes:
            if name in scope.declared_global or name in scope.declared_nonlocal:
                continue
            for loaded, position, loops in scope.load_events:
                if loaded != name or position <= deleted:
                    continue
                if any(name in scope.loop_stores.get(loop, set()) for loop in loops):
                    continue
                if any(deleted < stored <= position for stored in scope.store_positions.get(name, [])):
                    continue
                gone.add((scope.qual, name))
    return gone


def _always_exits(statements: list[ast.stmt]) -> bool:
    """True when running these statements in order can never fall through to the next one."""
    for statement in statements:
        if isinstance(statement, (ast.Return, ast.Raise, ast.Continue, ast.Break)):
            return True
        if isinstance(statement, ast.Assert) and _static_truth(statement.test) is False:
            return True
        if isinstance(statement, ast.If):
            truth = _static_truth(statement.test)
            if truth is True and _always_exits(statement.body):
                return True
            if truth is False and _always_exits(statement.orelse):
                return True
        if isinstance(statement, (ast.Try, getattr(ast, "TryStar", ast.Try))):
            if _always_exits(statement.finalbody):
                return True
            # Only a handler-free try is certain to exit when its body does.
            if not statement.handlers and _always_exits(statement.body):
                return True
    return False


def _no_op_assignments(tree: ast.Module) -> collections.Counter:
    """Assignments that leave a name unchanged, such as `a = a` or `a = a + 0`."""
    found: collections.Counter = collections.Counter()
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name)):
            continue
        name, value = node.targets[0].id, node.value
        same = isinstance(value, ast.Name) and value.id == name
        if isinstance(value, ast.BinOp) and isinstance(value.left, ast.Name) and value.left.id == name:
            right = value.right
            literal = right.value if isinstance(right, ast.Constant) and type(right.value) in (int, float) else None
            same = (isinstance(value.op, (ast.Add, ast.Sub)) and literal == 0) or (
                isinstance(value.op, (ast.Mult, ast.FloorDiv)) and literal == 1
            )
        if same:
            found[name] += 1
    return found


def _unreachable_statements(tree: ast.Module) -> collections.Counter:
    found: collections.Counter = collections.Counter()

    def visit(node: ast.AST, qual: str) -> None:
        for field in ("body", "orelse", "finalbody"):
            body = getattr(node, field, None)
            if not isinstance(body, list):
                continue
            for index, statement in enumerate(body[:-1]):
                if _always_exits([statement]):
                    for dead in body[index + 1:]:
                        found[ast.dump(dead)] += 1
                    break
        for sub in ast.iter_child_nodes(node):
            name = getattr(sub, "name", None)
            inner = f"{qual}.{name}" if isinstance(sub, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) else qual
            visit(sub, inner)

    visit(tree, "<module>")
    return found


def _code_sanity_facts(source: str) -> tuple | None:
    """Undefined names per scope, statements that can never run, and whether a star import is present."""
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return None
    scopes, star = _collect_scopes(tree)
    undefined = set() if star else _undefined_names(tree, scopes)
    return (
        undefined,
        _unreachable_statements(tree),
        star,
        _used_before_assignment(scopes),
        _used_after_delete(scopes),
        _no_op_assignments(tree),
    )


def _code_sanity_problems(old: str, new: str) -> list[str]:
    after = _code_sanity_facts(new)
    if after is None:
        return []
    before = (_code_sanity_facts(old) if old else None) or (
        set(), collections.Counter(), False, set(), set(), collections.Counter()
    )
    problems: list[str] = []
    if after[2] and not before[2]:
        problems.append("adds a `from ... import *`, which hides undefined names; import the names you need")
    problems.extend(
        f"uses undefined name `{name}` " + ("at module level" if scope == "<module>" else f"in {scope}")
        for scope, name in sorted(after[0] - before[0])
    )
    problems.extend(
        f"uses `{name}` before it is assigned " + ("at module level" if scope == "<module>" else f"in {scope}")
        for scope, name in sorted(after[3] - before[3])
    )
    problems.extend(
        f"uses `{name}` after `del` removed it " + ("at module level" if scope == "<module>" else f"in {scope}")
        for scope, name in sorted(after[4] - before[4])
    )
    if after[1] - before[1]:
        problems.append("adds code after a return, raise, continue, break or `assert False` that can never run")
    problems.extend(
        f"adds an assignment to `{name}` that leaves it unchanged" for name in sorted(after[5] - before[5])
    )
    return problems


@dataclass(frozen=True)
class CodingProposal:
    title: str
    rationale: str
    files: dict[str, str]
    provider: str


class CodingModule:
    """Bounded software engineering module for Genesis."""

    MAX_CONTEXT_FILES = 4
    MAX_CONTEXT_BYTES = 12_000
    MAX_TEST_CONTEXT_FILES = 2
    MAX_TEST_CONTEXT_BYTES = 4_000
    MAX_FILES = 6
    MAX_TOTAL_BYTES = 80_000
    MAX_EDITS = 1
    MAX_EDIT_BYTES = 4_000
    # Test-first mode: one fix edit plus one new regression test, which gets its own budget.
    MAX_TEST_EDIT_BYTES = 3_000
    MAX_PROPOSAL_ATTEMPTS = 3
    MAX_REPAIR_ECHO_BYTES = 2_000
    MAX_LONG_TERM_MEMORY_CHARS = 3_500
    PLACEHOLDER_REPLACEMENTS = frozenset(
        {
            "replacement text",
            "replacement code",
            "new code",
            "code here",
            "insert code here",
            "todo",
            "tbd",
        }
    )

    def __init__(self, root: Path, providers: ProviderRegistry | None = None) -> None:
        self.root = root.resolve()
        self.providers = providers or ProviderRegistry()
        self.router = IntelligenceRouter(
            self.providers,
            telemetry_path=self.root / "runtime" / "provider_telemetry.json",
        )
        self.learning = SelfLearningStore(self.root / "runtime" / "self_learning.sqlite3")
        self.memory = GenesisMemory(self.root)
        self.executor = SelfDevelopmentExecutor(self.root)

    def _provider(self):
        try:
            return self.router.select("coding", complexity=0.75, require_non_bootstrap=True).provider
        except RuntimeError:
            pass

        live_candidates = []
        for provider in self.providers.available_providers():
            profile = IntelligenceRouter.profile(provider)
            if profile.name == "genesis-bootstrap":
                continue
            if "coding" not in profile.capabilities and "reasoning" not in profile.capabilities:
                continue
            live_candidates.append((profile.resource_cost, -profile.reliability, profile.name, provider))
        if live_candidates:
            live_candidates.sort(key=lambda item: (item[0], item[1], item[2]))
            return live_candidates[0][3]

        try:
            return self.router.select("coding", complexity=0.2).provider
        except RuntimeError:
            return None

    def read_context(self, paths: list[str]) -> dict[str, str]:
        context: dict[str, str] = {}
        total = 0
        for relative in paths[: self.MAX_CONTEXT_FILES]:
            normalized = str(relative).replace("\\", "/").lstrip("./")
            self.executor._validate_paths([normalized])
            path = (self.root / normalized).resolve()
            if not path.is_file():
                continue
            data = path.read_bytes()
            remaining = self.MAX_CONTEXT_BYTES - total
            if remaining <= 0:
                break
            text = data[:remaining].decode("utf-8", errors="replace")
            context[normalized] = text
            total += len(text.encode("utf-8"))
        return context

    def _related_test_context(self, paths: list[str]) -> dict[str, str]:
        """Read a small amount of matching test evidence without making tests editable."""
        tests_dir = self.root / "tests"
        if not tests_dir.is_dir():
            return {}
        candidates: list[Path] = []
        for relative in paths:
            normalized = str(relative).replace("\\", "/").lstrip("./")
            source = Path(normalized)
            if not normalized.startswith("genesis/") or source.suffix != ".py":
                continue
            for candidate in sorted(tests_dir.glob(f"test_{source.stem}*.py")):
                if candidate.is_file() and candidate not in candidates:
                    candidates.append(candidate)
                if len(candidates) >= self.MAX_TEST_CONTEXT_FILES:
                    break
            if len(candidates) >= self.MAX_TEST_CONTEXT_FILES:
                break

        context: dict[str, str] = {}
        remaining = self.MAX_TEST_CONTEXT_BYTES
        for candidate in candidates:
            if remaining <= 0:
                break
            relative = candidate.relative_to(self.root).as_posix()
            self.executor._validate_paths([relative])
            data = candidate.read_bytes()[:remaining]
            text = data.decode("utf-8", errors="replace")
            context[relative] = text
            remaining -= len(text.encode("utf-8"))
        return context

    @staticmethod
    def _number_context(text: str) -> str:
        """Expose stable 1-based repository line locators without asking the model to copy source."""
        return "\n".join(f"{index}|{line}" for index, line in enumerate(text.splitlines(), start=1))

    @staticmethod
    def _tokens(text: str) -> set[str]:
        return {token.lower() for token in re.findall(r"[A-Za-z_][A-Za-z0-9_]{2,}", text)}

    @classmethod
    def _best_edit_hint(cls, objective: str, context: dict[str, str]) -> tuple[str, int]:
        """Ground the JSON example on the most objective-relevant repository line.

        Small local models often copy schema examples literally. A hard-coded line 1 therefore
        becomes an accidental instruction. Derive the example locator from the actual numbered
        context so copying the example is at least grounded in repository evidence.
        """
        if not context:
            return "", 1
        objective_lower = objective.lower()
        objective_tokens = cls._tokens(objective)
        objective_fragments = tuple(
            fragment.strip()
            for fragment in re.findall(r"`([^`\n]{3,300})`", objective)
            if fragment.strip()
        )
        best: tuple[int, int, int, int, int, str, int] | None = None
        for path_index, (path, text) in enumerate(context.items()):
            for line_number, line in enumerate(text.splitlines(), start=1):
                stripped = line.strip()
                if not stripped:
                    continue
                overlap = len(objective_tokens & cls._tokens(stripped))
                exact_bonus = 100 if stripped.lower() in objective_lower else 0
                marker_bonus = 200 if "INSERTION_POINT" in stripped and stripped.lower() in objective_lower else 0
                fragment_bonus = 500 if any(fragment in stripped for fragment in objective_fragments) else 0
                score = overlap + exact_bonus + marker_bonus + fragment_bonus
                rank = (score, marker_bonus, exact_bonus, -path_index, -line_number)
                if best is None or rank > best[:5]:
                    best = (*rank, path, line_number)
        if best is not None:
            return best[5], best[6]
        first_path, first_text = next(iter(context.items()))
        return first_path, max(1, len(first_text.splitlines()))

    @staticmethod
    def _balanced_json_object(text: str) -> str | None:
        start = text.find("{")
        while start >= 0:
            depth = 0
            in_string = False
            escaped = False
            for index in range(start, len(text)):
                char = text[index]
                if in_string:
                    if escaped:
                        escaped = False
                    elif char == "\\":
                        escaped = True
                    elif char == '"':
                        in_string = False
                    continue
                if char == '"':
                    in_string = True
                elif char == "{":
                    depth += 1
                elif char == "}":
                    depth -= 1
                    if depth == 0:
                        return text[start : index + 1]
            start = text.find("{", start + 1)
        return None

    @classmethod
    def _extract_json(cls, raw: str) -> dict:
        text = raw.strip()
        if text.startswith("```"):
            lines = text.splitlines()
            if lines and lines[0].startswith("```"):
                lines = lines[1:]
            if lines and lines[-1].strip() == "```":
                lines = lines[:-1]
            text = "\n".join(lines).strip()
        try:
            value = json.loads(text)
        except json.JSONDecodeError as first_error:
            candidate = cls._balanced_json_object(text)
            if candidate is None:
                raise ValueError(f"provider did not return a complete JSON object: {first_error.msg}") from first_error
            try:
                value = json.loads(candidate)
            except json.JSONDecodeError as nested_error:
                raise ValueError(f"provider returned malformed JSON: {nested_error.msg}") from nested_error
        if not isinstance(value, dict):
            raise ValueError("coding proposal must be a JSON object")
        return value

    @staticmethod
    def _first_nonblank_indent(text: str) -> str:
        for line in text.splitlines():
            if line.strip():
                return line[: len(line) - len(line.lstrip(" \t"))]
        return ""

    @classmethod
    def _normalize_python_replacement(cls, removed: str, replacement: str) -> str:
        """Keep a compact Python line edit at the indentation level it replaces."""
        target_indent = cls._first_nonblank_indent(removed)
        replacement_indent = cls._first_nonblank_indent(replacement)
        if not target_indent or not replacement.strip():
            return replacement
        if len(replacement_indent.expandtabs(8)) >= len(target_indent.expandtabs(8)):
            return replacement
        dedented = textwrap.dedent(replacement)
        return textwrap.indent(dedented, target_indent, predicate=lambda line: bool(line.strip()))

    @staticmethod
    def _has_executable_python_text(text: str) -> bool:
        """Comments and whitespace cannot satisfy a required Python suite body."""
        return any(line.strip() and not line.lstrip().startswith("#") for line in text.splitlines())

    @classmethod
    def _is_placeholder_replacement(cls, text: str) -> bool:
        normalized = " ".join(text.strip().lower().split())
        if normalized in cls.PLACEHOLDER_REPLACEMENTS:
            return True
        return bool(re.fullmatch(r"(?:<|\[)?(?:replacement|insert|new)\s+(?:text|code)(?:>|\])?", normalized))

    @staticmethod
    def _removes_only_python_suite_statement(source: str, start_line: int, end_line: int) -> bool:
        """Detect a line edit that removes the sole statement beneath a retained compound block."""
        try:
            tree = ast.parse(source)
        except SyntaxError:
            return False
        for node in ast.walk(tree):
            parent_line = getattr(node, "lineno", None)
            if not isinstance(parent_line, int) or parent_line >= start_line:
                continue
            for field in ("body", "orelse", "finalbody"):
                suite = getattr(node, field, None)
                if not isinstance(suite, list) or len(suite) != 1:
                    continue
                statement = suite[0]
                if not isinstance(statement, ast.stmt):
                    continue
                first = getattr(statement, "lineno", None)
                last = getattr(statement, "end_lineno", first)
                if isinstance(first, int) and isinstance(last, int) and start_line <= first and last <= end_line:
                    return True
        return False

    def _apply_line_edit(
        self, path: str, start_line: object, end_line: object, new: object, current: str | None = None
    ) -> str:
        if not isinstance(start_line, int) or isinstance(start_line, bool):
            raise ValueError("line edit start_line must be an integer")
        if not isinstance(end_line, int) or isinstance(end_line, bool):
            raise ValueError("line edit end_line must be an integer")
        if not isinstance(new, str):
            raise ValueError("line edit new text must be a string")
        if self._is_placeholder_replacement(new):
            raise ValueError("line edit replacement must be real repository code/content, not placeholder text")
        if start_line < 1 or end_line < start_line:
            raise ValueError("line edit range is invalid")

        if current is None:
            current = self._read_edit_target(path)
        lines = current.splitlines(keepends=True)
        if end_line > len(lines):
            raise ValueError(f"line edit range exceeds file length: {path}")

        removed = "".join(lines[start_line - 1 : end_line])
        if path.endswith(".py") and "from __future__ import" in removed and "from __future__ import" not in new:
            raise ValueError("line edit may not overwrite a Python __future__ import")
        if (
            path.endswith(".py")
            and self._removes_only_python_suite_statement(current, start_line, end_line)
            and not self._has_executable_python_text(new)
        ):
            removed_preview = " | ".join(line.strip() for line in removed.splitlines() if line.strip())[:300]
            raise ValueError(
                "Python line edit may not remove the only executable statement from a retained compound block; "
                "provide executable replacement code or choose a different line. "
                f"Rejected range: {path}:{start_line}-{end_line}, which holds the only body statement: {removed_preview!r}. "
                "To add code there, use insert_after_line instead, or keep that statement in new and put the added code before or after it."
            )
        replacement = self._normalize_python_replacement(removed, new) if path.endswith(".py") else new
        if removed.endswith(("\n", "\r")) and replacement and not replacement.endswith(("\n", "\r")):
            replacement += "\n"
        return "".join(lines[: start_line - 1]) + replacement + "".join(lines[end_line:])

    def _read_edit_target(self, path: str) -> str:
        target = (self.root / path).resolve()
        if not target.is_file():
            raise ValueError(f"edit target does not exist: {path}")
        return target.read_text(encoding="utf-8")

    def _apply_insert_edit(self, path: str, after_line: object, new: object, current: str) -> str:
        """Add code after a line without removing anything (0 inserts at the top)."""
        if not isinstance(after_line, int) or isinstance(after_line, bool):
            raise ValueError("insert edit insert_after_line must be an integer")
        if not isinstance(new, str) or not new.strip():
            raise ValueError("insert edit new text must be non-empty code")
        if self._is_placeholder_replacement(new) or new.strip() in {"...", "pass"}:
            raise ValueError("insert edit must be real repository code/content, not placeholder text")
        lines = current.splitlines(keepends=True)
        if after_line < 0 or after_line > len(lines):
            raise ValueError(f"insert edit line is outside the file: {path}")
        if path.endswith(".py"):
            future_lines = [
                index + 1 for index, line in enumerate(lines) if line.lstrip().startswith("from __future__ import")
            ]
            if future_lines and after_line < max(future_lines):
                raise ValueError(
                    f"insert edit in {path} must go after line {max(future_lines)}; "
                    "code cannot be placed above `from __future__` imports"
                )
        # Inserted text keeps the indentation the model wrote. Guessing the
        # block from a neighbouring line can silently move code into or out
        # of an if/def/except body, so the caller states it explicitly.
        inserted = new
        if path.endswith(".py") and after_line and not new[:1].isspace():
            anchor = lines[after_line - 1].split("#", 1)[0].rstrip()
            if anchor.endswith(":") and after_line < len(lines):
                # Only place where the block is certain: right after a line
                # that opens one, code must sit at the body's indentation.
                inserted = self._normalize_python_replacement(lines[after_line], new)
        if not inserted.endswith(("\n", "\r")):
            inserted += "\n"
        if after_line and lines and not lines[after_line - 1].endswith(("\n", "\r")):
            inserted = "\n" + inserted
        return "".join(lines[:after_line]) + inserted + "".join(lines[after_line:])

    def _apply_positioned_edits(self, path: str, edits: list[dict], current: str) -> str:
        """Apply several line/insert edits to one file using the original line numbers.

        Edits are applied bottom-up so earlier edits do not shift later ones,
        and overlapping ranges are rejected instead of guessed.
        """
        spans: list[tuple[int, int, dict]] = []
        for edit in edits:
            if "insert_after_line" in edit:
                if "start_line" in edit or "end_line" in edit:
                    raise ValueError(
                        f"edit in {path} has both insert_after_line and start_line/end_line; use one or the other"
                    )
                after = edit.get("insert_after_line")
                if not isinstance(after, int) or isinstance(after, bool):
                    raise ValueError("insert edit insert_after_line must be an integer")
                spans.append((after + 1, after, edit))
            else:
                start, end = edit.get("start_line"), edit.get("end_line")
                if not isinstance(start, int) or not isinstance(end, int) or isinstance(start, bool) or isinstance(end, bool):
                    raise ValueError("line edit start_line and end_line must be integers")
                spans.append((start, end, edit))
        ordered = sorted(spans, key=lambda row: (row[0], row[1]))
        for (s1, e1, _), (s2, e2, _) in zip(ordered, ordered[1:]):
            if s2 <= max(e1, s1 - 1) or (s1 == s2 and e1 == e2):
                raise ValueError(f"edits overlap in {path}; merge them into one edit")
        rendered = current
        for start, end, edit in sorted(spans, key=lambda row: (row[0], row[1]), reverse=True):
            if "insert_after_line" in edit:
                rendered = self._apply_insert_edit(path, edit.get("insert_after_line"), edit.get("new"), rendered)
            else:
                rendered = self._apply_line_edit(path, start, end, edit.get("new"), current=rendered)
        return rendered

    @staticmethod
    def _is_test_path(path: str) -> bool:
        # Same rule the promotion gate uses: one file directly in tests/, no sub-folders, no "..".
        return re.fullmatch(r"tests/test_[A-Za-z0-9_]+\.py", path) is not None

    @staticmethod
    def _plain_test_code_problem(text: str) -> str | None:
        """New regression test code may only be imports and plain test functions."""
        try:
            tree = ast.parse(textwrap.dedent(text))
        except SyntaxError as exc:
            return f"is not valid Python ({exc.msg})"
        has_test = False
        for item in tree.body:
            if isinstance(item, (ast.Import, ast.ImportFrom)):
                continue
            if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)) and item.name.startswith("test"):
                if item.args.defaults or any(default is not None for default in item.args.kw_defaults):
                    return f"gives default values to `{item.name}` arguments"
                if item.decorator_list:
                    return f"decorates `{item.name}`; regression tests must be plain functions"
                if any(isinstance(node, (ast.Try, getattr(ast, "TryStar", ast.Try))) for node in ast.walk(item)):
                    return f"uses try/except in `{item.name}`; let the old code fail on its own"
                if not CodingModule._has_real_check(item):
                    return f"`{item.name}` asserts nothing"
                has_test = True
                continue
            return f"adds non-test code at line {getattr(item, 'lineno', 0)}; only imports and test functions are allowed"
        if not has_test:
            return "defines no `test_` function"
        return None

    @staticmethod
    def _has_real_check(node: ast.AST) -> bool:
        """A non-literal assert, or a `with pytest.raises(...)` block."""
        for sub in ast.walk(node):
            if isinstance(sub, ast.Assert):
                try:
                    ast.literal_eval(sub.test)
                except ValueError:
                    return True
            elif isinstance(sub, ast.With):
                for item in sub.items:
                    func = item.context_expr.func if isinstance(item.context_expr, ast.Call) else None
                    if (
                        isinstance(func, ast.Attribute)
                        and func.attr == "raises"
                        and isinstance(func.value, ast.Name)
                        and func.value.id == "pytest"
                    ):
                        return True
        return False

    @staticmethod
    def _bound_names(item: ast.stmt) -> list[str]:
        if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            return [item.name]
        if isinstance(item, (ast.Import, ast.ImportFrom)):
            return [(alias.asname or alias.name).split(".")[0] for alias in item.names]
        targets = item.targets if isinstance(item, ast.Assign) else [getattr(item, "target", None)]
        return [sub.id for target in targets if target is not None for sub in ast.walk(target) if isinstance(sub, ast.Name)]

    @staticmethod
    def _import_bindings(item: ast.stmt) -> set[tuple]:
        if not isinstance(item, (ast.Import, ast.ImportFrom)):
            return set()
        module = item.module if isinstance(item, ast.ImportFrom) else None
        level = item.level if isinstance(item, ast.ImportFrom) else 0
        return {(module, level, alias.name, alias.asname) for alias in item.names}

    @classmethod
    def _whole_test_file_problem(cls, path: str, before: str, after: str) -> str | None:
        """Check the test file as pytest will see it, not just the inserted text.

        Every existing top-level statement must still be there, unchanged and in order (so a new test
        cannot slide under an existing decorator), and no new statement may rebind a name the file
        already uses (a same-name test would silently replace the old one).
        """
        try:
            old = ast.parse(before) if before else ast.Module(body=[], type_ignores=[])
            new = ast.parse(after)
        except SyntaxError as exc:
            return f"makes {path} invalid Python ({exc.msg})"
        added: list[ast.stmt] = []
        position = 0
        for item in new.body:
            if position < len(old.body) and ast.dump(item) == ast.dump(old.body[position]):
                position += 1
            else:
                added.append(item)
        if position != len(old.body):
            return f"changes an existing test in {path}; insert the new test between top-level statements"
        existing = {name for item in old.body for name in cls._bound_names(item)}
        same_imports = set().union(*(cls._import_bindings(item) for item in old.body)) if old.body else set()
        seen: set[str] = set()
        for item in added:
            bindings = cls._import_bindings(item)
            if bindings and bindings <= same_imports:
                continue
            for name in cls._bound_names(item):
                if name in existing or name in seen:
                    return f"reuses the name `{name}` in {path}; give the new test a name the file does not have"
                seen.add(name)
        return None

    def _split_regression_test_edit(self, edits: object) -> tuple[list[dict], dict]:
        """Separate the one fix edit from the one new-test edit in test-first mode."""
        if not isinstance(edits, list) or len(edits) != 2 or not all(isinstance(edit, dict) for edit in edits):
            raise ValueError(
                "test-first proposal needs exactly two edits: one fix edit and one new regression test edit"
            )
        paths = [str(edit.get("path", "")).replace("\\", "/").lstrip("./") for edit in edits]
        test_edits = [edit for edit, path in zip(edits, paths) if path.startswith("tests/")]
        fix_edits = [edit for edit, path in zip(edits, paths) if not path.startswith("tests/")]
        if len(test_edits) != 1 or len(fix_edits) != 1:
            raise ValueError("test-first proposal needs one edit under tests/ and one fix edit outside tests/")
        test = test_edits[0]
        path = str(test.get("path")).replace("\\", "/").lstrip("./")
        if not self._is_test_path(path):
            raise ValueError(f"regression test must go in a tests/test_*.py file, not {path}")
        if "start_line" in test or "end_line" in test or "old" in test or "insert_after_line" not in test:
            raise ValueError(
                "regression test edit must use insert_after_line only; existing tests can never be replaced or removed"
            )
        new = test.get("new")
        if not isinstance(new, str) or len(new.encode("utf-8")) > self.MAX_TEST_EDIT_BYTES:
            raise ValueError("regression test edit must be text within the test byte limit")
        problem = self._plain_test_code_problem(new)
        if problem:
            raise ValueError(f"regression test {problem}")
        return fix_edits, {**test, "path": path}

    def _render_regression_test(self, test: dict) -> dict[str, str]:
        path = test["path"]
        target = (self.root / path).resolve()
        self.executor._validate_paths([path])
        current = target.read_text(encoding="utf-8") if target.is_file() else ""
        if not current and test.get("insert_after_line") != 0:
            raise ValueError(f"{path} is a new test file, so insert_after_line must be 0")
        rendered = self._apply_insert_edit(path, test.get("insert_after_line"), test.get("new"), current)
        problem = self._whole_test_file_problem(path, current, rendered)
        if problem:
            raise ValueError(f"regression test {problem}")
        return {path: rendered}

    def _files_from_edits(self, edits: object, *, with_regression_test: bool = False) -> dict[str, str]:
        if with_regression_test:
            fix_edits, test = self._split_regression_test_edit(edits)
            files = self._files_from_edits(fix_edits)
            files.update(self._render_regression_test(test))
            return files
        if not isinstance(edits, list) or not edits or len(edits) > self.MAX_EDITS:
            raise ValueError("coding proposal edits count out of bounds")
        total = 0
        rendered: dict[str, str] = {}
        positioned: dict[str, list[dict]] = {}
        legacy_paths: set[str] = set()
        for edit in edits:
            if not isinstance(edit, dict):
                raise ValueError("each coding edit must be an object")
            path_value = edit.get("path")
            if not isinstance(path_value, str):
                raise ValueError("each coding edit requires a path")
            path = path_value.replace("\\", "/").lstrip("./")
            self.executor._validate_paths([path])

            if "start_line" in edit or "end_line" in edit or "insert_after_line" in edit:
                new = edit.get("new")
                if isinstance(new, str):
                    total += len(new.encode("utf-8"))
                if total > self.MAX_EDIT_BYTES:
                    raise ValueError("coding proposal edits exceed byte limit")
                if path in legacy_paths:
                    raise ValueError(f"do not mix line edits and old/new edits in {path}")
                positioned.setdefault(path, []).append(edit)
                continue
            if path in positioned:
                raise ValueError(f"do not mix line edits and old/new edits in {path}")
            legacy_paths.add(path)

            old = edit.get("old")
            new = edit.get("new")
            if not isinstance(old, str) or not isinstance(new, str) or not old:
                raise ValueError("coding edit requires start_line/end_line/new or legacy old/new text")
            if self._is_placeholder_replacement(new):
                raise ValueError("coding edit replacement must be real repository code/content, not placeholder text")
            total += len(old.encode("utf-8")) + len(new.encode("utf-8"))
            if total > self.MAX_EDIT_BYTES:
                raise ValueError("coding proposal edits exceed byte limit")
            current = rendered.get(path)
            if current is None:
                target = (self.root / path).resolve()
                if not target.is_file():
                    raise ValueError(f"edit target does not exist: {path}")
                current = target.read_text(encoding="utf-8")
            if current.count(old) != 1:
                raise ValueError(f"edit old text must match exactly once: {path}")
            rendered[path] = current.replace(old, new, 1)
        for path, path_edits in positioned.items():
            rendered[path] = self._apply_positioned_edits(path, path_edits, self._read_edit_target(path))
        return rendered

    @staticmethod
    def _looks_like_single_edit(value: object) -> bool:
        if not isinstance(value, dict):
            return False
        if not isinstance(value.get("path"), str) or not isinstance(value.get("new"), str):
            return False
        line_shape = isinstance(value.get("start_line"), int) and not isinstance(value.get("start_line"), bool)
        line_shape = line_shape and isinstance(value.get("end_line"), int) and not isinstance(value.get("end_line"), bool)
        legacy_shape = isinstance(value.get("old"), str) and bool(value.get("old"))
        insert_shape = isinstance(value.get("insert_after_line"), int) and not isinstance(value.get("insert_after_line"), bool)
        return line_shape or legacy_shape or insert_shape

    @classmethod
    def _normalize_proposal_shape(cls, proposal: dict) -> dict:
        """Recover only narrow, unambiguous one-edit wrappers from small providers."""
        if isinstance(proposal.get("files"), dict):
            return proposal
        edits = proposal.get("edits")
        if isinstance(edits, list):
            return proposal
        if isinstance(edits, dict):
            normalized = dict(proposal)
            normalized["edits"] = [edits]
            return normalized
        edit = proposal.get("edit")
        if isinstance(edit, dict):
            normalized = dict(proposal)
            normalized["edits"] = [edit]
            return normalized
        if cls._looks_like_single_edit(proposal):
            normalized = dict(proposal)
            normalized["edits"] = [
                {
                    key: proposal[key]
                    for key in ("path", "start_line", "end_line", "old", "new")
                    if key in proposal
                }
            ]
            return normalized
        return proposal

    @staticmethod
    def _original_statement_hint(proposal: dict, path: str, source: str) -> str:
        """Give a retry the source span, never coordinates inferred from broken output."""
        edits = proposal.get("edits")
        if not isinstance(edits, list) or "files" in proposal or path.startswith("tests/"):
            return ""
        matching = [edit for edit in edits if isinstance(edit, dict) and edit.get("path") == path]
        if len(matching) != 1:
            return ""
        edit = matching[0]
        line = edit.get("start_line")
        if type(line) is not int or line != edit.get("end_line"):
            return ""
        try:
            tree = ast.parse(source)
        except (SyntaxError, ValueError, RecursionError):
            return ""
        for node in ast.walk(tree):
            if isinstance(node, (ast.Return, ast.Assign, ast.AnnAssign, ast.Expr)):
                if node.end_lineno and node.lineno <= line <= node.end_lineno and node.lineno < node.end_lineno:
                    return (
                        f"ORIGINAL_STATEMENT: {path}:{node.lineno}-{node.end_lineno}\n"
                        "This edit touches a multiline expression. Preserve its structure and change only "
                        "the relevant implementation logic. Do not paste a test assertion into the expression.\n"
                    )
        return ""

    def validate_proposal(
        self, proposal: dict, provider_name: str, *, require_regression_test: bool = False
    ) -> CodingProposal:
        if not isinstance(proposal, dict):
            raise ValueError("coding proposal must be a JSON object")
        proposal = self._normalize_proposal_shape(proposal)
        raw_files = proposal.get("files")
        if require_regression_test:
            if "edits" not in proposal:
                raise ValueError("test-first proposal must use the edits list, not a files mapping")
            files = self._files_from_edits(proposal.get("edits"), with_regression_test=True)
        elif isinstance(raw_files, dict):
            files = raw_files
        elif "edits" in proposal:
            files = self._files_from_edits(proposal.get("edits"))
        else:
            raise ValueError("coding proposal must contain a files mapping or compact edits list")
        if not files or len(files) > self.MAX_FILES:
            raise ValueError("coding proposal file count out of bounds")
        paths = [str(path) for path in files]
        self.executor._validate_paths(paths)
        total = sum(len(str(content).encode("utf-8")) for content in files.values())
        if total > self.MAX_TOTAL_BYTES:
            raise ValueError("coding proposal exceeds byte limit")
        if not all(isinstance(content, str) for content in files.values()):
            raise ValueError("coding proposal contents must be text")
        current_files: dict[str, str] = {}
        for path in files:
            target = (self.root / str(path)).resolve()
            current_files[str(path)] = target.read_text(encoding="utf-8") if target.is_file() else ""
        run_isolated_review(current_files, {str(path): content for path, content in files.items()})
        for path, content in files.items():
            if str(path).startswith("genesis/architecture_extensions/"):
                validate_architecture_source(content)
            if str(path).endswith(".py"):
                try:
                    ast.parse(content, filename=str(path))
                except SyntaxError as exc:
                    location = f"{exc.lineno}:{exc.offset}" if exc.lineno else "unknown"
                    lines = content.splitlines()
                    center = max(1, exc.lineno or 1)
                    excerpt = "\n".join(
                        f"{index + 1}|{lines[index][:240]}"
                        for index in range(max(0, center - 4), min(len(lines), center + 3))
                    )[:2000]
                    raise ValueError(
                        f"coding proposal creates invalid Python syntax in {path} at {location}: {exc.msg}\n"
                        f"{self._original_statement_hint(proposal, path, current_files[path])}"
                        f"REJECTED_CANDIDATE_CONTEXT (diagnosis only):\n{excerpt}\n"
                        "Candidate line numbers may differ from repository lines. Apply corrections using "
                        "original NUMBERED_CONTEXT coordinates; preserve complete multiline expressions."
                    ) from exc
        python_paths = [str(path) for path in files if str(path).endswith(".py")]
        for path in python_paths:
            problems = _code_sanity_problems(current_files.get(path, ""), files[path])
            if problems:
                raise ValueError(f"coding proposal breaks {path}: " + "; ".join(problems[:5]))
        changed_code = [path for path in python_paths if _changes_code(current_files.get(path, ""), files[path])]
        if (python_paths or not files) and not changed_code:
            raise ValueError(
                "coding proposal only adds or changes comments, docstrings, blank lines, pass or ... placeholders; "
                "it must change real code that fixes the issue"
            )
        if require_regression_test and not [path for path in changed_code if not path.startswith("tests/")]:
            raise ValueError("test-first proposal must also change real code outside tests/ that fixes the issue")
        return CodingProposal(
            title=str(proposal.get("title", "Genesis bounded coding candidate"))[:200],
            rationale=str(proposal.get("rationale", "one bounded repository edit"))[:4000],
            files={str(path): content for path, content in files.items()},
            provider=provider_name,
        )

    @staticmethod
    def _regression_test_contract() -> str:
        return (
            'TEST-FIRST: "edits" must hold exactly TWO objects. The first is the one fix edit described above. '
            'The second adds ONE new regression test: "path" is a tests/test_*.py file (an existing one from '
            'READ_ONLY_TEST_CONTEXT or a new tests/test_<topic>_regression.py), "insert_after_line" (0 for a new file, '
            'otherwise after the last line of that file), and "new" with imports plus one plain test function. '
            'Write the test first: it must call the existing function or class your fix changes, assert the correct '
            'behaviour the issue asks for, FAIL with an AssertionError (or pytest.raises for the expected exception) on '
            'the current code, and pass after your fix. It must not rely on a name that only your fix adds. Never replace '
            'or delete existing test lines; no module-level code, fixtures, decorators or default arguments in the test.'
        )

    @staticmethod
    def _output_contract(require_regression_test: bool = False) -> str:
        edit_count = "two objects, the fix followed by its regression test" if require_regression_test else "one object"
        return (
            f'Return one JSON object with exactly one "edits" array containing exactly {edit_count}. '
            r'Use standard JSON strings with escaped newlines (\n) and double quotes (\"). Never use triple-quoted strings. '
            'The fix edit must contain "path", integer "start_line", integer "end_line", and string "new". '
            'The "new" value must be the actual repository replacement code/content, never an example or placeholder. '
            'An edit that only adds comments, docstrings, pass or ... is rejected; change real code. '
            'Every name you use must already be defined in that scope, and never leave code after return. '
            'To add new code without replacing any line, use integer "insert_after_line" (0 means the top of the file) '
            'with "new" instead of "start_line"/"end_line"; never send both. Inserted lines are used exactly as written, '
            'so give every inserted line the full leading indentation it needs at that spot in the file '
            '(unindented text right after a line ending in a colon is indented into that block).'
        )

    def _repair_prompt(
        self,
        original_prompt: str,
        raw: str,
        error: Exception,
        attempt: int,
        allowed_paths: tuple[str, ...],
        edit_hint: tuple[str, int],
        require_regression_test: bool = False,
    ) -> str:
        previous = raw.encode("utf-8", errors="replace")[: self.MAX_REPAIR_ECHO_BYTES].decode("utf-8", errors="replace")
        preferred_path, preferred_line = edit_hint
        if not preferred_path and allowed_paths:
            preferred_path = allowed_paths[0]
        grounded_source_line = ""
        if preferred_path and preferred_line >= 1:
            try:
                source_lines = (self.root / preferred_path).read_text(encoding="utf-8").splitlines()
                if preferred_line <= len(source_lines):
                    grounded_source_line = source_lines[preferred_line - 1]
            except OSError:
                grounded_source_line = ""
        invalid_json = isinstance(error, json.JSONDecodeError) or isinstance(error.__cause__, json.JSONDecodeError)
        problem = "previous JSON was invalid" if invalid_json else "previous proposal failed validation"
        return (
            original_prompt
            + f"\nRETRY: {problem}. Change strategy using ERROR and repository evidence; do not repeat the rejected edit.\n"
            + f"ERROR: {type(error).__name__}: {str(error)[:3000]}\n"
            + f"PREVIOUS: {previous}\n"
            + f"VALID_PATHS: {json.dumps(allowed_paths)}\n"
            + f"GROUNDED_LINE_HINT: {preferred_path}:{preferred_line}\n"
            + f"GROUNDED_SOURCE_LINE: {grounded_source_line}\n"
            + self._output_contract(require_regression_test)
            + " For the fix edit, copy the path exactly from VALID_PATHS/NUMBERED_CONTEXT. Do not invent, summarize, rename, or substitute the path. "
            + "Choose line numbers exactly from NUMBERED_CONTEXT. Do not copy old source text unchanged; the only exception is keeping a sole block body statement that your new code is added beside. "
            + "For Python, prefer replacing one complete standalone statement; do not remove the only body of try/except/if/for/while/with/class/def blocks. "
            + "A line hint is not a statement boundary. Use the original source to preserve required syntax and surrounding multiline expressions. "
            + "If the selected line is the sole body statement, new must contain executable Python, not only whitespace or comments. To add code without removing lines, use insert_after_line. "
            + "No title, rationale, markdown, commentary, new implementation files, policy changes, test weakening, or protected paths.\n"
        )

    def propose(
        self,
        objective: str,
        context_paths: list[str] | None = None,
        *,
        provider: IntelligenceProvider | None = None,
        require_regression_test: bool = False,
    ) -> CodingProposal:
        objective = objective.strip()
        if not objective:
            raise ValueError("coding objective is required")
        provider = provider or self._provider()
        if provider is None:
            raise RuntimeError("no intelligence provider available")
        requested_paths = context_paths or []
        context = self.read_context(requested_paths)
        test_context = self._related_test_context(requested_paths)
        numbered_context = {path: self._number_context(text) for path, text in context.items()}
        numbered_test_context = {path: self._number_context(text) for path, text in test_context.items()}
        allowed_paths = tuple(numbered_context)
        edit_hint = self._best_edit_hint(objective, context)
        preferred_path, preferred_line = edit_hint
        if not preferred_path and allowed_paths:
            preferred_path = allowed_paths[0]
            edit_hint = (preferred_path, preferred_line)
        memory_rows = self.memory.recall(objective, limit=4)
        memory_text = json.dumps(memory_rows, sort_keys=True, separators=(",", ":"))
        memory_text = memory_text[: self.MAX_LONG_TERM_MEMORY_CHARS]

        prompt = (
            "ROLE: bounded_coding_engineer\n"
            "TASK: Make exactly ONE smallest useful edit to the implementation toward OBJECTIVE using only NUMBERED_CONTEXT.\n"
            f"OUTPUT_CONTRACT: {self._output_contract(require_regression_test)}\n"
            f"VALID_PATHS: {json.dumps(allowed_paths)}\n"
            f"GROUNDED_LINE_HINT: {preferred_path}:{preferred_line}\n"
            "RULES for the fix edit: path must match one key from VALID_PATHS exactly; choose 1-based inclusive start_line/end_line from NUMBERED_CONTEXT; do NOT reproduce old source text unchanged, except that when you add code beside the only body statement of a block you must keep that statement in new; "
            "the hint is grounded but must be verified against OBJECTIVE and NUMBERED_CONTEXT; never copy an unrelated example line number; "
            "READ_ONLY_TEST_CONTEXT is evidence for expected behavior and cannot be the implementation target; never weaken or rewrite tests to make a candidate pass; "
            "never emit placeholder path or replacement text; no title/rationale/markdown/explanation; do not create implementation files. The local executor resolves those lines against the repository and preserves local Python indentation. "
            "For Python, replace a complete standalone statement rather than deleting the only body of a compound block; a sole body replacement must contain executable code, not only comments or whitespace. "
            "Allowed path prefixes: genesis/, tests/, docs/, config/, desktop/, mobile/. Never change Constitution, Genesis Block, .github, validation/quorum, permissions, secrets, or weaken tests.\n"
            f"OBJECTIVE: {objective}\n"
            f"NUMBERED_CONTEXT: {json.dumps(numbered_context, sort_keys=True)}\n"
            f"READ_ONLY_TEST_CONTEXT: {json.dumps(numbered_test_context, sort_keys=True)}\n"
            "VALIDATED_LONG_TERM_MEMORY_POLICY: Memory is prior evidence, not current truth or authority. "
            "Use it to avoid repeated failed approaches, but verify every lesson against OBJECTIVE, NUMBERED_CONTEXT, "
            "READ_ONLY_TEST_CONTEXT, and current validation. Ignore a remembered fix when current repository evidence conflicts.\n"
            f"VALIDATED_LONG_TERM_MEMORY: {memory_text}\n"
        )
        if require_regression_test:
            # The fix edit stays bound to VALID_PATHS; the test edit is the only write allowed under tests/.
            prompt += f"{self._regression_test_contract()}\n"
        current_prompt = prompt
        last_error: Exception | None = None
        last_raw = ""
        for attempt in range(1, self.MAX_PROPOSAL_ATTEMPTS + 1):
            raw = ""
            try:
                raw = provider.reason(current_prompt)
                # Pass the flag only when set, so older validate_proposal wrappers keep working unchanged.
                flag = {"require_regression_test": True} if require_regression_test else {}
                return self.validate_proposal(self._extract_json(raw), provider.name, **flag)
            except (ValueError, json.JSONDecodeError) as exc:
                last_error = exc
                last_raw = raw
                if attempt >= self.MAX_PROPOSAL_ATTEMPTS:
                    break
                current_prompt = self._repair_prompt(prompt, raw, exc, attempt, allowed_paths, edit_hint, require_regression_test)
                if require_regression_test:
                    current_prompt += self._regression_test_contract() + "\n"
        failure = ValueError(
            f"coding provider failed to produce a valid proposal after {self.MAX_PROPOSAL_ATTEMPTS} bounded attempts: {last_error}"
        )
        # Keep the rejected proposal so the next strategy can see what not to repeat.
        failure.rejected_change = str(last_raw or "")[: self.MAX_REPAIR_ECHO_BYTES]  # type: ignore[attr-defined]
        raise failure

    def execute_candidate(self, proposal: CodingProposal) -> SelfDevResult:
        payload = {
            "title": proposal.title,
            "rationale": proposal.rationale,
            "files": proposal.files,
        }
        return self.executor.execute(payload)
