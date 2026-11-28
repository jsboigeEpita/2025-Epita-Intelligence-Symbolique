"""#3744 — a kernel function does not name a parameter as Semantic Kernel's own.

``gather_function_parameters`` in
``semantic_kernel/functions/kernel_function_from_method.py`` (lines 152-169 in
the installed 1.34.0 and 1.44.0) replaces the value of a parameter named
``kernel``, ``service``, ``execution_settings`` or ``arguments`` with the
kernel's own object: whatever the caller sent under that key never reaches the
method.

The mass argument tool named its list ``arguments`` — in
``argumentation_analysis/core/state_manager_plugin.py`` and in
``argumentation_analysis/core/phase_scoped_state.py``. Called through the
kernel, it walked the ``KernelArguments`` object, stored one argument per key of
the call, and answered ``OK``.

The witnesses go through a real ``Kernel``: no model, no network. They read the
name the tool's own schema advertises, so no future rename makes them vacuous.
The guard reads the tracked tree by AST and needs no import of what it reads.
"""

import ast
import inspect
import re
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest
from semantic_kernel import Kernel
from semantic_kernel.functions import KernelArguments

from argumentation_analysis.core.phase_scoped_state import ExtractionPhaseState
from argumentation_analysis.core.shared_state import RhetoricalAnalysisState
from argumentation_analysis.core.state_manager_plugin import StateManagerPlugin

FORMULATIONS = ["Formulation une.", "Formulation deux.", "Formulation trois."]
WORK_TEXT = "Texte de travail du temoin, sans rapport avec les formulations."
PLUGIN_NAME = "StateManager"

# The four names ``gather_function_parameters`` answers with its own object.
RESERVED = ("kernel", "service", "execution_settings", "arguments")

REPO_ROOT = Path(__file__).resolve().parents[4]

PLUGIN_CLASSES = {
    "StateManagerPlugin": StateManagerPlugin,
    "ExtractionPhaseState": ExtractionPhaseState,
}

# The two files that carried the defect: the guard must read both.
CARRIED_BY = (
    ("argumentation_analysis/core/state_manager_plugin.py", "add_identified_arguments"),
    ("argumentation_analysis/core/phase_scoped_state.py", "add_identified_arguments"),
)


# ---------------------------------------------------------------------------
# The witnesses — a real kernel, the plugin as an agent mounts it
# ---------------------------------------------------------------------------


def _state():
    return RhetoricalAnalysisState(initial_text=WORK_TEXT)


def _mass_tool(plugin):
    """A fresh kernel with ``plugin`` mounted, and its mass argument function."""
    kernel = Kernel()
    kernel.add_plugin(plugin, plugin_name=PLUGIN_NAME)
    return kernel, kernel.get_function(PLUGIN_NAME, "add_identified_arguments")


def _advertised_list_parameter(function):
    """The name under which the tool's schema tells a caller to send the list."""
    names = [parameter.name for parameter in function.parameters]
    assert len(names) == 1, f"the mass tool takes one parameter, got {names}"
    return names[0]


@pytest.mark.parametrize("class_name", sorted(PLUGIN_CLASSES))
@pytest.mark.parametrize(
    "with_sibling_key",
    [False, True],
    ids=["the-list-alone", "the-list-and-a-sibling-key"],
)
async def test_the_mass_tool_stores_what_the_kernel_was_sent(
    class_name, with_sibling_key
):
    """A call that follows the schema stores the formulations, and answers their count."""
    state = _state()
    kernel, function = _mass_tool(PLUGIN_CLASSES[class_name](state))
    sent = {_advertised_list_parameter(function): list(FORMULATIONS)}
    if with_sibling_key:
        # The shape an agent's call takes: its own payload plus the state it was
        # handed. An extra key must not become an argument.
        sent["analysis_state"] = "{}"

    answer = await kernel.invoke(function, KernelArguments(**sent))

    assert list(state.identified_arguments.values()) == FORMULATIONS
    assert str(answer).strip() == f"OK: {len(FORMULATIONS)} arguments ajoutés."


# ---------------------------------------------------------------------------
# Mutation controls — the same reading on the same method, renamed in memory
# ---------------------------------------------------------------------------


def _signature_list_parameter(method):
    """The single Python parameter of ``add_identified_arguments``, self excluded."""
    parameters = [
        parameter
        for parameter in inspect.signature(method).parameters.values()
        if parameter.name not in ("self", "cls")
    ]
    assert len(parameters) == 1, [parameter.name for parameter in parameters]
    return parameters[0].name


def _with_the_list_parameter_named_as(cls, name):
    """A subclass of ``cls`` whose mass tool names its list parameter ``name``.

    The tracked file is not touched: the method's own source is read, the name
    is replaced as a whole word, and the result is compiled in memory.
    """
    method = cls.add_identified_arguments
    current = _signature_list_parameter(method)
    source = textwrap.dedent(inspect.getsource(method))
    renamed = re.sub(rf"\b{re.escape(current)}\b", name, source)
    assert renamed != source, f"the mutation renames {current!r} to {name!r}"
    namespace = dict(vars(sys.modules[cls.__module__]))
    exec(
        compile(
            renamed, f"<{cls.__name__}.add_identified_arguments as {name}>", "exec"
        ),
        namespace,
    )
    return type(
        f"{cls.__name__}With{name.title().replace('_', '')}",
        (cls,),
        {"add_identified_arguments": namespace["add_identified_arguments"]},
    )


@pytest.mark.parametrize("class_name", sorted(PLUGIN_CLASSES))
async def test_the_reading_sees_the_parameter_named_arguments_again(class_name):
    """Control: with the parameter named ``arguments`` again, the readings fail."""
    cls = PLUGIN_CLASSES[class_name]
    assert (
        _signature_list_parameter(cls.add_identified_arguments) == "descriptions"
    ), "the control renames a repaired parameter: the repair is absent"
    mutant = _with_the_list_parameter_named_as(cls, "arguments")

    state = _state()
    kernel, function = _mass_tool(mutant(state))
    sent = {_advertised_list_parameter(function): list(FORMULATIONS)}
    answer = await kernel.invoke(function, KernelArguments(**sent))

    assert list(state.identified_arguments.values()) == ["arguments"]
    assert str(answer).strip() == "OK: 1 arguments ajoutés."


# ---------------------------------------------------------------------------
# The guard — every kernel function of the tracked tree
# ---------------------------------------------------------------------------


def _decorator_name(node):
    target = node.func if isinstance(node, ast.Call) else node
    if isinstance(target, ast.Name):
        return target.id
    if isinstance(target, ast.Attribute):
        return target.attr
    return ""


def _declared_names(node):
    arguments = node.args
    names = [
        argument.arg
        for argument in list(getattr(arguments, "posonlyargs", [])) + arguments.args
    ]
    names += [argument.arg for argument in arguments.kwonlyargs]
    for extra in (arguments.vararg, arguments.kwarg):
        if extra is not None:
            names.append(extra.arg)
    return names


def kernel_function_census(source, path):
    """The ``kernel_function``-decorated functions of ``source`` and their reserved names.

    Returns ``(population, hits)``: ``population`` lists every ``(path, function
    name)`` the guard read — one entry per decorated function, duplicates kept —
    and ``hits`` lists ``(path, line, function name, parameter name)`` for each
    reserved parameter declared.
    """
    tree = ast.parse(source, filename=path)
    population, hits = [], []
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        if not any(
            _decorator_name(decorator) == "kernel_function"
            for decorator in node.decorator_list
        ):
            continue
        population.append((path, node.name))
        for name in _declared_names(node):
            if name in RESERVED:
                hits.append((path, node.lineno, node.name, name))
    return population, hits


def _tracked_python_files():
    listing = subprocess.run(
        ["git", "-C", str(REPO_ROOT), "ls-files", "-z", "--", "*.py"],
        capture_output=True,
        check=True,
    )
    return [name for name in listing.stdout.decode("utf-8").split("\0") if name]


def _tree_census():
    population, hits, unreadable, unparsable = [], [], [], []
    for relative in _tracked_python_files():
        try:
            source = (REPO_ROOT / relative).read_bytes()
        except OSError:
            unreadable.append(relative)
            continue
        try:
            read, found = kernel_function_census(source, relative)
        except SyntaxError:
            unparsable.append(relative)
            continue
        population.extend(read)
        hits.extend(found)
    return population, hits, unreadable, unparsable


def test_no_kernel_function_names_a_parameter_as_semantic_kernels_own():
    population, hits, unreadable, unparsable = _tree_census()

    assert unreadable == [], f"tracked files the guard could not read: {unreadable}"
    assert unparsable == [], f"tracked files the guard could not parse: {unparsable}"
    for carried_by in CARRIED_BY:
        assert carried_by in population, f"the guard reads {carried_by}"
    assert hits == [], "\n".join(
        f"{path}:{line} {function}({parameter})"
        for path, line, function, parameter in hits
    )


MUTANT = """
from semantic_kernel.functions import kernel_function


class Plugin:
    @kernel_function(name="mass")
    def mass(self, {name}) -> str:
        return ""
"""


@pytest.mark.parametrize("reserved_name", RESERVED)
def test_the_guard_sees_a_reserved_parameter_name(reserved_name):
    _population, hits = kernel_function_census(
        MUTANT.format(name=f"{reserved_name}: list"), "mutant.py"
    )
    assert [(function, parameter) for _path, _line, function, parameter in hits] == [
        ("mass", reserved_name)
    ]


def test_the_guard_ignores_an_ordinary_parameter_name():
    _population, hits = kernel_function_census(
        MUTANT.format(name="descriptions: list"), "mutant.py"
    )
    assert hits == []


def test_the_guard_leaves_a_plain_python_method_alone():
    """A Python method is not a kernel function: its parameter names are its own."""
    undecorated = MUTANT.format(name="arguments: list").replace(
        '    @kernel_function(name="mass")\n', ""
    )
    population, hits = kernel_function_census(undecorated, "plain.py")
    assert population == [] and hits == []
