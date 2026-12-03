import pytest
from registrar_agent.shared.errors import ValidationFailed
from registrar_agent.shared.models import RequestContext


def test_math_tool_computes_bounded_arithmetic(system, user):
    result = system.agents['planning'].use(RequestContext(user('S1001')), 'calculate_expression',
                                           expression='(3.0*3+4.0*4)/7')
    assert result['result'].startswith('3.571428')


@pytest.mark.parametrize('expression', ['1/0', '__import__("os")', '2**10000', '1e300'])
def test_math_tool_rejects_unsafe_operations(system, user, expression):
    with pytest.raises(ValidationFailed):
        system.agents['planning'].use(RequestContext(user('S1001')), 'calculate_expression',
                                      expression=expression)
