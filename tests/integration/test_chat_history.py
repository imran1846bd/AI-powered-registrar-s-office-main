from fastapi.testclient import TestClient
from registrar_agent.channels.portal_chat import create_app
from conftest import login_as, say


def test_history_is_session_scoped_and_reset_clears_model_context(system, model):
    app = create_app(system)
    client = TestClient(app)
    assert client.get('/api/chat/history').status_code == 401
    assert client.post('/api/chat/reset').status_code == 401
    login_as(client, system, 'S1001')
    model.script(say('Hello there.'), say('You are welcome.'))
    assert client.post('/api/chat', json={'message': 'hello'}).status_code == 200
    history = client.get('/api/chat/history')
    assert history.headers['cache-control'] == 'no-store'
    assert [item['content'] for item in history.json()['messages']] == ['hello', 'Hello there.']
    assert client.post('/api/chat/reset').status_code == 200
    assert client.get('/api/chat/history').json()['messages'] == []
    assert client.post('/api/chat', json={'message': 'thanks'}).status_code == 200
    assert all(message.get('content') != 'hello' for message in model.seen[-1][0])

    other = TestClient(app)
    login_as(other, system, 'S1002')
    assert other.get('/api/chat/history').json()['messages'] == []
