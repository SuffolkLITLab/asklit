import pytest

from asklit.hosted.models import Document
from test_api import new_bot, publish


def source_bot(hosted):
    bot = new_bot(hosted)
    with hosted[1].transaction() as db:
        db.add(Document(
            bot_id=bot["id"], filename="guide.txt", knowledgebase="default",
            content_hash="guide", size=10, storage_key="unused", embedding_model="fake",
            status="ready", chunks=[{"content": "Housing guidance", "page_number": 1}],
            embeddings=[[1, 0]],
        ))
    return bot


def save_details(client, bot, title="Tenant rights guide", url="https://example.org/guide"):
    base = f"/api/bots/{bot['id']}"
    bot = client.get(base).json()
    bot["config"]["source_details"] = [{
        "knowledgebase": "default", "filename": "guide.txt", "title": title, "url": url,
    }]
    return client.put(base, json={"version": bot["version"], "config": bot["config"]})


def test_source_details_preview_publication_and_draft_isolation(hosted):
    bot = source_bot(hosted)
    client = hosted[3]
    saved = save_details(client, bot)
    assert saved.status_code == 200, saved.text
    bot = saved.json()
    preview = client.post(f"/api/bots/{bot['id']}/preview", json={"profile": "default", "message": "housing"})
    assert preview.status_code == 200, preview.text
    source = preview.json()["sources"][0]
    assert source["filename"] == "guide.txt"
    assert source["title"] == "Tenant rights guide"
    assert source["url"] == "https://example.org/guide"
    publish(hosted, bot)
    assert save_details(client, bot, "Revised guide", "https://example.org/revised").status_code == 200
    conv = client.post(f"/api/public/bots/{bot['id']}/conversations", json={}).json()
    result = client.post(
        f"/api/public/conversations/{conv['id']}/messages",
        json={"message": "housing", "request_id": "first"},
        headers={"Authorization": "Bearer " + conv["token"]},
    )
    assert result.status_code == 200, result.text
    assert result.json()["sources"][0] == source


@pytest.mark.parametrize("url", ["javascript:alert(1)", "data:text/html,bad", "file:///tmp/test", "/relative"])
def test_source_links_require_http_or_https(hosted, url):
    bot = source_bot(hosted)
    assert save_details(hosted[3], bot, url=url).status_code == 422


def test_source_details_survive_workspace_and_knowledgebase_rename(hosted):
    bot = source_bot(hosted)
    client = hosted[3]
    bot = save_details(client, bot).json()
    base = f"/api/bots/{bot['id']}"
    renamed = client.post(base + "/knowledgebases/rename", json={
        "version": bot["version"], "old_name": "default", "new_name": "guides",
    })
    assert renamed.status_code == 200, renamed.text
    details = renamed.json()["config"]["source_details"]
    assert details[0]["knowledgebase"] == "guides"
    exported = client.get(base + "/workspace")
    other = new_bot(hosted)
    imported = client.post(f"/api/bots/{other['id']}/workspace", json={
        "version": other["version"], "yaml": exported.text,
    })
    assert imported.status_code == 200, imported.text
    assert client.get(f"/api/bots/{other['id']}").json()["config"]["source_details"] == details


def test_optional_details_can_be_cleared(hosted):
    bot = source_bot(hosted)
    client = hosted[3]
    assert save_details(client, bot, title="", url="").status_code == 200
    result = client.post(f"/api/bots/{bot['id']}/preview", json={"profile": "default", "message": "housing"})
    assert result.status_code == 200, result.text
    assert result.json()["sources"][0]["title"] == ""
    assert result.json()["sources"][0]["url"] == ""
