from concurrent.futures import ThreadPoolExecutor
import pytest
from registrar_agent.model_router import ModelRouter
from registrar_agent.shared.errors import ModelUnavailable

class FakeModel:
    def __init__(self, name, fail=False): self.name, self.fail = name, fail
    def chat(self, messages, tools=None):
        if self.fail: raise ModelUnavailable('offline')
        return self.name
    def check(self): pass

@pytest.fixture
def router():
    return ModelRouter(FakeModel('basic'), FakeModel('advanced'), FakeModel('math'), 'basic', 'advanced', 'math')

@pytest.mark.parametrize(('query','tier'), [
    ('Show my schedule', 'basic'), ('What is my GPA?', 'basic'),
    ('Enroll me in CS 101 and show my schedule', 'advanced'),
    ('Show my GPA for S1002', 'advanced'),
    ('Calculate my GPA then enroll me in CS 101', 'advanced'),
    ('Calculate my semester GPA', 'math'), ('Solve 14 + 25', 'math'),
])
def test_routes_by_task(router, query, tier):
    assert router.choose(query).tier == tier
    with router.request(query) as route:
        assert router.chat([]) == tier
        assert route.model == tier

def test_missing_selected_model_falls_back_with_event(router):
    router.math.fail = True
    events = []
    with router.request('Calculate GPA') as decision:
        decision.on_fallback = lambda reason: events.append(decision.model)
        assert router.chat([]) == 'basic'
        assert decision.tier == 'basic' and events == ['basic']

def test_separate_concurrent_requests_do_not_share_selection(router):
    def run(request):
        with router.request(request):
            return router.chat([])
    with ThreadPoolExecutor(max_workers=3) as pool:
        assert list(pool.map(run, ['Hi', 'Calculate GPA', 'Enroll in CS 101'])) == ['basic', 'math', 'advanced']


def test_router_fallback_can_happen_only_once(router):
    events = []
    with router.request('Calculate GPA') as decision:
        decision.on_fallback = events.append
        assert router.retry_with_basic('no native call')
        assert not router.retry_with_basic('again')
        assert decision.model == 'basic' and events == ['no native call']


def test_coordinator_retries_basic_before_any_specialist(system, user):
    from conftest import ScriptedModel, call, say
    basic, advanced, math = ScriptedModel(), ScriptedModel(), ScriptedModel()
    math.script(*[say('I will calculate it.') for _ in range(system.settings.max_agent_steps)])
    basic.script(call('ask_records', request='Get my GPA'),
                 call('get_student_profile', student_id='S1001'),
                 say('Your GPA is 3.64.'), say('Your GPA is 3.64.'))
    model = ModelRouter(basic, advanced, math, 'basic', 'advanced', 'math')
    system.coordinator.model = model
    for agent in system.agents.values(): agent.model = model
    response = system.coordinator.handle(user('S1001'), 'Calculate my GPA')
    assert any(event.name == 'fallback' for event in response.trace)
    assert [result.agent for result in response.agent_results] == ['records']
    assert '3.64' in response.reply


def test_model_failure_does_not_fallback_after_a_write(router):
    router.math.fail = True
    with router.request('Calculate GPA') as decision:
        decision.can_fallback = lambda: False
        with pytest.raises(ModelUnavailable):
            router.chat([])
        assert decision.tier == 'math'
