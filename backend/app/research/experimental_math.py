"""Evaluate a small polynomial grammar with exact arithmetic and no executable inputs."""
import ast
from fractions import Fraction
import re


_COMMAND = re.compile(r"^\s*(calculate|evaluate|equivalence)\s*:\s*(.+)\s*$", re.I)
_CHARACTERS = re.compile(r"[a-zA-Zα-ωΑ-Ω0-9. ()+*/^\-]+")
_VARIABLE = re.compile(r"[a-zA-Zα-ωΑ-Ω]\Z")
_NUMBER = re.compile(r"-?\d{1,8}(?:\.\d{1,6})?\Z")
_SUPERSCRIPTS = str.maketrans({"²": "^2", "³": "^3", "⁴": "^4", "−": "-", "×": "*", "÷": "/"})


class UnsupportedExpression(ValueError):
    pass


def _checked(terms):
    terms = {key: value for key, value in terms.items() if value}
    if len(terms) > 32 or any(len(key) > 4 or value.numerator.bit_length() > 120 or
                             value.denominator.bit_length() > 120 for key, value in terms.items()):
        raise UnsupportedExpression
    return terms


def _merge(left, right, sign=1):
    combined = dict(left)
    for key, value in right.items():
        combined[key] = combined.get(key, 0) + sign * value
    return _checked(combined)


def _multiply(left, right):
    combined = {}
    for a, x in left.items():
        for b, y in right.items():
            key = tuple(sorted(a + b))
            combined[key] = combined.get(key, 0) + x * y
    return _checked(combined)


def _polynomial(expression, values):
    expression = expression.translate(_SUPERSCRIPTS).replace("^", "**").strip()
    if len(expression) > 120 or not _CHARACTERS.fullmatch(expression):
        raise UnsupportedExpression
    try:
        tree = ast.parse(expression, mode="eval")
    except (SyntaxError, ValueError):
        raise UnsupportedExpression from None
    if sum(1 for _ in ast.walk(tree)) > 48:
        raise UnsupportedExpression

    def visit(node):
        if isinstance(node, ast.Constant):
            token = ast.get_source_segment(expression, node) or ""
            if not _NUMBER.fullmatch(token):
                raise UnsupportedExpression
            return {(): Fraction(token)}
        if isinstance(node, ast.Name) and _VARIABLE.fullmatch(node.id):
            return {(): values[node.id]} if node.id in values else {(node.id,): Fraction(1)}
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
            terms = visit(node.operand)
            return terms if isinstance(node.op, ast.UAdd) else {key: -value for key, value in terms.items()}
        if not isinstance(node, ast.BinOp):
            raise UnsupportedExpression
        left = visit(node.left)
        if isinstance(node.op, ast.Pow):
            if not isinstance(node.right, ast.Constant) or type(node.right.value) is not int or not 0 <= node.right.value <= 4:
                raise UnsupportedExpression
            if not any(left.values()) and node.right.value == 0:
                raise UnsupportedExpression
            terms = {(): Fraction(1)}
            for _ in range(node.right.value):
                terms = _multiply(terms, left)
            return terms
        right = visit(node.right)
        if isinstance(node.op, (ast.Add, ast.Sub)):
            return _merge(left, right, -1 if isinstance(node.op, ast.Sub) else 1)
        if isinstance(node.op, ast.Mult):
            return _multiply(left, right)
        if isinstance(node.op, ast.Div) and set(right) == {()} and right[()]:
            return _checked({key: value / right[()] for key, value in left.items()})
        raise UnsupportedExpression

    return _checked(visit(tree.body))


def calculation(question):
    """Return a user-input result, an explicit rejection, or None for a document question."""
    match = _COMMAND.fullmatch(question)
    if not match:
        return None
    command, payload = match.groups()
    try:
        if command.lower() == "equivalence":
            left, right = payload.split("=")
            equal = _polynomial(left, {}) == _polynomial(right, {})
            return "Equivalent polynomials" if equal else "Different polynomials"
        values = {}
        expression, separator, substitutions = payload.partition(";")
        if separator:
            if command.lower() != "evaluate" or len(substitutions) > 80:
                raise UnsupportedExpression
            for pair in substitutions.split(","):
                name, value = (item.strip() for item in pair.split("="))
                if not _VARIABLE.fullmatch(name) or not _NUMBER.fullmatch(value) or name in values or len(values) == 6:
                    raise UnsupportedExpression
                values[name] = Fraction(value)
        polynomial = _polynomial(expression, values)
        if any(polynomial):
            raise UnsupportedExpression
        return str(polynomial.get((), 0))
    except ValueError:
        return ""
