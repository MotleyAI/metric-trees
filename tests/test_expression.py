import pytest

from metric_trees import Expression


def parse(source: str, *terms: str) -> Expression:
    return Expression.parse(source=source, terms=list(terms))


def test_arithmetic_and_constants():
    expr = parse("-a + b * 2 - c / 4", "a", "b", "c")
    assert expr.evaluate(values={"a": 1, "b": 3, "c": 8}) == pytest.approx(3)


def test_used_terms():
    assert parse("(a + coalesce(b, c)) * d", "a", "b", "c", "d").terms == {"a", "b", "c", "d"}


@pytest.mark.parametrize(
    ("values", "expected"),
    [({"a": None, "b": 7}, 7), ({"a": 3, "b": 7}, 3)],
)
def test_coalesce_takes_first_non_null(values: dict[str, float | None], expected: float):
    assert parse("coalesce(a, b)", "a", "b").evaluate(values=values) == expected


def test_coalesce_takes_two_arguments():
    with pytest.raises(ValueError, match="coalesce"):
        _ = parse("coalesce(a, b, c)", "a", "b", "c")


def test_default_product():
    expr = Expression.product(terms=["seats", "list_price", "fx"])
    assert expr.terms == {"seats", "list_price", "fx"}
    assert expr.evaluate(values={"seats": 2, "list_price": 10, "fx": 1.5}) == pytest.approx(30)


@pytest.mark.parametrize(
    ("source", "construct"),
    [
        ("a ** 2", "Pow"),
        ("max(a, a)", "max"),
        ("a.b", "Attribute"),
        ("a if a else a", "IfExp"),
        ("a < 1", "Compare"),
        ("'a'", "string"),
        ("a % 2", "Mod"),
        ("[a]", "List"),
        ("+a", "UnaryOp"),
        ("not a", "UnaryOp"),
    ],
)
def test_disallowed_constructs(source: str, construct: str):
    with pytest.raises(ValueError, match=construct):
        _ = parse(source, "a")


def test_unknown_term():
    with pytest.raises(ValueError, match="b"):
        _ = parse("a * b", "a")


def test_unused_term():
    with pytest.raises(ValueError, match="c"):
        _ = parse("a * b", "a", "b", "c")


def test_syntax_error():
    with pytest.raises(ValueError):
        _ = parse("a *", "a")


@pytest.mark.parametrize("values", [{"a": 1, "b": 0}, {"a": 1e308, "b": 1e-308}])
def test_non_finite_value(values: dict[str, float | None]):
    expr = parse("a / b", "a", "b")
    with pytest.raises(ValueError, match="non-finite"):
        _ = expr.evaluate(values=values)
