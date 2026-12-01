from sqlalchemy import select
from asklit.hosted.models import Audit, LocalAccount, Membership, User
from test_approval_requests import operator


def test_global_admin_grant_revoke_and_authorization(hosted):
    path = '/api/operator/accounts/alice/global-admin'
    client = hosted[4]('alice')
    assert client.put(path, json={'enabled': True}).status_code == 403
    assert client.get('/api/operator/accounts/bob').status_code == 403
    client = operator(hosted)
    client.headers.pop('x-csrf-token')
    assert client.put(path, json={'enabled': True}).status_code == 403
    client = hosted[4]('owner')
    assert client.put(path, json={'enabled': True}).json()['operator']
    hosted[0].require_author_approval = True
    assert hosted[4]('alice').get('/api/operator/accounts').status_code == 200
    client = hosted[4]('owner')
    assert client.put('/api/operator/accounts/owner/global-admin', json={'enabled': False}).status_code == 409
    assert client.put(path, json={'enabled': False}).json()['operator'] is False
    assert hosted[4]('alice').get('/api/operator/accounts').status_code == 403
    with hosted[1].transaction() as db:
        assert set(db.scalars(select(Audit.action).where(Audit.target == 'alice'))) == {'platform_admin.grant', 'platform_admin.revoke'}


def test_account_memberships_roles_and_move(hosted):
    client = operator(hosted)
    info = client.get('/api/operator/accounts/outsider').json()
    assert info['organizations'] == [{'id': 'other', 'name': 'Other', 'role': 'owner', 'archived': False}]
    path = '/api/operator/organizations/other/members/outsider'
    assert client.patch(path, json={'role': 'member'}).status_code == 409
    with hosted[1].transaction() as db:
        db.add(Membership(org_id='other', user_id='bob', role='owner'))
    assert client.patch(path, json={'role': 'admin'}).status_code == 200
    assert client.patch(path, json={'role': 'invalid'}).status_code == 422
    assert client.post(path + '/move/school').status_code == 200
    info = client.get('/api/operator/accounts/outsider').json()
    assert info['organizations'][0]['id'] == 'school'
    assert info['organizations'][0]['role'] == 'member'
    assert hosted[4]('bob').patch('/api/operator/organizations/school/members/alice', json={'role': 'owner'}).status_code == 403
    client = hosted[4]('owner')
    assert client.get('/api/operator/accounts/missing').status_code == 404
    assert client.put('/api/operator/accounts/missing/global-admin', json={'enabled': True}).status_code == 404


def test_local_global_admin_cannot_be_reset_or_disabled_by_org_owner(hosted):
    client = operator(hosted)
    with hosted[1].transaction() as db:
        db.add(LocalAccount(user_id='alice', username='alice@example.org', managed_org_id='school', password_hash='unused', must_change_password=True))
    path = '/api/operator/accounts/alice/global-admin'
    assert client.put(path, json={'enabled': True}).status_code == 409
    with hosted[1].transaction() as db:
        account = db.get(LocalAccount, 'alice')
        account.must_change_password = False
        account.enabled = False
    assert client.put(path, json={'enabled': True}).status_code == 409
    with hosted[1].transaction() as db:
        db.get(LocalAccount, 'alice').enabled = True
    assert client.put(path, json={'enabled': True}).status_code == 200
    path = '/api/organizations/school/local-accounts/alice'
    assert client.patch(path, json={'enabled': False}).status_code == 403
    assert client.post(path + '/password', json={'password': 'a-long-new-password'}).status_code == 403
    with hosted[1].transaction() as db:
        assert db.get(LocalAccount, 'alice').enabled
        assert db.get(LocalAccount, 'alice').password_hash == 'unused'
