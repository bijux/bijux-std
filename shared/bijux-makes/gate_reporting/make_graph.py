"""Read GNU Make's expanded dependency graph and existing selection variables."""
from __future__ import annotations

import os
from pathlib import Path
import re
import subprocess

from .identity import file_digest, require, source, tool

TARGET = re.compile(r"[A-Za-z0-9_./][A-Za-z0-9_./+-]*")


def database(text):
    require("\n# Files\n" in text, "Native Make target database is unavailable")
    section = text.split("\n# Files\n", 1)[1].split("\n# files hash-table stats:", 1)[0]
    targets, current = {}, None
    for line in section.splitlines():
        if line.startswith("\t"):
            if current is not None:
                current["recipes"].append(line[1:])
            continue
        if line.startswith("#") or not line:
            if current is not None and "Phony target" in line:
                current["phony"] = True
            continue
        match = re.match(r"^([^\s:=]+)(::?)(?:\s*(.*))?$", line)
        if not match:
            current = None
            continue
        name, separator, dependencies = match.groups()
        dependencies = (dependencies or "").split()
        order = dependencies.index("|") if "|" in dependencies else len(dependencies)
        row = {"id": name, "prerequisites": dependencies[:order], "order_only": dependencies[order + 1:],
               "recipes": [], "phony": False, "double_colon": separator == "::"}
        require(name not in targets, "Independent duplicate Make definitions need a product-owned receipt adapter")
        targets[name] = current = row
    return targets


def closure(targets, goals):
    require(goals and len(goals) == len(set(goals)), "Selected Make goals must be nonempty and distinct")
    selected, active = {}, set()
    def visit(name):
        require(TARGET.fullmatch(name), "Unsupported native Make target spelling")
        require(name not in active, "Native Make membership contains a cycle")
        if name in selected:
            return
        require(name in targets, f"Required Make target is unavailable: {name}")
        row = targets[name]
        require(not row["double_colon"], "Independent double-colon recipes need a product-owned receipt adapter")
        active.add(name)
        for dependency in row["prerequisites"] + row["order_only"]:
            visit(dependency)
        active.remove(name)
        selected[name] = row
    for goal in goals:
        visit(goal)
    return selected


def discover(root, makefile, goals, output, *, make="make", assignments=(), directory=None):
    root, makefile, output = Path(root).resolve(), Path(makefile).resolve(), Path(output).absolute()
    directory = root if directory is None else Path(directory).resolve()
    require(directory.is_dir() and directory.is_relative_to(root), "Native Make directory must stay in the selected source")
    require(goals and all(isinstance(goal, str) and TARGET.fullmatch(goal) for goal in goals), "Explicit native Make goals are required")
    require(makefile.is_file() and makefile.is_relative_to(root), "Make entrypoint must be a repository source file")
    require(output.is_relative_to(root / "artifacts") and not any(p.is_symlink() for p in (output, *output.parents)),
            "Discovery output must stay under ordinary repository artifacts")
    require(not any(character in str(output) for character in "$(),\n\r"), "Unsupported Make discovery output path")
    identity = tool([make, "--version"], cwd=root)
    version = re.match(r"GNU Make ([0-9]+)\.([0-9]+)", identity.get("version", ""))
    require(identity["status"] == "available" and version and tuple(map(int, version.groups())) >= (4, 3),
            "Effective gate membership requires native GNU Make 4.3 or later")
    require(all(isinstance(value, str) and re.match(r"[A-Za-z_][A-Za-z0-9_]*=", value) for value in assignments),
            "Make assignments must retain explicit variable identities")
    output.mkdir(parents=True, exist_ok=False)
    before = source(root)
    fields = {"shell": "$(SHELL)", "shell_flags": "$(.SHELLFLAGS)", "makefiles": "$(MAKEFILE_LIST)",
              "packages": "$(ALL_PACKAGES)", "package": "$(PACKAGE)", "package_records": "$(PACKAGE_RECORDS)",
              "project_slug": "$(PROJECT_SLUG)", "test_roots": "$(TEST_PATHS)", "rootdir": "$(PYTEST_ROOTDIR)"}
    fields.update({"resolved_package": "$(call resolve_package,$(PACKAGE))", "pytest": "$(PYTEST)",
                   "rust_test_targets": "$(BIJUX_TEST_TARGETS) $(BIJUX_TEST_SLOW_TARGETS) $(BIJUX_TEST_ALL_TARGETS)",
                   "rust_gate": "$(RUST_GATE_BIN)", "package_profiles": "$(PACKAGE_PROFILE_MAPPINGS)"})
    fields.update({"selected_packages_" + goal: "$(ROOT_TARGET_PACKAGES_" + goal + ")" for goal in goals})
    fields.update({"test_component_" + goal: "$(ROOT_TARGET_TEST_COMPONENT_" + goal + ")" for goal in goals})
    probe = output / "native-query.mk"
    probe.write_text("".join(f"$(file >{output / name},{value})\n" for name, value in fields.items())
                     + ".PHONY: __bijux_gate_query\n__bijux_gate_query:\n")
    environment = dict(os.environ, LANG="C", LC_ALL="C")
    command = [make, "--no-print-directory", "--print-data-base", "-f", str(makefile), "-f", str(probe),
               *assignments, "__bijux_gate_query"]
    result = subprocess.run(command, cwd=directory, env=environment, text=True, capture_output=True, timeout=60)
    (output / "make-database.txt").write_text(result.stdout)
    (output / "make-diagnostics.txt").write_text(result.stderr)
    require(result.returncode == 0, "Native Make configuration evaluation failed")
    require(source(root) == before, "Source changed during native Make configuration evaluation")
    configuration = {name: (output / name).read_text().strip() for name in fields}
    files = [(directory / name).resolve() for name in configuration["makefiles"].split() if name != str(probe)]
    require(files and all(p.is_file() and p.is_relative_to(root) for p in files), "Make includes need bounded repository source files")
    targets = database(result.stdout)
    require(".SECONDEXPANSION" not in targets, "Deferred Make dependencies need a product-owned receipt adapter")
    selected = closure(targets, goals)
    for name, row in selected.items():
        if not row["phony"] and not row["recipes"] and not row["prerequisites"] and not row["order_only"]:
            path = (directory / name).resolve()
            require(path.is_relative_to(root) and path.exists(), f"Required native Make input is unavailable: {name}")
    return {"schema_version": 1, "root": str(root), "directory": str(directory), "source": before, "entrypoint": str(makefile.relative_to(root)),
            "goals": goals, "make": identity, "assignments": list(assignments),
            "configuration": configuration, "makefiles": {str(p.relative_to(root)): file_digest(p) for p in files},
            "targets": selected, "one_shell": ".ONESHELL" in targets, "exclusions": [{"id": name, "required": False,
                "reason": "not reachable from the selected native Make goals"} for name, row in targets.items()
                if row["phony"] and name not in selected and name != "__bijux_gate_query"]}
