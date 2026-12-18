"""A tiny safe language for model-authored expressions and comparisons.

Model text is parsed into a syntax tree, validated against an allowlist and
interpreted by the walker below. It is never passed to eval, exec or a shell.
"""
import ast
import re

MAX_LEN = 160
MAX_NODES = 40
MAX_INT = 1_000_000
RECEIPT_FIELDS = ("subtotal", "credit", "shipping", "total")
COMPARISON_NAMES = ("subtotal", "balance", "credit")
_ALLOWED_CHARS = re.compile(r"^[A-Za-z0-9_ .()+\-,<>=!]*$")
_OPS = {ast.LtE: "<=", ast.Lt: "<", ast.GtE: ">=", ast.Gt: ">", ast.Eq: "==", ast.NotEq: "!="}


class ExprError(ValueError):
    pass


def _parse(text):
    if not isinstance(text, str) or not text.strip():
        raise ExprError("Expression must be non-empty text")
    text = text.strip()
    for a, b in (("≤", "<="), ("≥", ">="), ("≠", "!="), ("−", "-"), ("–", "-")):
        text = text.replace(a, b)
    if len(text) > MAX_LEN:
        raise ExprError(f"Expression is longer than {MAX_LEN} characters")
    if not _ALLOWED_CHARS.match(text) or "__" in text:
        raise ExprError("Expression contains characters outside the allowed language")
    try:
        tree = ast.parse(text, mode="eval")
    except SyntaxError as exc:
        raise ExprError(f"Cannot parse expression: {exc.msg}") from None
    if sum(1 for _ in ast.walk(tree)) > MAX_NODES:
        raise ExprError("Expression is too complex")
    return tree.body


def _check(node, names, receipts):
    """Validate one arithmetic node. Returns the set of receipt names it references."""
    if isinstance(node, ast.Constant):
        if type(node.value) is not int or not 0 <= node.value <= MAX_INT:
            raise ExprError("Only integer cent literals are allowed")
        return set()
    if isinstance(node, ast.Name):
        if node.id not in names:
            raise ExprError(f"Unknown name {node.id!r}. Allowed: {', '.join(sorted(names))}")
        return set()
    if isinstance(node, ast.Attribute):
        if not receipts or not isinstance(node.value, ast.Name) or node.value.id not in ("before", "after"):
            raise ExprError("Only before.<field> and after.<field> may use a dot")
        if node.attr not in RECEIPT_FIELDS:
            raise ExprError(f"Unknown receipt field {node.attr!r}")
        return {node.value.id}
    if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Add, ast.Sub)):
        return _check(node.left, names, receipts) | _check(node.right, names, receipts)
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
        return _check(node.operand, names, receipts)
    if isinstance(node, ast.Call):
        if not isinstance(node.func, ast.Name) or node.func.id not in ("min", "max"):
            raise ExprError("Only min(...) and max(...) may be called")
        if node.keywords or not 2 <= len(node.args) <= 4:
            raise ExprError("min and max take two to four plain arguments")
        used = set()
        for arg in node.args:
            used |= _check(arg, names, receipts)
        return used
    raise ExprError(f"{type(node).__name__} is not part of the allowed language")


def _eval(node, env):
    if isinstance(node, ast.Constant):
        return node.value
    if isinstance(node, ast.Name):
        return env[node.id]
    if isinstance(node, ast.Attribute):
        return env[node.value.id][node.attr]
    if isinstance(node, ast.BinOp):
        left, right = _eval(node.left, env), _eval(node.right, env)
        return left + right if isinstance(node.op, ast.Add) else left - right
    if isinstance(node, ast.UnaryOp):
        return -_eval(node.operand, env)
    if isinstance(node, ast.Call):
        values = [_eval(arg, env) for arg in node.args]
        return min(values) if node.func.id == "min" else max(values)
    raise ExprError("Unsupported node")  # unreachable after validation


class Expression:
    """Integer arithmetic over named variables, + and -, min and max."""

    def __init__(self, text, names):
        self.node = _parse(text)
        if isinstance(self.node, ast.Compare):
            raise ExprError("A value expression cannot contain a comparison")
        _check(self.node, set(names), receipts=False)
        self.text = ast.unparse(self.node)

    def evaluate(self, env):
        return _eval(self.node, env)


class Comparison:
    """Exactly one comparison between two arithmetic sides that reference both receipts."""

    def __init__(self, text):
        node = _parse(text)
        if not isinstance(node, ast.Compare) or len(node.ops) != 1:
            raise ExprError("A check must be exactly one comparison, for example a <= b")
        if type(node.ops[0]) not in _OPS:
            raise ExprError("Allowed comparison operators: <= < >= > == !=")
        used = _check(node.left, set(COMPARISON_NAMES), True) | _check(node.comparators[0], set(COMPARISON_NAMES), True)
        if used != {"before", "after"}:
            raise ExprError("The comparison must reference both receipts, e.g. before.total and after.total")
        self.left, self.right, self.op = node.left, node.comparators[0], type(node.ops[0])
        self.text = ast.unparse(node)

    def evaluate(self, before, after, balance):
        env = {"before": before, "after": after, "balance": balance,
               "subtotal": after["subtotal"], "credit": after["credit"]}
        a, b = _eval(self.left, env), _eval(self.right, env)
        return {ast.LtE: a <= b, ast.Lt: a < b, ast.GtE: a >= b, ast.Gt: a > b,
                ast.Eq: a == b, ast.NotEq: a != b}[self.op]

    def probe(self):
        """Run the comparison on a lower, an equal and a higher bill. It must be able to fail."""
        before = {"subtotal": 6000, "credit": 0, "shipping": 0, "total": 6000}
        cases = {
            "lower": {"subtotal": 6000, "credit": 100, "shipping": 0, "total": 5900},
            "equal": {"subtotal": 6000, "credit": 600, "shipping": 600, "total": 6000},
            "higher": {"subtotal": 6000, "credit": 100, "shipping": 600, "total": 6500},
        }
        results = {name: self.evaluate(dict(before), after, after["credit"]) for name, after in cases.items()}
        # A correct receipt where the basket is smaller than the balance: credit is limited to the goods price.
        results["small_basket"] = self.evaluate({"subtotal": 300, "credit": 0, "shipping": 600, "total": 900},
                                                {"subtotal": 300, "credit": 300, "shipping": 600, "total": 600}, 1250)
        return results
