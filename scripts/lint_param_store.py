#!/usr/bin/env python3
"""CI lint: detect ParameterStore bypass in service classes.

Finds classes that have a param_store but still reference class-level
UPPER_CASE constants directly via self.CONSTANT instead of using the
corresponding ParameterStore-aware property.

Exit code 0 = clean, 1 = violations found.
"""

import ast
import sys
from pathlib import Path

# Repo root relative to this script (``<repo>/scripts/lint_param_store.py``)
# -- anchor all paths here so the lint works regardless of caller cwd.
REPO_ROOT = Path(__file__).resolve().parent.parent

# Files known to use ParameterStore-backed properties
SCAN_FILES = [
    'services/mean_reversion_strategy.py',
    'services/grid_strategy.py',
    'services/strategy_engine.py',
    'services/risk_manager.py',
]


def check_file(filepath: str) -> list[str]:
    """Return list of violation descriptions for a file."""
    abs_path = REPO_ROOT / filepath
    source = abs_path.read_text(encoding='utf-8')
    tree = ast.parse(source, filename=str(abs_path))
    violations = []

    for node in ast.walk(tree):
        if not isinstance(node, ast.ClassDef):
            continue

        # Collect UPPER_CASE class-level constants
        constants = set()
        for item in node.body:
            if isinstance(item, ast.Assign):
                for target in item.targets:
                    if isinstance(target, ast.Name) and target.id.isupper():
                        constants.add(target.id)

        if not constants:
            continue

        # Check if class has a param_store
        has_store = False
        for item in ast.walk(node):
            if isinstance(item, ast.Attribute) and item.attr in (
                '_param_store', '_params',
            ):
                has_store = True
                break
        if not has_store:
            continue

        # Collect property method names and the constants they reference
        # (properties are the ParameterStore-aware wrappers that provide fallback)
        property_methods = set()
        property_backed_constants = set()
        for item in node.body:
            if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                is_property = any(
                    isinstance(d, ast.Name) and d.id == 'property'
                    for d in item.decorator_list
                )
                if is_property:
                    property_methods.add(item.name)
                    # Find which constants this property references as fallback
                    for sub in ast.walk(item):
                        if (
                            isinstance(sub, ast.Attribute)
                            and isinstance(sub.value, ast.Name)
                            and sub.value.id == 'self'
                            and sub.attr in constants
                        ):
                            property_backed_constants.add(sub.attr)

        # Only flag constants that HAVE a property wrapper (true bypass)
        # Constants without properties are intentionally not store-backed.
        if not property_backed_constants:
            continue

        # Walk non-property methods for self.CONSTANT references
        for item in node.body:
            if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                if item.name in property_methods:
                    continue  # skip property defs (they provide the fallback)
                for sub in ast.walk(item):
                    if (
                        isinstance(sub, ast.Attribute)
                        and isinstance(sub.value, ast.Name)
                        and sub.value.id == 'self'
                        and sub.attr in property_backed_constants
                    ):
                        violations.append(
                            f"  {filepath}:{sub.lineno} - "
                            f"{node.name}.{item.name}() uses self.{sub.attr} "
                            f"(should use ParameterStore property)"
                        )

    return violations


def main() -> int:
    all_violations = []
    missing = []
    for filepath in SCAN_FILES:
        if (REPO_ROOT / filepath).exists():
            all_violations.extend(check_file(filepath))
        else:
            missing.append(filepath)

    if missing:
        # Fail loudly -- a missing scan target is almost always a rename
        # that bypassed the lint, not an intentional deletion.
        print("ParameterStore lint: MISSING scan targets:")
        for m in missing:
            print(f"  {m}")
        return 1

    if all_violations:
        print("ParameterStore bypass violations found:")
        for v in all_violations:
            print(v)
        return 1

    print("ParameterStore lint: PASSED")
    return 0


if __name__ == '__main__':
    sys.exit(main())
