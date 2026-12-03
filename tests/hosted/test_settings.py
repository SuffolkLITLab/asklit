import pytest

from asklit.hosted.settings import Settings


@pytest.mark.parametrize(
    "url",
    [
        "http://project.supabase.co",
        "ftp://localhost",
        "https://user:password@project.supabase.co",
        "https://project.supabase.co?key=secret",
    ],
)
def test_reject_insecure_storage_endpoint(url):
    with pytest.raises(ValueError, match="SUPABASE_URL"):
        Settings(
            database_url="unused",
            secret_key="secret",
            storage_backend="supabase",
            supabase_url=url,
            supabase_service_role_key="secret",
        )


def test_settings_repr_does_not_expose_credentials():
    settings = Settings(
        database_url="database-password",
        secret_key="session-secret",
        google_client_secret="google-secret",
        microsoft_client_secret="microsoft-secret",
        supabase_service_role_key="storage-secret",
    )
    for value in [
        "database-password",
        "session-secret",
        "google-secret",
        "microsoft-secret",
        "storage-secret",
    ]:
        assert value not in repr(settings)


@pytest.mark.parametrize('milliseconds', [0, 99, 3001, True, 800.5])
def test_gemini_vad_rejects_invalid_silence_duration(milliseconds):
    with pytest.raises(ValueError, match='Gemini VAD silence'):
        Settings(database_url="sqlite://", secret_key="test", gemini_vad_silence_ms=milliseconds)


def test_openai_vad_rejects_unknown_mode():
    with pytest.raises(ValueError, match='OpenAI VAD mode'):
        Settings(database_url='sqlite://', secret_key='test', openai_vad_mode='unknown')


@pytest.mark.parametrize('override,expected', [(None, True), ('false', False), ('true', True)])
def test_native_voice_defaults_and_environment_rollback(monkeypatch, override, expected):
    import os
    monkeypatch.setattr('dotenv.load_dotenv', lambda *args, **kwargs: None)
    monkeypatch.setattr(os, 'environ', {'ASKLIT_DEV_MODE': 'true'})
    if override is not None:
        monkeypatch.setenv('ASKLIT_GEMINI_NATIVE_TURN_DETECTION', override)
        monkeypatch.setenv('ASKLIT_OPENAI_NATIVE_TURN_DETECTION', override)
    settings = Settings.from_env()
    assert settings.gemini_native_turn_detection is expected
    assert settings.openai_native_turn_detection is expected
    direct = Settings(database_url='sqlite://', secret_key='test')
    assert direct.gemini_native_turn_detection and direct.openai_native_turn_detection
    assert settings.gemini_vad_silence_ms == 800
    assert settings.openai_vad_mode == 'server_vad'


def test_bedrock_models_defaults_to_gpt_6_1_terra():
    import json
    from pathlib import Path

    models = json.loads(Path("docs/bedrock-models.json").read_text())
    assert next(iter(models)) == "gpt-6.1-terra"
    settings = Settings(database_url="sqlite://", secret_key="test", models=models)
    assert settings.default_model_preset == "gpt-6.1-terra"


def test_default_model_preset_prefers_non_hidden_default():
    models = {
        "hidden-default": {"model": "m0", "hidden": True, "default": True},
        "first": {"model": "m1"},
        "chosen": {"model": "m2", "default": True},
    }
    assert Settings(database_url="sqlite://", secret_key="test", models=models).default_model_preset == "chosen"
    fallback_models = {
        "hidden": {"model": "m0", "hidden": True},
        "visible": {"model": "m1"},
    }
    assert Settings(database_url="sqlite://", secret_key="test", models=fallback_models).default_model_preset == "visible"
    all_hidden = {"hidden": {"model": "m0", "hidden": True}}
    assert Settings(database_url="sqlite://", secret_key="test", models=all_hidden).default_model_preset == "hidden"
