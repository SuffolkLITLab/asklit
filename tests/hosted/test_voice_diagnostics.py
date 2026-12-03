import json
import pytest
from asklit.hosted import voice_pilots as pilots
from test_voice_pilots import enable_paid_voice, save, conversation, microphone_turn

from test_api import new_bot, publish


def records(caplog):
    return [json.loads(r.message.removeprefix('voice_diagnostic ')) for r in caplog.records
            if r.name == 'asklit.voice']


def test_browser_diagnostics_access_schema_and_privacy(hosted, caplog):
    _, _, _, client, user, _ = hosted
    bot = new_bot(hosted)
    path = '/api/public/bots/' + bot['id'] + '/voice/diagnostics'
    body = {'stage': 'microphone', 'error': 'NotAllowedError'}
    assert client.post(path, json=body).status_code == 404
    publish(hosted, bot)
    response = client.post(path, json=body)
    assert response.status_code == 200
    assert records(caplog)[-1] == {'event': 'browser_failure', 'diagnostic_id': response.json()['diagnostic_id'],
                                  'target_id': bot['id'], 'preview': False, 'stage': 'microphone', 'error_type': 'NotAllowedError'}
    before = len(records(caplog))
    for invalid in [dict(body, transcript='private speech'), dict(body, error='private credential'), dict(body, stage='arbitrary')]:
        assert client.post(path, json=invalid).status_code == 422
    assert len(records(caplog)) == before
    preview = '/api/bots/' + bot['id'] + '/preview/voice/diagnostics'
    csrf = client.headers.pop('x-csrf-token', None)
    assert client.post(preview, json=body).status_code == 403
    if csrf:
        client.headers['x-csrf-token'] = csrf
    assert user('outsider').post(preview, json=body).status_code == 404
    assert user('alice').post(preview, json=body).status_code == 200
    assert records(caplog)[-1]['preview'] is True
    assert 'private' not in caplog.text


def test_browser_diagnostics_rate_limit_does_not_exhaust_conversations(hosted):
    _, _, _, client, _, _ = hosted
    bot = new_bot(hosted)
    publish(hosted, bot)
    path = '/api/public/bots/' + bot['id']
    for _ in range(30):
        assert client.post(path + '/voice/diagnostics', json={'stage': 'policy'}).status_code == 200
    assert client.post(path + '/voice/diagnostics', json={'stage': 'policy'}).status_code == 429
    assert client.post(path + '/conversations', json={}).status_code == 200


def test_live_failure_has_correlated_reference_without_credentials(hosted, caplog):
    _, _, _, client, _, _ = hosted
    bot = new_bot(hosted)
    publish(hosted, bot)
    conv = client.post('/api/public/bots/' + bot['id'] + '/conversations', json={}).json()
    with client.websocket_connect('/api/public/conversations/' + conv['id'] + '/messages/live',
                                  headers={'origin': 'http://testserver'}) as ws:
        ws.send_json({'token': 'secret-invalid-token', 'body': {'request_id': 'private-request'}})
        ws.send_bytes(bytes(1024))
        error = ws.receive_json()
    assert error['status'] == 404
    matching = [r for r in records(caplog) if r['diagnostic_id'] == error['diagnostic_id']]
    assert any(r['event'] == 'socket_failed' and r['stage'] == 'answer' for r in matching)
    assert 'secret-invalid-token' not in caplog.text
    assert 'private-request' not in caplog.text


@pytest.mark.parametrize('preview', [False, True])
@pytest.mark.parametrize('phase', ['setup', 'session'])
@pytest.mark.parametrize('status,code,category', [
    (400, 'FAILED_PRECONDITION', 'configuration'),
    (401, 'UNAUTHENTICATED', 'authorization'),
    (403, 'PERMISSION_DENIED', 'authorization'),
    (429, 'RESOURCE_EXHAUSTED', 'quota'),
    (503, 'UNAVAILABLE', 'unavailable'),
])
def test_gemini_rejections_are_safe_and_release_turn(hosted, monkeypatch, caplog, preview, phase, status, code, category):
    settings, store, _, client, user, _ = hosted
    settings.gemini_api_key = 'private-api-key'
    enable_paid_voice(store)
    bot = save(hosted, new_bot(hosted), voice_model=pilots.GEMINI)
    publish(hosted, bot)
    path, headers = conversation(hosted, bot)
    connections = []
    event = {'error': {'code': status, 'status': code, 'message': 'private provider message'}}
    class Socket:
        async def __aenter__(self):
            connections.append(True)
            return self
        async def __aexit__(self, *args): pass
        async def send(self, data): pass
        async def recv(self): return json.dumps(event if phase == 'setup' else {'setupComplete': {}})
        async def __aiter__(self): yield json.dumps(event)
    monkeypatch.setattr(pilots, 'connect', lambda *a, **kw: Socket())
    if preview:
        client = user('alice')
        url = '/api/bots/' + bot['id'] + '/preview'
        headers = {}
        body = microphone_turn()
    else:
        url = path + '/messages'
        body = {**microphone_turn(), 'request_id': 'failed-test'}
    response = client.post(url, headers={**headers, 'Accept': 'application/x-ndjson'}, json=body)
    failure = json.loads(response.text.splitlines()[-1])
    assert failure['status'] == 502
    assert failure['code'] == 'voice_provider_' + category
    assert len(connections) == 1  # Never replay potentially billable audio automatically.
    diagnostic = next(r for r in records(caplog) if r['event'] == 'provider_failed')
    assert diagnostic['provider_status'] == status
    assert diagnostic['provider_code'] == code
    assert diagnostic['stage'] == phase
    assert 'private' not in caplog.text and 'private' not in response.text
    from asklit.hosted.models import UsageEvent
    from sqlalchemy import select
    with store.transaction() as db:
        assert db.scalar(select(UsageEvent)).status == 'failed'
    async def healthy(*args, recording=None, **kwargs):
        recording.question = 'Synthetic question'
        return {'answer': 'Recovered', 'voice_audio': 'synthetic', 'usage': None}
    monkeypatch.setattr(pilots, 'gemini_turn', healthy)
    if not preview:
        body['request_id'] = 'retry-test'
    retry = client.post(url, headers=headers, json=body)
    assert retry.status_code == 200
    assert retry.json()['answer'] == 'Recovered'


def test_provider_handshake_and_close_details_exclude_secrets():
    from websockets.exceptions import InvalidStatus, ConnectionClosedError
    from websockets.http11 import Response
    from websockets.datastructures import Headers
    from websockets.frames import Close
    from asklit.hosted.voice_provider_errors import fields, user_error
    error = InvalidStatus(Response(429, 'private reason', Headers({'secret': 'private-key'}), b'private body'))
    assert fields(error) == {'provider_status': 429, 'provider_code': None, 'close_code': None}
    assert user_error(error).code == 'voice_provider_quota'
    error = ConnectionClosedError(Close(1011, 'private reason'), None)
    assert fields(error)['close_code'] == 1011
    assert 'private' not in str(fields(error))


@pytest.mark.parametrize('reason,category', [
    ('Quota exceeded for private-project', 'quota'),
    ('API key not valid: private-key', 'authorization'),
    ('Permission denied for private-account', 'authorization'),
    ('Service unavailable private-detail', 'unavailable'),
    ('Billing is disabled private-project', 'configuration'),
])
def test_gemini_close_reason_is_classified_but_never_exposed(reason, category):
    from websockets.exceptions import ConnectionClosedError
    from websockets.frames import Close
    from asklit.hosted.voice_provider_errors import fields, user_error
    error = ConnectionClosedError(Close(1008, reason), None)
    assert user_error(error).code == 'voice_provider_' + category
    assert 'private' not in str(fields(error)) + user_error(error).detail
