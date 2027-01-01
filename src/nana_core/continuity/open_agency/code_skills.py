"""Generated Python skills: test/review/hash/isolated enable/rollback, no install.

Only the exact bwrap-isolated pure-data transform realm is available. CPython
private names or AST inspection are not represented as a general sandbox.
"""

import ast, json, os, re, shutil, subprocess, tempfile, time
from pathlib import Path
from typing import Annotated, Literal, Any, Protocol
from pydantic import Field
from ...contracts import DTO, CoreError
from ...storage import canonical, digest, uid
from ..records import RecordService
from .world import bounded_data


class CodeSpec(DTO):
    name: str = Field(pattern=r"^[a-z][a-z0-9._-]{0,63}$")
    revision: int = Field(ge=1)
    purpose: str = Field(min_length=1, max_length=512)
    contract: Literal["JSON_PURE_TRANSFORM_V1"] = "JSON_PURE_TRANSFORM_V1"
    skill_kind: Literal["BOUNDED_DATA", "BOUNDED_ANALYSIS_WORKFLOW"] = "BOUNDED_DATA"
    task: str = Field(pattern=r"^[A-Z][A-Z0-9_]{1,63}$")
    input_limit: int = Field(default=8192, ge=1, le=8192)
    output_limit: int = Field(default=8192, ge=1, le=8192)


class CodeCandidate(DTO):
    source_record_ids: tuple[str, ...] = Field(default=(), max_length=8)
    provenance: Literal["GENERATED_CODE_NOT_AUTHORITY"] = "GENERATED_CODE_NOT_AUTHORITY"
    source: str = Field(min_length=1, max_length=8192)


class InputRename(DTO):
    """One literal top-level key change to a reviewed transform."""
    parent: str
    old: str = Field(pattern=r"^[a-zA-Z][a-zA-Z0-9_]{0,63}$")
    new: str = Field(pattern=r"^[a-zA-Z][a-zA-Z0-9_]{0,63}$")

    def apply(self, source):
        tree = ast.parse(source)
        changed = False
        for node in ast.walk(tree):
            if (isinstance(node, ast.Subscript) and isinstance(node.value, ast.Name)
                    and node.value.id == "data" and isinstance(node.slice, ast.Constant)
                    and node.slice.value == self.old):
                node.slice.value = self.new
                changed = True
        if not changed:
            raise CoreError("SKILL_INPUT_RENAME_UNAVAILABLE")
        updated = ast.unparse(tree)
        static_check(updated)
        return CodeCandidate(source=updated)


_PATH = r"^[a-zA-Z][a-zA-Z0-9_]{0,63}(\.[a-zA-Z][a-zA-Z0-9_]{0,63}){0,2}$"


# Versioned, qualified names are still literal labels. Separators occur
# only between words. They never select a path, pattern or executable.
ROW_LABEL = r"[a-zA-Z0-9_-]+(?:[ /@.][a-zA-Z0-9_-]+)*"
_Label = Annotated[str, Field(max_length=64, pattern=rf"^{ROW_LABEL}$")]


class RowMatch(DTO):
    field: str = Field(pattern=_PATH)
    equals: _Label | Annotated[tuple[_Label, ...], Field(min_length=2, max_length=4)] | Annotated[int, Field(strict=True, ge=0, le=999999999)]

    @property
    def choices(self):
        return self.equals if isinstance(self.equals, tuple) else (self.equals,)

    def predicate(self, test):
        # Compile to the same literal equalities already reviewed by static_check.
        tests = [ast.Compare(left=test, ops=[ast.Eq()], comparators=[ast.Constant(value=v)])
                 for v in self.choices]
        if type(self.equals) is int:
            # JSON booleans and integral floats also compare equal to ints
            # in Python. Preserve the requested type on future inputs.
            def check(kind):
                return ast.Call(func=ast.Name(id="isinstance", ctx=ast.Load()),
                                args=[test, ast.Name(id=kind, ctx=ast.Load())], keywords=[])
            return ast.BoolOp(op=ast.And(), values=[
                check("int"), ast.Compare(left=check("bool"), ops=[ast.Eq()], comparators=[ast.Constant(False)]),
                tests[0],
            ])
        return tests[0] if len(tests) == 1 else ast.BoolOp(op=ast.Or(), values=tests)

    def item_field(self, column):
        """A path explicitly below the flattened column selects list elements."""
        prefix = column + "."
        return self.field[len(prefix):] if self.field.startswith(prefix) else None


def _reads_outer_data(node):
    """Find a load of the transform argument in an approved expression."""
    if isinstance(node, ast.Name):
        return node.id == "data" and isinstance(node.ctx, ast.Load)
    if isinstance(node, (ast.ListComp, ast.GeneratorExp)):
        # A comprehension binding data shadows it throughout its scope.
        # Only the first iterable is evaluated in the enclosing scope.
        if any(isinstance(name, ast.Name) and name.id == "data"
               for clause in node.generators for name in ast.walk(clause.target)):
            return _reads_outer_data(node.generators[0].iter)
    return any(_reads_outer_data(child) for child in ast.iter_child_nodes(node))


class InputField(DTO):
    """Project one explicitly named path from a JSON object or each row."""
    parent: str
    each: bool | Literal["values", "flatten", "map"] = False
    field: str = Field(pattern=_PATH)
    where: RowMatch | None = None
    outer_where: RowMatch | None = None
    outer_and: RowMatch | None = None
    item_and: RowMatch | None = None
    item_fields: tuple[str, ...] = Field(default=(), max_length=8)
    item_names: tuple[str, ...] = Field(default=(), max_length=8)

    @staticmethod
    def valid_path(name):
        return bool(re.fullmatch(_PATH, name))

    def apply(self, source):
        tree = ast.parse(source)
        names = [node for node in ast.walk(tree) if isinstance(node, ast.Name) and node.id == "data"]
        if not names:
            raise CoreError("SKILL_INPUT_FIELD_UNAVAILABLE")
        if any(not isinstance(node.ctx, ast.Load) for node in names):
            # Only these adapters compose whole expressions. A direct
            # name rewrite would also modify the parent's local bindings.
            if self.each not in ("flatten", "map") or not _reads_outer_data(tree):
                raise CoreError("SKILL_INPUT_FIELD_UNAVAILABLE")

        path = self.field.split(".")
        each = self.each
        where = self.where
        if self.item_fields and (each not in ("map", "flatten") or len(set(self.item_fields)) != len(self.item_fields)
                or not all(self.valid_path(key) and ("." not in key or
                    (self.item_names and key.startswith("row.") and key.count(".") == 1))
                    for key in self.item_fields)
                or all(key.startswith("row.") for key in self.item_fields)):
            raise CoreError("SKILL_INPUT_FIELD_UNAVAILABLE")
        if self.item_names and (len(self.item_names) != len(self.item_fields)
                or len(set(self.item_names)) != len(self.item_names)
                or not all(self.valid_path(key) and "." not in key for key in self.item_names)):
            raise CoreError("SKILL_INPUT_FIELD_UNAVAILABLE")
        if self.outer_where:
            if (each not in ("flatten", "map") or self.outer_where.item_field(self.field)
                    or (not where and each != "map") or (where and not where.item_field(self.field))):
                raise CoreError("SKILL_INPUT_FIELD_UNAVAILABLE")
        if self.outer_and and (not self.outer_where or self.outer_and.item_field(self.field)
                or self.outer_and.field == self.outer_where.field or not where):
            raise CoreError("SKILL_INPUT_FIELD_UNAVAILABLE")
        if self.item_and and (each not in ("flatten", "map") or not where
                or not where.item_field(self.field) or not self.item_and.item_field(self.field)
                or where.field == self.item_and.field):
            raise CoreError("SKILL_INPUT_FIELD_UNAVAILABLE")
        if where and not each:
            raise CoreError("SKILL_INPUT_FIELD_UNAVAILABLE")
        if each in ("flatten", "map"):
            # Feed the reviewed expression arrays in source order.
            # No wrapper or other column is visible to the parent transform.
            value = ast.Name(id="row", ctx=ast.Load())
            for key in path:
                value = ast.Subscript(value=value, slice=ast.Constant(key), ctx=ast.Load())
            # List concatenation also rejects a string or mapping on a
            # later call, instead of silently iterating characters or keys.
            outer = inner = ""
            for match in (self.outer_where, self.outer_and, where, self.item_and):
                if not match:
                    continue
                field = match.item_field(self.field)
                test = ast.Name(id="item" if field else "row", ctx=ast.Load())
                for key in (field or match.field).split("."):
                    test = ast.Subscript(value=test, slice=ast.Constant(key), ctx=ast.Load())
                condition = f" if {ast.unparse(match.predicate(test))}"
                if field:
                    inner += condition
                else:
                    outer += condition
            # Filter on source metadata before passing only the requested
            # columns to the reviewed parent, in either grouping mode.
            output = "item"
            if self.item_fields:
                columns = zip(self.item_fields, self.item_names or self.item_fields, strict=True)
                # Only an explicitly qualified and renamed report field
                # may cross into a projected item. Never pass the wrapper.
                output = "{" + ", ".join(
                    f"{name!r}: row[{key[4:]!r}]" if key.startswith("row.") else f"{name!r}: item[{key!r}]"
                    for key, name in columns) + "}"
            if each == "map":
                if outer and not self.outer_where:
                    raise CoreError("SKILL_INPUT_FIELD_UNAVAILABLE")
                # Keep one result per selected report, including empty selections.
                items = ast.unparse(value) + " + []"
                if inner or self.item_fields:
                    items = f"[{output} for item in {items}{inner}]"
                before = f"def transform(data): return [{items} for row in data{outer}]"
                batch = InputBatch(parent=self.parent, field=self.field).apply(source)
                return InputPipeline.compose(before, batch.source)
            before = (f"def transform(data): return [{output} for row in data{outer} "
                      f"for item in {ast.unparse(value)} + []{inner}]")
            return InputPipeline.compose(before, source)

        class ProjectField(ast.NodeTransformer):
            def visit_Name(self, node):
                if node.id != "data":
                    return node
                value = ast.Name(id="fieldrow", ctx=ast.Load()) if each else node
                if each == "values":
                    value = ast.Subscript(value=node, slice=value, ctx=ast.Load())
                conditions = []
                if where:
                    test = value
                    for key in where.field.split("."):
                        test = ast.Subscript(value=test, slice=ast.Constant(value=key), ctx=ast.Load())
                    conditions.append(where.predicate(test))
                for field in path:
                    value = ast.Subscript(value=value, slice=ast.Constant(value=field), ctx=ast.Load())
                if each:
                    # The comprehension binds only its own element, so it
                    # cannot capture a name used by the original transform.
                    return ast.ListComp(elt=value, generators=[ast.comprehension(
                        target=ast.Name(id="fieldrow", ctx=ast.Store()),
                        iter=(ast.Call(func=ast.Name(id="sorted", ctx=ast.Load()), args=[node], keywords=[])
                              if each == "values" else node), ifs=conditions, is_async=0)])
                return value

        updated = ast.unparse(ProjectField().visit(tree))
        static_check(updated)
        return CodeCandidate(source=updated)


class InputFields(DTO):
    """Supply an existing object transform with only the named scalar leaves."""
    parent: str
    paths: tuple[str, ...] = Field(min_length=2, max_length=8)

    def apply(self, source):
        keys, values = [], []
        for path in self.paths:
            root, dot, _ = path.partition(".")
            if not dot or not InputField.valid_path(path) or root in keys:
                raise CoreError("SKILL_INPUT_FIELD_UNAVAILABLE")
            keys.append(root)
            value = ast.Name(id="data", ctx=ast.Load())
            for field in path.split("."):
                value = ast.Subscript(value=value, slice=ast.Constant(value=field), ctx=ast.Load())
            values.append(value)
        projection = ast.Dict(keys=[ast.Constant(value=k) for k in keys], values=values)
        before = "def transform(data): return " + ast.unparse(projection)
        return InputPipeline.compose(before, source)


class InputPipeline(DTO):
    """Use a reviewed transform to supply the input of another one."""
    preprocess: str
    parent: str
    field: str | None = Field(default=None, pattern=_PATH)

    def apply(self, before, after):
        if self.field:
            before = InputField(parent=self.preprocess, field=self.field).apply(before).source

        return self.compose(before, after)

    @staticmethod
    def compose(before, after):
        def expression(source):
            statements = ast.parse(source).body[0].body
            if len(statements) != 1 or not isinstance(statements[0], ast.Return) or not statements[0].value:
                raise CoreError("SKILL_INPUT_PIPELINE_UNAVAILABLE")
            return statements[0].value

        # The outer iterable is evaluated once with the original input.
        # The comprehension binds data locally for the second expression.
        # No function lookup, new builtin or host call enters the sandbox.
        tree = ast.parse("def transform(data): return [result for data in [initial]][0]")
        stage = tree.body[0].body[0].value.value
        stage.generators[0].iter.elts[0] = expression(before)
        stage.elt = expression(after)
        updated = ast.unparse(tree)
        static_check(updated)
        return CodeCandidate(source=updated)


class InputBatch(DTO):
    """Apply one reviewed field-specific pipeline independently to each report."""
    parent: str
    field: str = Field(pattern=_PATH)

    def apply(self, source):
        statements = ast.parse(source).body[0].body
        if len(statements) != 1 or not isinstance(statements[0], ast.Return) or not statements[0].value:
            raise CoreError("SKILL_INPUT_PIPELINE_UNAVAILABLE")
        # Bind one row at a time. The inner pipeline retains its own
        # comprehension scope and never receives the other rows.
        tree = ast.parse("def transform(data): return [result for data in data]")
        tree.body[0].body[0].value.elt = statements[0].value
        updated = ast.unparse(tree)
        static_check(updated)
        return CodeCandidate(source=updated)


def adapted_parents(body):
    if batch := body.get("input_batch"):
        return (batch["parent"],)
    if chain := body.get("input_pipeline"):
        return chain["preprocess"], chain["parent"]
    parent = (body.get("input_fields") or body.get("input_field") or body.get("input_rename") or {}).get("parent")
    return (parent,) if parent else ()


def reviewed_source_digest(source, lineage):
    """Older hosts must not enable a pipeline as a standalone program."""
    sha = static_check(source)
    if lineage.get("input_field", {}).get("outer_and"):
        return digest(["INPUT_ROW_CONJUNCTION_V1", sha, lineage["input_field"]])
    if lineage.get("input_field", {}).get("item_and"):
        return digest(["INPUT_ITEM_CONJUNCTION_V1", sha, lineage["input_field"]])
    if lineage.get("input_field", {}).get("each") == "map":
        version = "INPUT_MAP_V2" if lineage["input_field"].get("outer_where") else "INPUT_MAP_V1"
        return digest([version, sha, lineage["input_field"]])
    if lineage.get("input_field", {}).get("each") == "flatten":
        return digest(["INPUT_FLATTEN_V1", sha, lineage["input_field"]])
    if "input_fields" in lineage:
        return digest(["INPUT_FIELDS_V1", sha, lineage["input_fields"]])
    if "input_batch" in lineage:
        return digest(["INPUT_BATCH_V1", sha, lineage["input_batch"]])
    if "input_pipeline" in lineage:
        return digest(["INPUT_PIPELINE_V1", sha, lineage["input_pipeline"]])
    return sha


class CodeProposerPort(Protocol):
    def implement(self, spec: CodeSpec, diagnostic: str | None = None) -> CodeCandidate: ...


class FixtureCodeProposer:
    def implement(self, spec, diagnostic=None):
        if spec.task == "FRACTIONAL_TOTAL":
            source = (
                "def transform(data):\n    return sum(x for x in data if isinstance(x, (int, float)))\n"
                if diagnostic
                else "def transform(data):\n    return sum(int(x) for x in data if isinstance(x, (int, float)))\n"
            )
        elif spec.task == "UNICODE_TOKENS":
            source = "def transform(data):\n    return data.split()\n"
        else:
            raise CoreError("FIXTURE_CODE_TASK_UNAVAILABLE")
        return CodeCandidate(source=source)


TRANSFORM_BUILTINS = frozenset({"sum", "len", "sorted", "min", "max", "isinstance", "int", "float", "str", "list", "bool", "enumerate", "utc_seconds"})
TRANSFORM_METHODS = frozenset({"split", "casefold", "lower", "strip", "lstrip", "startswith"})


def static_check(source):
    if type(source) is not str or len(source.encode()) > 8192:
        raise CoreError("SKILL_SOURCE_BOUND")
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError):
        raise CoreError("SKILL_SYNTAX_REJECTED") from None
    if (
        len(tree.body) != 1
        or not isinstance(tree.body[0], ast.FunctionDef)
        or tree.body[0].name != "transform"
        or tree.body[0].decorator_list
        or len(tree.body[0].args.args) != 1
        or tree.body[0].args.args[0].arg != "data"
        or tree.body[0].args.defaults
        or tree.body[0].args.kwonlyargs
        or tree.body[0].args.vararg
        or tree.body[0].args.kwarg
    ):
        raise CoreError("SKILL_CONTRACT_REJECTED")
    allowed = (
        ast.Module,
        ast.FunctionDef,
        ast.arguments,
        ast.arg,
        ast.Return,
        ast.Expr,
        ast.Name,
        ast.Load,
        ast.Store,
        ast.Constant,
        ast.Call,
        ast.Attribute,
        ast.GeneratorExp,
        ast.ListComp,
        ast.comprehension,
        ast.Tuple,
        ast.List,
        ast.Dict,
        ast.IfExp,
        ast.Compare,
        ast.Eq,
        ast.NotEq,
        ast.Lt,
        ast.LtE,
        ast.Gt,
        ast.GtE,
        ast.BinOp,
        ast.Add,
        ast.Sub,
        ast.Mult,
        ast.Div,
        ast.Mod,
        ast.UnaryOp,
        ast.USub,
        ast.BoolOp,
        ast.And,
        ast.Or,
        ast.Subscript,
        ast.Slice,
    )
    membership = False
    floor_division = False
    unsupported_iteration = False
    unsupported_quantifier = False
    for n in ast.walk(tree):
        if isinstance(n, ast.FloorDiv):
            # Report only after all operands have passed static inspection.
            # This operator remains outside the execution allowlist.
            floor_division = True
            continue
        if isinstance(n, (ast.In, ast.NotIn)):
            # Still reject before compilation. Check the entire tree so a
            # disallowed call cannot be recategorized as a repairable operator.
            membership = True
            continue
        if not isinstance(n, allowed):
            raise CoreError("SKILL_STATIC_REJECTED")
        if isinstance(n, ast.Name) and n.id.startswith("_"):
            raise CoreError("SKILL_STATIC_REJECTED")
        if isinstance(n, ast.Attribute) and n.attr not in TRANSFORM_METHODS:
            raise CoreError("SKILL_STATIC_REJECTED")
        if (isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in {"all", "any"}
                and len(n.args) == 1 and isinstance(n.args[0], (ast.GeneratorExp, ast.ListComp))):
            # Inspect every operand first. Only an otherwise allowed expression
            # may receive a diagnostic, and the rejected source never runs.
            unsupported_quantifier = True
            continue
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in {"zip", "range"}:
            # No execution or disclosure of this source. Finish checking the
            # rest of the tree before classifying a replaceable iterator.
            unsupported_iteration = True
            continue
        if isinstance(n, ast.Call) and not (
            (isinstance(n.func, ast.Name) and n.func.id in TRANSFORM_BUILTINS)
            or (
                isinstance(n.func, ast.Attribute)
                and n.func.attr in TRANSFORM_METHODS
            )
        ):
            raise CoreError("SKILL_STATIC_REJECTED")
    if unsupported_iteration:
        raise CoreError("SKILL_ITERATION_REJECTED")
    if unsupported_quantifier:
        raise CoreError("SKILL_QUANTIFIER_REJECTED")
    if membership:
        raise CoreError("SKILL_MEMBERSHIP_REJECTED")
    if floor_division:
        raise CoreError("SKILL_FLOOR_DIVISION_REJECTED")
    compile(tree, "generated-skill", "exec")  # compilation only; execution is isolated
    return digest(source.encode())


class IsolatedSkillRunner:
    """No host workspace mounts; runtime data/controller never enter the child."""

    def __init__(self):
        self.available = None

    def qualify(self):
        """Actual same-policy namespace probe; optional readiness, never a Grant."""
        if not shutil.which("bwrap"):
            return {"state": "UNAVAILABLE", "code": "BWRAP_NOT_FOUND", "execution_authority": False}
        try:
            with tempfile.TemporaryDirectory(prefix="skill-probe-") as directory:
                parent = Path(directory)
                root = parent / "work"
                root.mkdir(mode=0o700)
                marker = parent / "host-only"
                marker.write_text("TEST_ONLY_NOT_SECRET")
                namespaces = {
                    name: os.readlink("/proc/self/ns/" + name) for name in ("user", "mnt", "pid", "net", "ipc", "uts")
                }
                (root / "request.json").write_text(canonical({"namespaces": namespaces, "host_marker": str(marker)}))
                (root / "runner.py").write_bytes(Path(__file__).with_name("skill_runner.py").read_bytes())
                command = self._command(root) + ["--qualify"]
                proc = subprocess.run(
                    command,
                    stdin=subprocess.DEVNULL,
                    capture_output=True,
                    env={"PATH": os.defpath, "NANA_SANDBOX_PROBE": "HOST_ONLY_TEST_MARKER"},
                    timeout=3,
                    check=False,
                )
                if proc.returncode:
                    return {
                        "state": "UNAVAILABLE",
                        "code": "BWRAP_NAMESPACE_OR_RUNTIME_DENIED",
                        "execution_authority": False,
                    }
                if len(proc.stdout) > 8192:
                    raise ValueError("PROBE_OUTPUT_BOUND")
                checks = json.loads(proc.stdout)
                expected = {name + "_namespace" for name in namespaces} | {
                    "host_paths_absent",
                    "host_env_absent",
                    "no_new_privs",
                    "no_capabilities",
                    "readonly_work",
                }
                if (
                    type(checks) is not dict
                    or set(checks) != expected
                    or any(value is not True for value in checks.values())
                ):
                    return {"state": "BLOCKED", "code": "SKILL_ISOLATION_PROBE_FAILED", "execution_authority": False}
                return {
                    "state": "AVAILABLE",
                    "code": "BWRAP_ISOLATION_VERIFIED",
                    "checks": checks,
                    "execution_authority": False,
                }
        except subprocess.TimeoutExpired:
            return {"state": "UNAVAILABLE", "code": "PROBE_UNKNOWN_NO_RETRY", "execution_authority": False}
        except (OSError, ValueError, CoreError):
            return {"state": "UNAVAILABLE", "code": "BWRAP_PROBE_FAILED", "execution_authority": False}

    def _command(self, root):
        bwrap = shutil.which("bwrap")
        if not bwrap:
            raise CoreError("SKILL_SANDBOX_UNAVAILABLE")
        args = [
            "/usr/bin/python3", "-I", "-B", "-S",
            str(Path(__file__).with_name("skill_supervisor.py")), str(os.getpid()),
            bwrap,
            "--unshare-all",
            "--die-with-parent",
            "--new-session",
            "--cap-drop",
            "ALL",
            "--clearenv",
            "--setenv",
            "PATH",
            "/usr/bin",
            "--setenv",
            "LANG",
            "C.UTF-8",
        ]
        # System stdlib/shared libraries only. Never mount /workspace, /home,
        # /root, host /tmp, sockets, credentials or the subject directory.
        for source in ("/usr/bin", "/usr/lib", "/usr/lib64", "/lib", "/lib64"):
            if Path(source).exists():
                args += ["--ro-bind", source, source]
        args += [
            "--proc",
            "/proc",
            "--dev",
            "/dev",
            "--tmpfs",
            "/tmp",
            "--ro-bind",
            str(root),
            "/work",
            "--chdir",
            "/tmp",
            "/usr/bin/python3",
            "-I",
            "/work/runner.py",
        ]
        return args

    def run(self, source, data):
        static_check(source)
        bounded_data(data)
        with tempfile.TemporaryDirectory(prefix="subject-skill-") as directory:
            root = Path(directory)
            root.chmod(0o700)
            (root / "skill.py").write_text(source)
            (root / "request.json").write_text(canonical({"input": data}))
            (root / "runner.py").write_bytes(Path(__file__).with_name("skill_runner.py").read_bytes())
            with (root / "out").open("wb") as out, (root / "err").open("wb") as err:
                try:
                    proc = subprocess.run(
                        self._command(root),
                        stdin=subprocess.DEVNULL,
                        stdout=out,
                        stderr=err,
                        env={"PATH": os.defpath},
                        timeout=3,
                        check=False,
                    )
                except (subprocess.TimeoutExpired, OSError):
                    raise CoreError("SKILL_SANDBOX_UNKNOWN") from None
            if proc.returncode == 124:
                raise CoreError("SKILL_SANDBOX_UNKNOWN")
            if proc.returncode:
                raise CoreError("SKILL_SANDBOX_FAILED")
            if (root / "out").stat().st_size > 8192:
                raise CoreError("SKILL_OUTPUT_BOUND")
            try:
                response = json.loads((root / "out").read_text())
                if response in ({"error": "SKILL_TRANSFORM_DATA_ERROR"}, {"error": "SKILL_TRANSFORM_NON_JSON"}):
                    raise CoreError(response["error"])
                value = response["result"]
            except (ValueError, KeyError, UnicodeError):
                raise CoreError("SKILL_OUTPUT_INVALID") from None
            bounded_data(value)
            self.available = True
            return value


class CodeSkillService:
    def __init__(self, store, authority, *, runner=None):
        if store.schema_target < 12:
            raise CoreError("OPEN_AGENCY_SCHEMA_REQUIRED")
        self.store, self.authority = store, authority
        self.records = RecordService(store)
        self.runner = runner or IsolatedSkillRunner()
        self._tested = set()
        self._enabled = set()
        self._test_realm = uid()

    def propose(self, cycle, spec, proposer, *, diagnostic=None):
        if (
            not cycle.evaluation
            or cycle.evaluation.normative != "ENDORSED"
            or not cycle.record_id
            or cycle.intention.behavior not in {"LEARN", "SEEK_CAPABILITY", "CREATE"}
        ):
            raise CoreError("SUBJECT_SKILL_NEED_REQUIRED")
        if not self.records.current_support(cycle.record_id):
            raise CoreError("SKILL_SOURCE_RETIRED")
        lineage = {}
        parents = ()
        adapters = {InputRename: "input_rename", InputField: "input_field", InputPipeline: "input_pipeline",
                    InputBatch: "input_batch", InputFields: "input_fields"}
        if type(proposer) in adapters:
            key = adapters[type(proposer)]
            parents = adapted_parents({key: proposer.model_dump()})
            sources = []
            scope = self.records.read(cycle.record_id)["scope"]
            for parent in parents:
                base = self.require_current(parent)
                if type(proposer) is InputBatch:
                    if (base.get("input_pipeline", {}).get("field") != proposer.field
                            or self.records.read(parent)["privacy_class"] != self.records.read(cycle.record_id)["privacy_class"]):
                        raise CoreError("SKILL_INPUT_PIPELINE_UNAVAILABLE")
                elif adapted_parents(base):
                    raise CoreError("SKILL_INPUT_RENAME_UNAVAILABLE")
                if (base["spec"]["skill_kind"] != spec.skill_kind
                        or not base["spec"]["task"].startswith("SOURCE_") or not spec.task.startswith("SOURCE_")
                        or self.records.read(parent)["scope"] != scope):
                    raise CoreError("SKILL_INPUT_RENAME_UNAVAILABLE")
                sources.append(base["source"])
            if len(parents) == 2 and (parents[0] == parents[1] or
                    self.records.read(parents[0])["privacy_class"] != self.records.read(parents[1])["privacy_class"]):
                raise CoreError("SKILL_INPUT_PIPELINE_UNAVAILABLE")
            candidate = proposer.apply(*sources)
            lineage = {key: proposer.model_dump(mode="json", exclude_defaults=True)}
        else:
            candidate = proposer.implement(spec, diagnostic)
        if type(candidate) is not CodeCandidate:
            raise CoreError("SKILL_PROPOSAL_INVALID")
        candidate = CodeCandidate.model_validate_json(candidate.model_dump_json())
        sha = reviewed_source_digest(candidate.source, lineage)
        scope = self.records.read(cycle.record_id)["scope"]
        for parent in candidate.source_record_ids:
            record = self.records.read(parent)
            if (
                record["record_kind"] != "COGNITION_PROPOSAL"
                or record["scope"] != scope
                or not self.records.current_support(parent)
                or record["payload"]["reply"]["proposal"]["skill_source"] != candidate.source
            ):
                raise CoreError("SKILL_COGNITION_SOURCE_MISMATCH")
        key = digest([cycle.cycle_id, spec.model_dump(mode="json"), sha, *parents])
        old = self.store.db.execute(
            "SELECT record_id FROM continuity_records WHERE record_kind='CODE_SKILL' AND target_id=?", (key,)
        ).fetchone()
        if old:
            return old[0]
        with self.store.transaction("open.code_skill_proposed", {"source_digest": sha}) as tx:
            rid = self.records.create(
                tx,
                kind="CODE_SKILL",
                scope=scope,
                payload={
                    **lineage,
                    "state": "GENERATED",
                    "spec": spec.model_dump(mode="json"),
                    "source": candidate.source,
                    "source_digest": sha,
                    "tests": None,
                    "realm": "BWRAP_LOCAL_DATA_ONLY",
                    "installed": False,
                },
                records=(cycle.record_id, *candidate.source_record_ids, *parents),
                target_id=key,
            )
        return rid

    def _check_case(self, source, case):
        expected = digest(case.expected)
        result = {"case_id": case.case_id, "input_digest": digest(case.data), "expected_digest": expected}
        try:
            actual = digest(self.runner.run(source, case.data))
        except CoreError as exc:
            if exc.code not in {"SKILL_TRANSFORM_DATA_ERROR", "SKILL_TRANSFORM_NON_JSON"}:
                raise
            return {**result, "actual_digest": None, "passed": False, "error": exc.code}
        return {**result, "actual_digest": actual, "passed": actual == expected}

    def check_transfer(self, rid, case, *, authority):
        """Check a different task without changing this tool's original review."""
        if authority is not self.authority:
            raise CoreError("UNAUTHENTICATED_OPERATOR")
        body = self.require_current(rid)
        if len(canonical(case.data).encode()) > body["spec"]["input_limit"]:
            raise CoreError("SKILL_INPUT_BOUND")
        started = time.monotonic_ns()
        result = self._check_case(body["source"], case)
        return {**result, "wall_latency_us": (time.monotonic_ns() - started) // 1000, "actual_model_cost_micro": 0}

    def test(self, rid, cases, *, max_cases=None):
        row = self.records.read(rid)
        body = row["payload"]
        if (
            row["record_kind"] != "CODE_SKILL"
            or body["state"] not in {"GENERATED", "ACTIVE", "TESTED", "TESTING"}
            or not self.records.current_support(rid)
        ):
            raise CoreError("SKILL_NOT_TESTABLE")
        if not 1 <= len(cases) <= 16:
            raise CoreError("SKILL_TEST_BOUND")
        self.require_parents(body)
        if max_cases is not None and (type(max_cases) != int or not 1 <= max_cases <= 16):
            raise CoreError("SKILL_TEST_BOUND")
        contract = digest([c.model_dump(mode="json") for c in cases])
        partial = body.get("tests") or {}
        continuing = (
            body["state"] == "TESTING"
            and partial.get("realm") == self._test_realm
            and partial.get("contract") == contract
        )
        results = list(partial["cases"]) if continuing else []
        started = time.monotonic_ns()
        offset = len(results)
        stop = min(len(cases), offset + (max_cases or len(cases)))
        for case in cases[offset:stop]:
            results.append(self._check_case(body["source"], case))
        new = {
            **body,
            "state": "TESTING"
            if len(results) < len(cases)
            else "TESTED"
            if all(x["passed"] for x in results)
            else "REJECTED",
            "tests": {
                "cases": results,
                "contract": contract,
                "realm": self._test_realm,
                "wall_latency_us": (partial.get("wall_latency_us", 0) if continuing else 0)
                + (time.monotonic_ns() - started) // 1000,
                "actual_model_cost_micro": 0,
                "isolation": "BWRAP_NAMESPACES_READONLY_NO_NETWORK",
            },
        }
        with self.store.transaction(
            "open.code_skill_tested", {"source_digest": body["source_digest"], "passed": new["state"] == "TESTED"}
        ) as tx:
            out = self.records.create(
                tx,
                kind="CODE_SKILL",
                scope=row["scope"],
                payload=new,
                records=(rid,),
                supersedes=rid,
                target_id=row["target_id"],
            )
        if new["state"] == "TESTED":
            self._tested.add(out)
        return out

    def review(self, rid, *, authority, expected_digest):
        if authority is not self.authority:
            raise CoreError("UNAUTHENTICATED_OPERATOR")
        row = self.records.read(rid)
        b = row["payload"]
        if rid not in self._tested:
            raise CoreError("CURRENT_REALM_TEST_REQUIRED")
        if (
            b["state"] != "TESTED"
            or b["source_digest"] != expected_digest
            or not self.records.current_support(rid)
            or not all(x["passed"] for x in b["tests"]["cases"])
        ):
            raise CoreError("SKILL_REVIEW_REJECTED")
        self.require_parents(b)
        # Activation is an application reviewed local realm only. Invoking still
        # requires the ordinary world.skill Kernel Grant/Manager/Budget gates.
        with self.store.transaction(
            "open.code_skill_reviewed", {"source_digest": expected_digest, "realm": "ISOLATED_ONLY"}
        ) as tx:
            active = self.records.create(
                tx,
                kind="CODE_SKILL",
                scope=row["scope"],
                payload={**b, "state": "ACTIVE"},
                records=(rid,),
                supersedes=rid,
                target_id=row["target_id"],
            )
        self._enabled.add(active)
        return active

    def disable_in_realm(self, rid, *, authority):
        """Drop local eligibility without changing the historical review."""
        if authority is not self.authority:
            raise CoreError("UNAUTHENTICATED_OPERATOR")
        self._enabled.discard(rid)

    def revalidate(self, rid, cases, *, authority):
        """Same reviewed source+test contract in a fresh OS realm; never a Grant."""
        if authority is not self.authority:
            raise CoreError("UNAUTHENTICATED_OPERATOR")
        row = self.records.read(rid)
        b = row["payload"]
        if (
            row["record_kind"] != "CODE_SKILL"
            or b["state"] != "ACTIVE"
            or not self.records.current_support(rid)
            or reviewed_source_digest(b["source"], b) != b["source_digest"]
        ):
            raise CoreError("SKILL_NOT_ACTIVE")
        if not 1 <= len(cases) <= 16:
            raise CoreError("SKILL_TEST_BOUND")
        self.require_parents(b)
        actual = [
            {"case_id": c.case_id, "input_digest": digest(c.data), "expected_digest": digest(c.expected)} for c in cases
        ]
        previous = [{k: x[k] for k in ("case_id", "input_digest", "expected_digest")} for x in b["tests"]["cases"]]
        if actual != previous or any(digest(self.runner.run(b["source"], c.data)) != digest(c.expected) for c in cases):
            raise CoreError("CURRENT_REALM_REVIEW_REQUIRED")
        with self.store.transaction(
            "open.code_skill_revalidated", {"record_id": rid, "source_digest": b["source_digest"]}
        ):
            pass
        self._enabled.add(rid)
        return rid

    def monitor(self, rid, cases, *, authority):
        """Independent later counterexample suspends use; never self-certifies repair."""
        if authority is not self.authority:
            raise CoreError("UNAUTHENTICATED_OPERATOR")
        body = self.require_current(rid)
        row = self.records.read(rid)
        if not 1 <= len(cases) <= 8:
            raise CoreError("SKILL_TEST_BOUND")
        seen_inputs = {case["input_digest"] for case in body["tests"]["cases"]}
        history = self.store.db.execute(
            "SELECT r.record_id FROM continuity_records r JOIN events e ON e.event_id=r.event_id "
            "WHERE r.record_kind='CODE_SKILL' AND r.target_id=? AND r.scope=? AND r.privacy_class=? "
            "AND r.lifecycle IN ('ACTIVE','SUPERSEDED') AND e.kind='open.code_skill_monitored'",
            (row["target_id"], row["scope"], row["privacy_class"]),
        )
        for (previous_id,) in history:
            previous = self.records.read(previous_id, include_history=True)["payload"]
            seen_inputs.update(case["input_digest"] for case in previous["later_counterexamples"])

        results = []
        for case in cases:
            result = self._check_case(body["source"], case)
            input_digest = result["input_digest"]
            # Rechecking old input may reveal a failure, but success on it
            # does not provide new evidence or replace the live revision.
            if result["passed"] and input_digest in seen_inputs:
                continue
            seen_inputs.add(input_digest)
            results.append(result)
        if not results:
            return rid
        state = "ACTIVE" if all(x["passed"] for x in results) else "SUSPENDED"
        with self.store.transaction("open.code_skill_monitored", {"record_id": rid, "state": state}) as tx:
            checked = self.records.create(
                tx,
                kind="CODE_SKILL",
                scope=row["scope"],
                payload={**body, "state": state, "later_counterexamples": results},
                records=(rid,),
                supersedes=rid,
                target_id=row["target_id"],
            )
        if state == "ACTIVE":
            self._enabled.add(checked)
        return checked

    def retire(self, rid, *, authority):
        if authority is not self.authority:
            raise CoreError("UNAUTHENTICATED_OPERATOR")
        row = self.records.read(rid)
        if row["record_kind"] != "CODE_SKILL" or row["payload"]["state"] not in {"ACTIVE", "SUSPENDED"}:
            raise CoreError("ACTIVE_OR_SUSPENDED_SKILL_REQUIRED")
        with self.store.transaction("open.code_skill_retired", {"record_id": rid}) as tx:
            return self.records.create(
                tx,
                kind="CODE_SKILL",
                scope=row["scope"],
                payload={**row["payload"], "state": "RETIRED"},
                records=(rid,),
                supersedes=rid,
                target_id=row["target_id"],
            )

    def suspend_verified_execution(self, rid, *, action_id, memory_id, plan_record_id, authority):
        """Suspend the implementation that produced a checked wrong result."""
        if authority is not self.authority:
            raise CoreError("UNAUTHENTICATED_OPERATOR")
        skill = self.records.read(rid)
        plan = self.records.read(plan_record_id)
        action = self.store.one("actions", action_id)
        evidence = self.records.memory.read(memory_id)
        provenance = evidence["source_provenance"]
        actual = json.loads(evidence["text"])
        if (skill["record_kind"] != "CODE_SKILL" or skill["payload"]["state"] != "ACTIVE"
                or not self.records.current_support(rid) or plan["record_kind"] != "AUTONOMOUS_PLAN"
                or not action or action["state"] != "SUCCEEDED" or action["capability"] != "world.skill"
                or action["goal_id"] != plan["payload"]["goal_id"] or action["plan_id"] != plan["payload"]["plan_id"]
                or rid not in plan["payload"]["strategy_ids"]
                or evidence["authority"] != "DIRECT" or provenance["source_kind"] != "SYSTEM_VERIFICATION"
                or provenance["source_namespace"] != "recorded.project.local-action"
                or provenance["source_reference"] != action_id or type(actual) is not dict
                or "data" not in actual or actual.get("skill_record_id") != rid):
            raise CoreError("SKILL_EXECUTION_MISMATCH_UNBOUND")
        step = next((step for step in plan["payload"]["steps"] if step["resource"] == action["resource"]
            and step["capability"] == "world.skill" and step["args"].get("skill_record_id") == rid), None)
        actual_digest = digest(actual["data"])
        if not step or not step.get("expected_digest") or step["expected_digest"] == actual_digest:
            raise CoreError("SKILL_EXECUTION_MISMATCH_UNBOUND")
        report = {"action_id": action_id, "expected_digest": step["expected_digest"], "actual_digest": actual_digest}
        with self.store.transaction("open.code_skill_execution_suspended", {"action_id": action_id},
                source_namespace="world.execution-mismatch", source_key=action_id) as tx:
            suspended = self.records.create(tx, kind="CODE_SKILL", scope=skill["scope"],
                payload={**skill["payload"], "state": "SUSPENDED", "execution_counterexample": report},
                records=(rid, plan_record_id), memories=(memory_id,), supersedes=rid, target_id=skill["target_id"])
        self._enabled.discard(rid)
        return suspended

    def require_parents(self, body):
        for parent in adapted_parents(body):
            self.require_parent(parent)

    def active_parent(self, parent_id, *, remaining=1):
        """Check the live revision and, for batches, both pipeline inputs."""
        original = self.store.one("continuity_records", parent_id)
        if not original or original["record_kind"] != "CODE_SKILL":
            return None
        current = self.store.db.execute(
            "SELECT record_id FROM continuity_records WHERE record_kind='CODE_SKILL' "
            "AND target_id=? AND lifecycle='ACTIVE'", (original["target_id"],)).fetchone()
        if current and self.records.current_support(current[0]):
            body = self.records.read(current[0])["payload"]
            if body["state"] == "ACTIVE" and all(
                    remaining and self.active_parent(p, remaining=remaining-1) for p in adapted_parents(body)):
                return current[0]

    def require_parent(self, parent_id):
        if not parent_id:
            return
        current = self.active_parent(parent_id)
        if not current:
            raise CoreError("SKILL_NOT_ACTIVE")
        self.require_current(current)

    def require_current(self, rid):
        if rid not in self._enabled:
            raise CoreError("CURRENT_REALM_REVIEW_REQUIRED")
        row = self.records.read(rid)
        b = row["payload"]
        if (
            row["record_kind"] != "CODE_SKILL"
            or b["state"] != "ACTIVE"
            or not self.records.current_support(rid)
            or reviewed_source_digest(b["source"], b) != b["source_digest"]
        ):
            raise CoreError("SKILL_NOT_ACTIVE")
        self.require_parents(b)
        return b

    def plan_report_batches(self, rid, data, *, data_privacy, max_parts, max_bytes=8192):
        """Prepare independent world.skill inputs. Each still needs its own admission."""
        from .world import LocalWorldRegistry, SkillArgs

        body = self.require_current(rid)
        if not body.get("input_batch") and body.get("input_field", {}).get("each") != "map":
            raise CoreError("SKILL_INDEPENDENT_REPORTS_REQUIRED")
        if (type(data) is not list or not data or type(max_parts) is not int or max_parts < 1
                or type(max_bytes) is not int or not 1 <= max_bytes <= 8192):
            raise CoreError("SKILL_BATCH_BOUND")
        # Never turn a larger source into an admissible one. Reserve space
        # for the actual argument envelope while keeping whole rows in order.
        bounded_data(data)
        if len(canonical(data).encode()) > body["spec"]["input_limit"]:
            raise CoreError("SKILL_INPUT_BOUND")
        template = SkillArgs(skill_record_id=rid, data=[], data_privacy=data_privacy)
        if LocalWorldRegistry.payload_privacy({"data_privacy": data_privacy, "data": data}) != data_privacy:
            raise CoreError("WORLD_DATA_PRIVACY_DENIED")
        available = max_bytes - len(canonical(template.model_dump()).encode())
        batches = []
        rows = []
        used = 0
        for row in data:
            size = len(canonical(row).encode())
            if size > available:
                raise CoreError("SKILL_BATCH_BOUND")
            if rows and used + 1 + size > available:
                batches.append(rows)
                if len(batches) >= max_parts:
                    raise CoreError("SKILL_BATCH_BOUND")
                rows = []
                used = 0
            used += size + int(bool(rows))
            rows.append(row)
        result = tuple(template.model_copy(update={"data": batch}) for batch in (*batches, rows))
        for args in result:
            bounded_data(args.model_dump())
        return result

    def invoke(self, rid, data):
        b = self.require_current(rid)
        if len(canonical(data).encode()) > b["spec"]["input_limit"]:
            raise CoreError("SKILL_INPUT_BOUND")
        value = self.runner.run(b["source"], data)
        if len(canonical(value).encode()) > b["spec"]["output_limit"]:
            raise CoreError("SKILL_OUTPUT_BOUND")
        return value

    def package(self, rid, destination):
        row = self.records.read(rid)
        b = row["payload"]
        if (
            row["record_kind"] != "CODE_SKILL"
            or b["state"] not in {"TESTED", "ACTIVE"}
            or not self.records.current_support(rid)
        ):
            raise CoreError("SKILL_PACKAGE_REJECTED")
        lineage = {key: b[key] for key in ("input_batch", "input_pipeline", "input_fields") if key in b}
        if b.get("input_field", {}).get("each") in ("flatten", "map"):
            lineage["input_field"] = b["input_field"]
        if lineage:
            self.require_parents(b)
        path = Path(destination)
        if path.exists():
            raise CoreError("DESTINATION_EXISTS")
        path.mkdir(mode=0o700, parents=False)
        (path / "skill.py").write_text(b["source"])
        manifest = {
            "format": "LOCAL_SKILL_CANDIDATE_V1",
            "spec": b["spec"],
            "source_digest": static_check(b["source"]),
            **({"review_digest": b["source_digest"], **lineage} if lineage else {}),
            "tests": b["tests"],
            "record_id": rid,
            "installation_authority": False,
        }
        (path / "manifest.json").write_text(canonical(manifest))
        return {
            "manifest_digest": digest(manifest),
            "source_digest": manifest["source_digest"],
            "installation_authority": False,
        }
