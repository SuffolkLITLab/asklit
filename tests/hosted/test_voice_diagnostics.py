import json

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
