"""Citation presentation must not disable access to connected reference facts."""
import base64
from types import SimpleNamespace

import pytest

from asklit.hosted.schemas import BotConfig
from test_speech import recording


@pytest.mark.parametrize("voice", [False, True])
@pytest.mark.parametrize("short", [False, True])
def test_citation_visibility_keeps_identical_enabled_context(hosted, monkeypatch, voice, short):
    from asklit.hosted import voice_pilots

    fact = (
        "The workshop begins at 9:30 AM on Tuesday in Room 42. "
        "Participants should arrive ten minutes early and bring the registration form."
    )
    if short:
        fact = "The workshop begins at 9:30 AM on Tuesday in Room 42."
    def document(id, filename, content):
        return SimpleNamespace(
            id=id, filename=filename, status="ready", knowledgebase="default",
            embedding_model="fake", chunks=[{"content": content, "page_number": 1}],
            embeddings=[[1, 0]],
        )
    docs = [document("enabled", "workshop.txt", fact),
            document("excluded", "excluded.txt", "EXCLUDED-FACT " * 15)]
    config = BotConfig().model_dump()
    config["profiles"][0]["connected_files"] = ["workshop.txt"]
    runtime = hosted[2]
    requests = []

    def completion(messages, *args):
        requests.append(messages)
        return "9:30 AM on Tuesday in Room 42."

    runtime.completion = completion
    if voice:
        def answer(settings, model, messages, persona, recording):
            assert fact in recording.references
            return {"answer": completion(messages)}
        monkeypatch.setattr(voice_pilots, "answer", answer)

    results = []
    for visible in (True, False):
        config["show_citations"] = visible
        result = runtime.answer(
            config, docs, "When and where is the workshop?", "default",
            **({"voice_model": "gemini-3.8-live", "voice_input": base64.b64encode(recording()).decode()} if voice else {}),
        )
        results.append(result)
        prompt = requests[-1][0]["content"]
        assert fact in prompt
        assert "EXCLUDED-FACT" not in prompt
        assert "Do not mention source numbers, filenames, or reference excerpts" not in prompt
        if not visible:
            assert "Continue using the supplied knowledge-base context" in prompt
            assert "does not restrict your use of the context" in prompt
    assert results[0] == results[1]
    assert results[1]["sources"][0]["filename"] == "workshop.txt"
