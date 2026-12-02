"""File inclusion survives saving and never treats unchecked files as missing."""

from asklit.hosted.models import Document
from asklit.hosted.portability import scaffold_config
from test_api import new_bot


def test_selected_missing_and_disconnected_files(hosted):
    bot = new_bot(hosted)
    settings, store, runtime, client = hosted[:4]
    base = f"/api/bots/{bot['id']}"
    with store.transaction() as db:
        for name in ("included.txt", "excluded.txt"):
            db.add(Document(
                bot_id=bot["id"], filename=name, knowledgebase="default",
                content_hash=name, size=10, storage_key="unused",
                embedding_model="fake", status="ready",
                chunks=[{"content": name}], embeddings=[[1, 0]],
            ))

    def save(files, enabled=True):
        current = client.get(base).json()
        current["config"]["profiles"][0].update(
            connected_files=files, files_enabled=enabled,
        )
        response = client.put(base, json={
            "version": current["version"], "config": current["config"],
        })
        assert response.status_code == 200, response.text
        return response.json()

    def publish(current):
        return client.post(base + "/publish", json={"version": current["version"]})

    current = save(["included.txt"])
    assert publish(current).status_code == 200
    docs = client.get(base + "/documents").json()
    assert {d["filename"] for d in docs} == {"included.txt", "excluded.txt"}
    with store.transaction() as db:
        from asklit.hosted.runtime import selected_documents
        uploaded = selected_documents(db, bot["id"])
        profile = current["config"]["profiles"][0]
        assert [d.filename for d in runtime.connected_documents(uploaded, profile)] == ["included.txt"]

    current = save(["missing-b.txt", "included.txt", "missing-a.txt"])
    response = publish(current)
    assert response.status_code == 422
    detail = response.json()["detail"]
    assert "Default" in detail and "missing-a.txt, missing-b.txt" in detail
    assert "included.txt" not in detail and "excluded.txt" not in detail

    current = save([], enabled=False)
    assert publish(current).status_code == 200
    profile = current["config"]["profiles"][0]
    assert runtime.connected_documents(uploaded, profile) == []
    response = client.post(base + "/scenarios/generate", json={
        "profile": "default", "model": "default", "count": 2,
    })
    assert response.status_code == 422
    assert "Add and index sources" in response.json()["detail"]
    exported = scaffold_config(current["config"], settings, uploaded)
    assert exported["prompt_profiles"][0]["knowledgebase"] not in {
        d.knowledgebase for d in uploaded
    }

    # Legacy empty lists still connect every uploaded file.
    current = save([])
    assert len(runtime.connected_documents(uploaded, current["config"]["profiles"][0])) == 2
