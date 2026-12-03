"""Bounded arithmetic for model-directed calculations, without Python evaluation."""
import ast
from decimal import Decimal, DivisionByZero, InvalidOperation, localcontext

from registrar_agent.shared.errors import ValidationFailed
from registrar_agent.tools.base import ToolEnv, tool

_MAX = Decimal('1e18')

@tool('calculate_expression',
      'Calculate a numeric arithmetic expression. Supports parentheses and +, -, *, /. '
      'For actual student GPA or credits, use the authorized student record tools instead.',
      args={'expression': 'Arithmetic expression with numbers and +, -, *, / only, e.g. (3.0*3+4.0*4)/7'})
def calculate_expression(env: ToolEnv, expression: str) -> dict:
    if len(expression) > 200:
        raise ValidationFailed('Expression is too long.')
    try:
        tree = ast.parse(expression, mode='eval')
        if len(list(ast.walk(tree))) > 80:
            raise ValueError('too many operations')
        def evaluate(node):
            if isinstance(node, ast.Constant) and type(node.value) in (int, float):
                value = Decimal(str(node.value))
            elif isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
                value = evaluate(node.operand)
                if isinstance(node.op, ast.USub): value = -value
            elif isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Add, ast.Sub, ast.Mult, ast.Div)):
                left, right = evaluate(node.left), evaluate(node.right)
                if isinstance(node.op, ast.Add): value = left + right
                elif isinstance(node.op, ast.Sub): value = left - right
                elif isinstance(node.op, ast.Mult): value = left * right
                else: value = left / right
            else:
                raise ValueError('unsupported operation')
            if not value.is_finite() or abs(value) > _MAX:
                raise ValueError('number outside supported range')
            return value
        with localcontext() as ctx:
            ctx.prec = 28
            result = evaluate(tree.body)
    except (SyntaxError, ValueError, InvalidOperation, DivisionByZero, ZeroDivisionError, OverflowError) as exc:
        raise ValidationFailed('Use numbers, parentheses and +, -, *, / with a nonzero divisor.') from exc
    number = format(result, 'f')
    if '.' in number: number = number.rstrip('0').rstrip('.')
    if number == '-0': number = '0'
    return {'expression': expression, 'result': number,
            'summary_markdown': f'**Calculation:** `{expression}` = **{number}**'}
