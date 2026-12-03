from registrar_agent.shared.models import RequestContext
from conftest import say


def test_policy_answer_without_retrieved_source_is_not_claimed(system, model, user):
    model.script(say('The fee is $99 [Invented Policy].'))
    result = system.agents['compliance'].run('best pizza recipe', RequestContext(user('S1001')))
    # Still answered, but labelled as general guidance with the unverifiable
    # amount and invented citation removed.
    assert result.ok
    assert '$99' not in result.message and '[Invented Policy]' not in result.message
    assert 'General guidance' in result.message


def test_invented_citation_is_rejected(system, model, user):
    model.script(say('There is a fee [Invented Policy].'))
    result = system.agents['compliance'].run('how much does an official transcript cost', RequestContext(user('S1001')))
    assert not result.ok
    assert '[Invented Policy]' not in result.message
    assert 'Sources:' in result.message
