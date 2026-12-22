"""Bounded interpreter for pure Python benchmark functions; never exec/eval.

This is deliberately a small Python subset, not a sandbox for arbitrary
Python programs. No imports, file I/O, reflection, loops or host callbacks.
"""
from __future__ import annotations

import ast
import math
import operator
import re
from typing import Any

_CALLS = {"len": len, "sum": sum, "min": min, "max": max, "sorted": sorted,
          "abs": abs, "all": all, "any": any, "list": list, "tuple": tuple,
          "set": set, "reversed": lambda x: list(reversed(x)), "round": round,
          "str": str, "int": int, "bool": bool}
_BINARY = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
           ast.Div: operator.truediv, ast.FloorDiv: operator.floordiv, ast.Mod: operator.mod}
_COMPARE = {ast.Eq: operator.eq, ast.NotEq: operator.ne, ast.Lt: operator.lt,
            ast.LtE: operator.le, ast.Gt: operator.gt, ast.GtE: operator.ge,
            ast.In: lambda a, b: a in b, ast.NotIn: lambda a, b: a not in b,
            ast.Is: operator.is_, ast.IsNot: operator.is_not}
_METHODS = {"lower", "upper", "strip", "split", "join", "replace", "startswith", "endswith", "count"}


def values_equal(actual: Any, expected: Any, *, numeric_tolerance: bool = False) -> bool:
    """Preserve JSON/Python boolean semantics: True is not the integer 1."""
    if type(actual) is bool or type(expected) is bool:
        return type(actual) is type(expected) and actual == expected
    if isinstance(actual, (int, float)) and isinstance(expected, (int, float)):
        if not math.isfinite(actual) or not math.isfinite(expected):
            return False
        return math.isclose(actual, expected, rel_tol=1e-7, abs_tol=1e-7) if numeric_tolerance else actual == expected
    if type(actual) is not type(expected):
        return False
    if isinstance(expected, (list, tuple)):
        return len(actual) == len(expected) and all(values_equal(a, b, numeric_tolerance=numeric_tolerance) for a, b in zip(actual, expected))
    if isinstance(expected, dict):
        return actual.keys() == expected.keys() and all(values_equal(actual[k], expected[k], numeric_tolerance=numeric_tolerance) for k in expected)
    return actual == expected


def _bounded(value: Any, _budget: list[int] | None = None, _depth: int = 0, _seen: set[int] | None = None) -> Any:
    if _budget is None:
        _budget = [2048]
        _seen = set()
    _budget[0] -= 1
    if _budget[0] < 0 or _depth > 16:
        raise ValueError("total value graph budget")
    if isinstance(value, int) and value.bit_length() > 128:
        raise ValueError("integer budget")
    if isinstance(value, float) and not math.isfinite(value):
        raise ValueError("nonfinite value")
    if isinstance(value, (str, list, tuple, set, dict)):
        if len(value) > 256:
            raise ValueError("value budget")
        if not isinstance(value, str):
            if id(value) in _seen:
                raise ValueError("shared container graph")
            _seen.add(id(value))
            for item in value:
                _bounded(item, _budget, _depth + 1, _seen)
            if isinstance(value, dict):
                for item in value.values():
                    _bounded(item, _budget, _depth + 1, _seen)
    return value


class PureExpression:
    def __init__(self) -> None:
        self.operations = 0

    def run(self, node: ast.AST, names: dict) -> Any:
        self.operations += 1
        if self.operations > 4000:
            raise ValueError("operation budget")
        return _bounded(self._run(node, names))

    def _run(self, node: ast.AST, names: dict) -> Any:
        run = lambda n: self.run(n, names)
        if isinstance(node, ast.Constant) and type(node.value) in {str, int, float, bool, type(None)}:
            return node.value
        if isinstance(node, ast.Name):
            return names[node.id]
        if isinstance(node, (ast.List, ast.Tuple, ast.Set)):
            values = [run(n) for n in node.elts]
            return {ast.List: list, ast.Tuple: tuple, ast.Set: set}[type(node)](values)
        if isinstance(node, ast.Dict):
            return {run(k): run(v) for k, v in zip(node.keys, node.values)}
        if isinstance(node, ast.BinOp) and type(node.op) in _BINARY:
            left, right = run(node.left), run(node.right)
            if isinstance(node.op, ast.Mod) and not isinstance(left, (int, float)):
                raise ValueError("string formatting is forbidden")
            if isinstance(node.op, ast.Mult):
                if isinstance(left, (str, list, tuple)) and isinstance(right, int) and len(left) * max(right, 0) > 256:
                    raise ValueError("multiplication budget")
                if isinstance(right, (str, list, tuple)) and isinstance(left, int) and len(right) * max(left, 0) > 256:
                    raise ValueError("multiplication budget")
            return _BINARY[type(node.op)](left, right)
        if isinstance(node, ast.UnaryOp):
            fn = {ast.USub: operator.neg, ast.UAdd: operator.pos, ast.Not: operator.not_}.get(type(node.op))
            if fn:
                return fn(run(node.operand))
        if isinstance(node, ast.Compare):
            left = run(node.left)
            for op, other in zip(node.ops, node.comparators):
                right = run(other)
                if type(op) not in _COMPARE or not _COMPARE[type(op)](left, right):
                    return False
                left = right
            return True
        if isinstance(node, ast.BoolOp):
            result = run(node.values[0])
            for item in node.values[1:]:
                if isinstance(node.op, ast.And) and not result or isinstance(node.op, ast.Or) and result:
                    break
                result = run(item)
            return result
        if isinstance(node, ast.IfExp):
            return run(node.body if run(node.test) else node.orelse)
        if isinstance(node, ast.Subscript):
            return run(node.value)[run(node.slice)]
        if isinstance(node, ast.Slice):
            return slice(run(node.lower) if node.lower else None, run(node.upper) if node.upper else None,
                         run(node.step) if node.step else None)
        if isinstance(node, ast.Call):
            args = [run(n) for n in node.args]
            kwargs = {k.arg: run(k.value) for k in node.keywords if k.arg is not None}
            if len(kwargs) != len(node.keywords):
                raise ValueError("unpacking forbidden")
            if isinstance(node.func, ast.Name) and node.func.id in _CALLS:
                return _CALLS[node.func.id](*args, **kwargs)
            if isinstance(node.func, ast.Attribute) and node.func.attr in _METHODS:
                receiver = run(node.func.value)
                if not isinstance(receiver, (str, list, tuple)):
                    raise ValueError("method receiver")
                return getattr(receiver, node.func.attr)(*args, **kwargs)
        if isinstance(node, (ast.ListComp, ast.GeneratorExp)) and len(node.generators) == 1:
            gen = node.generators[0]
            if not isinstance(gen.target, ast.Name) or gen.is_async:
                raise ValueError("comprehension target")
            values = []
            for value in run(gen.iter):
                local = {**names, gen.target.id: value}
                if all(self.run(cond, local) for cond in gen.ifs):
                    values.append(self.run(node.elt, local))
            return values
        raise ValueError(f"unsupported syntax: {type(node).__name__}")


def check_code(answer: str, vectors: list) -> dict:
    try:
        if len(answer) > 8000:
            raise ValueError("source budget")
        fences = re.findall(r"```(?:python|py)?\s*\n(.*?)```", answer, flags=re.S)
        source = fences[0] if len(fences) == 1 else answer.strip()
        tree = ast.parse(source)
        if len(list(ast.walk(tree))) > 300 or len(tree.body) != 1:
            raise ValueError("AST budget")
        fn = tree.body[0]
        if not isinstance(fn, ast.FunctionDef) or fn.name != "solve" or fn.decorator_list:
            raise ValueError("expected pure solve function")
        if (fn.args.vararg or fn.args.kwarg or fn.args.kwonlyargs or fn.args.defaults
                or fn.args.posonlyargs or len(fn.args.args) > 3):
            raise ValueError("function signature")
        if any(arg.arg in _CALLS for arg in fn.args.args):
            raise ValueError("builtin shadowing is not supported")
        if (fn.returns or any(arg.annotation for arg in fn.args.args) or getattr(fn, "type_params", [])
                or len({arg.arg for arg in fn.args.args}) != len(fn.args.args)):
            raise ValueError("annotations, type parameters and duplicate arguments are not supported")
        body = fn.body
        if len(body) == 2 and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant):
            body = body[1:]
        if len(body) != 1 or not isinstance(body[0], ast.Return):
            raise ValueError("only a single return expression is allowed")
        if any(isinstance(node, (ast.ListComp, ast.GeneratorExp))
               and any(isinstance(gen.target, ast.Name) and gen.target.id in _CALLS for gen in node.generators)
               for node in ast.walk(body[0])):
            raise ValueError("builtin shadowing in comprehension")
        passed = 0
        for arguments, expected in vectors:
            if len(arguments) != len(fn.args.args):
                raise ValueError("argument count")
            names = {arg.arg: _bounded(value) for arg, value in zip(fn.args.args, arguments)}
            actual = PureExpression().run(body[0].value, names)
            equal = values_equal(actual, expected, numeric_tolerance=True)
            passed += int(equal)
        return {"passed": passed == len(vectors) and bool(vectors), "tests_passed": passed,
                "tests": len(vectors), "error": None}
    except (ValueError, TypeError, SyntaxError, KeyError, IndexError, ZeroDivisionError, AttributeError, OverflowError, RecursionError):
        return {"passed": False, "tests_passed": 0, "tests": len(vectors), "error": "invalid_or_unsupported_code"}
