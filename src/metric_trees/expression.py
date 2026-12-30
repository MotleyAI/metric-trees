"""The per-line value expression: + - * /, unary minus, numeric constants, term names and coalesce(a, b)."""

import ast
import math
from collections.abc import Callable, Mapping
from typing import final, override

_OPERATORS: dict[type[ast.operator], Callable[[float, float], float]] = {
    ast.Add: lambda a, b: a + b,
    ast.Sub: lambda a, b: a - b,
    ast.Mult: lambda a, b: a * b,
    ast.Div: lambda a, b: a / b,
}


@final
class Expression:
    """A parsed value expression over named terms."""

    def __init__(self, *, source: str, node: ast.expr, terms: set[str], nullable: set[str]):
        self.source: str = source
        self.terms: set[str] = terms  # every term the expression reads
        self.nullable: set[str] = nullable  # terms read only inside coalesce, which may be null
        self._node: ast.expr = node

    @classmethod
    def parse(cls, *, source: str, terms: list[str]) -> "Expression":
        try:
            node = ast.parse(source, mode="eval").body
        except SyntaxError as e:
            raise ValueError(f"Value expression {source!r} is not valid: {e.msg}") from e
        inside: set[str] = set()
        outside: set[str] = set()
        _check(node=node, declared=set(terms), inside=inside, outside=outside, in_coalesce=False)
        used = inside | outside
        unused = [t for t in terms if t not in used]
        if unused:
            raise ValueError(f"Value term(s) {unused} do not appear in the value expression {source!r}")
        return cls(source=source, node=node, terms=used, nullable=inside - outside)

    @classmethod
    def product(cls, *, terms: list[str]) -> "Expression":
        return cls.parse(source=" * ".join(terms), terms=terms)

    def evaluate(self, *, values: Mapping[str, float | None]) -> float:
        try:
            result = _evaluate(node=self._node, values=values)
        except ZeroDivisionError:
            result = math.nan
        if result is None:
            raise ValueError(f"Value expression {self.source!r} is null")
        if not math.isfinite(result):
            raise ValueError(f"Value expression {self.source!r} is non-finite")
        return result

    @override
    def __eq__(self, other: object) -> bool:
        return isinstance(other, Expression) and (self.source, self.terms) == (other.source, other.terms)

    @override
    def __hash__(self) -> int:
        return hash(self.source)

    @override
    def __repr__(self) -> str:
        return f"Expression({self.source!r})"


def _check(*, node: ast.AST, declared: set[str], inside: set[str], outside: set[str], in_coalesce: bool) -> None:
    def recurse(child: ast.AST, coalesce: bool = in_coalesce) -> None:
        _check(node=child, declared=declared, inside=inside, outside=outside, in_coalesce=coalesce)

    match node:
        case ast.BinOp(left=left, op=op, right=right):
            if type(op) not in _OPERATORS:
                raise ValueError(f"Operator {type(op).__name__} is not allowed in a value expression")
            recurse(left)
            recurse(right)
        case ast.UnaryOp(op=ast.USub() | ast.UAdd(), operand=operand):
            recurse(operand)
        case ast.Constant(value=value):
            _check_constant(value)
        case ast.Name(id=name):
            if name not in declared:
                raise ValueError(f"Value expression names undeclared term {name!r}")
            (inside if in_coalesce else outside).add(name)
        case ast.Call(func=ast.Name(id="coalesce"), args=args, keywords=keywords):
            if len(args) != 2 or keywords:
                raise ValueError("coalesce takes exactly two positional arguments")
            for arg in args:
                recurse(arg, True)
        case ast.Call(func=ast.Name(id=name)):
            raise ValueError(f"Function {name!r} is not allowed in a value expression; only coalesce is")
        case _:
            raise ValueError(f"{type(node).__name__} is not allowed in a value expression")


def _check_constant(value: object) -> None:
    if isinstance(value, str):
        raise ValueError(f"A string literal ({value!r}) is not allowed in a value expression")
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise ValueError(f"Constant {value!r} is not allowed in a value expression")


def _evaluate(*, node: ast.expr, values: Mapping[str, float | None]) -> float | None:
    match node:
        case ast.BinOp(left=left, op=op, right=right):
            a, b = _evaluate(node=left, values=values), _evaluate(node=right, values=values)
            if a is None or b is None:
                return None
            return _OPERATORS[type(op)](a, b)
        case ast.UnaryOp(op=op, operand=operand):
            value = _evaluate(node=operand, values=values)
            if value is None:
                return None
            return -value if isinstance(op, ast.USub) else value
        case ast.Constant(value=int() | float() as value):
            return float(value)
        case ast.Name(id=name):
            return values[name]
        case ast.Call(args=[first, second]):
            value = _evaluate(node=first, values=values)
            return value if value is not None else _evaluate(node=second, values=values)
        case _:
            raise AssertionError(f"Unchecked node {ast.dump(node)}")
