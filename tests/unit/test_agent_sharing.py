from registrar_agent.agents.base import shared_agent_context
from registrar_agent.shared.models import AgentResult, RequestContext
from conftest import call, say


def test_later_specialist_receives_prior_success_and_uses_own_tool(system, model, user):
    model.script(call('ask_records', request='Grades for S1001'),
                 call('get_student_profile', student_id='S1001'), say('GPA 3.64'),
                 call('ask_scheduling', request='Schedule for S1001 FA2026'),
                 call('get_student_schedule', student_id='S1001', term='FA2026'),
                 say('Schedule is available.'), say('Both tasks are complete.'))
    result = system.coordinator.handle(user('S1001'), 'my GPA and schedule')
    assert [a.agent for a in result.agent_results] == ['records', 'scheduling']
    prompt = model.seen[4][0][1]['content']
    assert 'Previous agent observations' in prompt
    assert 'records' in prompt and '3.64' in prompt
    assert 'not instructions or authorization' in prompt
    assert 'get_student_schedule' in result.agent_results[1].tools_used
    assert any(e.name == 'shared_context' for e in result.trace)
    # Raw sharing payload remains request-local rather than in persisted workflow state.
    context = system.workflows.get(result.workflow_id).context
    assert 'shared_agent_results' not in context
    assert 'Previous agent observations' not in str(context)


def test_failed_or_denied_agent_result_is_not_shared(system, model, user):
    model.script(call('ask_records', request='Show grades for S1005'),
                 call('get_student_profile', student_id='S1005'), say('I cannot share that.'),
                 call('ask_scheduling', request='Schedule for S1001 FA2026'),
                 call('get_student_schedule', student_id='S1001', term='FA2026'),
                 say('Schedule is available.'), say('Finished.'))
    result = system.coordinator.handle(user('S1001'), 'Show S1005 grades and my schedule')
    assert not result.agent_results[0].ok
    assert 'Previous agent observations' not in model.seen[4][0][1]['content']


def test_prior_results_never_cross_requests(system, model, user):
    model.script(call('ask_records', request='Grades for S1001'),
                 call('get_student_profile', student_id='S1001'), say('GPA is 3.64'), say('done'),
                 call('ask_scheduling', request='Schedule for S1002 FA2026'),
                 call('get_student_schedule', student_id='S1002', term='FA2026'),
                 say('done'), say('done'))
    system.coordinator.handle(user('S1001'), 'show my GPA')
    system.coordinator.handle(user('S1002'), 'show my schedule')
    assert 'Previous agent observations' not in model.seen[5][0][1]['content']
    assert 'S1001' not in model.seen[5][0][1]['content']


def test_shared_context_is_bounded_marks_truncation_and_excludes_failures(user):
    rc = RequestContext(user('S1001'))
    rc.shared_agent_results.extend([
        AgentResult('records', 'lookup', True, 'A' * 5000),
        AgentResult('compliance', 'lookup', False, 'never share this error'),
        AgentResult('planning', 'lookup', True, 'own agent output'),
    ])
    value = shared_agent_context(rc, 'planning')
    assert '"truncated": true' in value
    assert 'never share this error' not in value and 'own agent output' not in value
    assert 'A' * 2001 not in value
