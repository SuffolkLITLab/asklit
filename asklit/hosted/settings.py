"""Operator-owned settings. Browser input never selects credentials or endpoints."""

import json
import math
import os
import re
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from pathlib import Path
from urllib.parse import urlparse
from uuid import UUID

from .tool_registry import REGISTRY, read_grants


@dataclass
class Settings:
    database_url: str = field(repr=False)
    secret_key: str = field(repr=False)
    tool_request_email: str = "litlab@suffolk.edu"
    org_tool_grants: dict[str, frozenset[str]] = field(default_factory=dict, repr=False)
    org_feel_publishers: dict[str, frozenset[str]] = field(default_factory=dict, repr=False)
    speech_base_url: str = "https://api.openai.com/v1"
    speech_api_key: str = field(default="", repr=False)
    gemini_api_key: str = field(default="", repr=False)
    gemini_native_turn_detection: bool = True
    gemini_vad_silence_ms: int = 800
    openai_native_turn_detection: bool = True
    openai_vad_mode: str = "server_vad"
    openai_realtime_key: str = field(default="", repr=False)
    speech_key_header: str = "Authorization"
    speech_stt_model: str = ""
    speech_tts_model: str = ""
    speech_voice: str = "alloy"
    speech_daily_calls: int = 1000
    daily_voice_budget_usd: float | None = None
    speech_provider: str = "compatible"  # default for both directions: "compatible" (HTTP /audio/*) or "aws" (Polly + Transcribe)
    speech_stt_provider: str = ""  # per-direction overrides; empty inherits speech_provider
    speech_tts_provider: str = ""
    speech_aws_voice: str = "Joanna"
    # Instructor "voice persona" choices; neutral uses the voices above. Override for non-OpenAI providers.
    speech_voice_feminine: str = "nova"
    speech_voice_masculine: str = "echo"
    speech_aws_voice_feminine: str = "Joanna"
    speech_aws_voice_masculine: str = "Matthew"
    # OpenAI-compatible list prices, deliberately conservative: gpt-4o-mini-tts is roughly $17 per million
    # characters of speech and tts-1-hd $30; gpt-4o-mini-transcribe is $0.003/min, whisper-1/gpt-4o-transcribe $0.006.
    speech_compat_tts_usd_per_million_chars: float = 30.0
    speech_compat_stt_usd_per_minute: float = 0.006
    speech_region: str = "us-east-1"
    speech_language: str = "en-US"
    speech_aws_engine: str = "neural"
    # AWS list prices (us-east-1): Polly neural per 1M characters; Transcribe streaming per minute.
    speech_tts_usd_per_million_chars: float = 16.0
    speech_stt_usd_per_minute: float = 0.024
    trust_fly_proxy: bool = False
    require_author_approval: bool = False
    open_registration_until: str = ""
    dev_mode: bool = False
    dev_username: str = "dev@asklit.local"
    dev_password: str = field(default="asklit", repr=False)
    base_url: str = "http://localhost:8000"
    storage: Path = Path("hosted-data")
    origins: list[str] = field(default_factory=lambda: ["http://localhost:3000"])
    models: dict = field(default_factory=dict)
    google_client_id: str = ""
    google_client_secret: str = field(default="", repr=False)
    microsoft_client_id: str = ""
    microsoft_client_secret: str = field(default="", repr=False)
    # Tenant-independent Entra discovery supports school/work accounts.
    microsoft_tenant: str = "organizations"
    embedding_model: str = "all-MiniLM-L6-v2"
    evaluation_max_calls: int = 240
    monthly_ai_budget_usd: float | None = None
    daily_calls: int = 500
    global_daily_calls: int = 5000
    public_daily_calls: int = 5000
    max_upload_bytes: int = 10 * 1024 * 1024
    retention_days: int = 7
    job_timeout_seconds: int = 1800
    storage_backend: str = "filesystem"
    supabase_url: str = ""
    supabase_bucket: str = "asklit-private"
    supabase_service_role_key: str = field(default="", repr=False)

    def __post_init__(self):
        import math
        if not re.fullmatch(r"[A-Za-z0-9._+-]+@[A-Za-z0-9.-]+[.][A-Za-z]{2,}", self.tool_request_email):
            raise ValueError("Set ASKLIT_TOOL_REQUEST_EMAIL to a contact email address.")
        if self.openai_vad_mode not in ("server_vad", "semantic_vad"):
            raise ValueError("OpenAI VAD mode must be server_vad or semantic_vad.")
        if type(self.gemini_vad_silence_ms) is not int or not 100 <= self.gemini_vad_silence_ms <= 3000:
            raise ValueError("Gemini VAD silence must be 100–3000 milliseconds.")
        if self.open_registration_until:
            try:
                if date.fromisoformat(self.open_registration_until).isoformat() != self.open_registration_until:raise ValueError()
            except ValueError:
                raise ValueError("ASKLIT_OPEN_REGISTRATION_UNTIL must be a date in YYYY-MM-DD format.") from None
        if self.monthly_ai_budget_usd is not None and (not math.isfinite(self.monthly_ai_budget_usd) or self.monthly_ai_budget_usd <= 0):
            raise ValueError("Monthly AI budget must be a finite positive USD amount.")
        speech_url = urlparse(self.speech_base_url)
        if (not speech_url.hostname or speech_url.username or speech_url.password
            or speech_url.query or speech_url.fragment
            or (speech_url.scheme != "https" and not (
                speech_url.scheme == "http" and speech_url.hostname in {"localhost", "127.0.0.1", "::1"}))):
            raise ValueError("Speech endpoint must use HTTPS, or HTTP on loopback, without credentials or a query.")
        if self.speech_key_header not in {"Authorization", "api-key", "Ocp-Apim-Subscription-Key"}:
            raise ValueError("Unsupported speech API key header.")
        for provider in (self.speech_provider, self.speech_stt_provider or self.speech_provider,
                         self.speech_tts_provider or self.speech_provider):
            if provider not in {"compatible", "aws"}:
                raise ValueError("Speech provider must be compatible or aws.")
        if self.speech_aws_engine not in {"standard", "neural"}:
            raise ValueError("Polly engine must be standard or neural.")
        if not all(math.isfinite(r) and r > 0 for r in (self.speech_tts_usd_per_million_chars, self.speech_stt_usd_per_minute,
                                           self.speech_compat_tts_usd_per_million_chars, self.speech_compat_stt_usd_per_minute)):
            raise ValueError("Speech rates must be positive.")
        if self.daily_voice_budget_usd is not None and (not math.isfinite(self.daily_voice_budget_usd) or self.daily_voice_budget_usd <= 0):
            raise ValueError("Daily voice budget must be a finite positive USD amount.")
        if self.speech_daily_calls < 1:
            raise ValueError("Speech allowance must be positive.")
        if self.dev_mode:
            if urlparse(self.base_url).hostname not in {
                "localhost",
                "127.0.0.1",
                "::1",
            }:
                raise ValueError("ASKLIT_DEV_MODE requires a loopback ASKLIT_BASE_URL.")
            if not self.dev_username or not self.dev_password:
                raise ValueError("Local development credentials cannot be empty.")
        if self.storage_backend not in {"filesystem", "supabase"}:
            raise ValueError("ASKLIT_STORAGE_BACKEND must be filesystem or supabase.")
        if self.storage_backend == "supabase" and (
            not self.supabase_url or not self.supabase_service_role_key
        ):
            raise ValueError(
                "Supabase storage requires SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY."
            )
        if self.storage_backend == "supabase":
            endpoint = urlparse(self.supabase_url)
            local_http = endpoint.scheme == "http" and endpoint.hostname in {
                "localhost",
                "127.0.0.1",
                "::1",
            }
            if (
                not endpoint.hostname
                or (endpoint.scheme != "https" and not local_http)
                or endpoint.username
                or endpoint.password
                or endpoint.query
                or endpoint.fragment
                or endpoint.path not in {"", "/"}
            ):
                raise ValueError(
                    "SUPABASE_URL must use HTTPS (HTTP is allowed only on loopback)."
                )
        if self.microsoft_tenant != "organizations":
            try:
                valid_tenant = (
                    str(UUID(self.microsoft_tenant)) == self.microsoft_tenant.lower()
                )
            except ValueError:
                valid_tenant = False
            if not valid_tenant:
                raise ValueError(
                    "MICROSOFT_TENANT must be 'organizations' or a tenant UUID."
                )
        if (
            min(
                self.evaluation_max_calls,
                self.daily_calls,
                self.global_daily_calls,
                self.public_daily_calls,
                self.retention_days,
                self.job_timeout_seconds,
            )
            < 1
        ):
            raise ValueError(
                "Hosted quotas, retention, and job timeouts must be positive."
            )
        for preset in self.models.values():
            if not isinstance(preset, dict) or not isinstance(preset.get("model"), str):
                raise ValueError("Each hosted model preset must name a model.")
            if not isinstance(preset.get("structured_outputs", False), bool):
                raise ValueError("structured_outputs must be true or false.")
            limit = preset.get("rule_max_tokens", 4000)
            if type(limit) is not int or not 1 <= limit <= 4000:
                raise ValueError("rule_max_tokens must be an integer from 1 to 4000.")
            if self.monthly_ai_budget_usd is not None:
                rates = [preset.get("input_usd_per_million"), preset.get("output_usd_per_million")]
                rates += [preset[key] for key in ("budget_input_usd_per_million", "budget_output_usd_per_million") if key in preset]
                if any(not isinstance(x, (int, float)) or not math.isfinite(x) or x <= 0 for x in rates):
                    raise ValueError("AI budget requires positive finite input/output rates for every model preset.")
            if preset.get("base_url"):
                endpoint = urlparse(preset["base_url"])
                if (
                    endpoint.scheme not in {"http", "https"}
                    or not endpoint.netloc
                    or endpoint.username
                    or endpoint.password
                    or endpoint.query
                    or endpoint.fragment
                ):
                    raise ValueError(
                        "Model endpoints must be HTTP(S) URLs without embedded credentials, query strings, or fragments."
                    )

    @property
    def approval_required(self):
        """Re-evaluated per request/call; expiry does not require a restart."""
        return self.require_author_approval and not (
            self.open_registration_until and datetime.now(timezone.utc).date() < date.fromisoformat(self.open_registration_until)
        )

    @property
    def secure(self):
        return self.base_url.startswith("https://")

    @property
    def _visible_terra(self):
        terra = "gpt-6.1-terra"
        if terra in self.models and not self.models[terra].get("hidden"):
            return terra
        return None

    @property
    def rule_model_preset(self):
        return self._visible_terra or self.default_model_preset

    @property
    def default_model_preset(self):
        for key, preset in self.models.items():
            if preset.get("default") and not preset.get("hidden", False):
                return key
        if terra := self._visible_terra:
            return terra
        for key, preset in self.models.items():
            if not preset.get("hidden", False):
                return key
        return next(iter(self.models))

    @classmethod
    def from_env(cls):
        from dotenv import load_dotenv

        load_dotenv(".env.hosted", override=False)
        dev_mode = os.getenv("ASKLIT_DEV_MODE", "false").lower() in {"1", "true", "yes"}
        secret = os.environ.get(
            "ASKLIT_SECRET_KEY",
            "asklit-local-development-secret-only" if dev_mode else "",
        )
        if len(secret) < 32 or secret.startswith("replace-"):
            raise RuntimeError(
                "Set ASKLIT_SECRET_KEY to a random secret of at least 32 characters."
            )
        database = os.environ.get(
            "ASKLIT_DATABASE_URL",
            "sqlite:///hosted-data/hosted.sqlite3" if dev_mode else "",
        )
        if not (
            database.startswith("postgresql+psycopg://")
            or (dev_mode and database.startswith("sqlite:///"))
        ):
            raise RuntimeError(
                "Set ASKLIT_DATABASE_URL to a postgresql+psycopg:// URL, or enable ASKLIT_DEV_MODE for SQLite."
            )
        models = json.loads(os.environ.get("ASKLIT_MODELS_JSON", "{}"))
        if not models:
            models = {
                "default": {
                    "provider": "openai",
                    "model": "gpt-4.1-nano" if dev_mode else "gpt-5.4-mini",
                    "api_key_env": "OPENAI_API_KEY",
                }
            }
        return cls(
            database_url=database,
            tool_request_email=os.getenv("ASKLIT_TOOL_REQUEST_EMAIL", "").strip() or "litlab@suffolk.edu",
            org_tool_grants=read_grants(os.getenv("ASKLIT_ORG_TOOL_GRANTS", "{}"), "ASKLIT_ORG_TOOL_GRANTS", REGISTRY),
            org_feel_publishers=read_grants(os.getenv("ASKLIT_ORG_FEEL_PUBLISHERS", "{}"), "ASKLIT_ORG_FEEL_PUBLISHERS"),
            monthly_ai_budget_usd=float(os.environ["ASKLIT_MONTHLY_AI_BUDGET_USD"]) if os.getenv("ASKLIT_MONTHLY_AI_BUDGET_USD") else None,
            speech_base_url=os.getenv("ASKLIT_SPEECH_BASE_URL", "https://api.openai.com/v1").rstrip("/"),
            speech_api_key=os.getenv("ASKLIT_SPEECH_API_KEY", ""),
            gemini_api_key=os.getenv("GEMINI_API_KEY", ""),
            gemini_native_turn_detection=os.getenv("ASKLIT_GEMINI_NATIVE_TURN_DETECTION", "true").lower() == "true",
            gemini_vad_silence_ms=int(os.getenv("ASKLIT_GEMINI_VAD_SILENCE_MS", "800")),
            openai_native_turn_detection=os.getenv("ASKLIT_OPENAI_NATIVE_TURN_DETECTION", "true").lower() == "true",
            openai_vad_mode=os.getenv("ASKLIT_OPENAI_VAD_MODE", "server_vad"),
            openai_realtime_key=os.getenv("OPENAI_API_KEY", ""),
            speech_key_header=os.getenv("ASKLIT_SPEECH_KEY_HEADER", "Authorization"),
            speech_stt_model=os.getenv("ASKLIT_SPEECH_STT_MODEL", ""),
            speech_tts_model=os.getenv("ASKLIT_SPEECH_TTS_MODEL", ""),
            speech_voice=os.getenv("ASKLIT_SPEECH_VOICE", "alloy"),
            speech_aws_voice=os.getenv("ASKLIT_SPEECH_AWS_VOICE", "Joanna"),
            speech_voice_feminine=os.getenv("ASKLIT_SPEECH_VOICE_FEMININE", "nova"),
            speech_voice_masculine=os.getenv("ASKLIT_SPEECH_VOICE_MASCULINE", "echo"),
            speech_aws_voice_feminine=os.getenv("ASKLIT_SPEECH_AWS_VOICE_FEMININE", "Joanna"),
            speech_aws_voice_masculine=os.getenv("ASKLIT_SPEECH_AWS_VOICE_MASCULINE", "Matthew"),
            speech_stt_provider=os.getenv("ASKLIT_SPEECH_STT_PROVIDER", "").strip().lower(),
            speech_tts_provider=os.getenv("ASKLIT_SPEECH_TTS_PROVIDER", "").strip().lower(),
            speech_compat_tts_usd_per_million_chars=float(os.getenv("ASKLIT_SPEECH_COMPAT_TTS_USD_PER_MILLION_CHARS", "30.0")),
            speech_compat_stt_usd_per_minute=float(os.getenv("ASKLIT_SPEECH_COMPAT_STT_USD_PER_MINUTE", "0.006")),
            daily_voice_budget_usd=float(os.environ["ASKLIT_DAILY_VOICE_BUDGET_USD"]) if os.getenv("ASKLIT_DAILY_VOICE_BUDGET_USD") else None,
            speech_daily_calls=int(os.getenv("ASKLIT_SPEECH_DAILY_CALLS", "1000")),
            speech_provider=os.getenv("ASKLIT_SPEECH_PROVIDER", "compatible").strip().lower(),
            speech_region=os.getenv("ASKLIT_SPEECH_REGION", "us-east-1").strip(),
            speech_language=os.getenv("ASKLIT_SPEECH_LANGUAGE", "en-US").strip(),
            speech_aws_engine=os.getenv("ASKLIT_SPEECH_AWS_ENGINE", "neural").strip().lower(),
            speech_tts_usd_per_million_chars=float(os.getenv("ASKLIT_SPEECH_TTS_USD_PER_MILLION_CHARS", "16.0")),
            speech_stt_usd_per_minute=float(os.getenv("ASKLIT_SPEECH_STT_USD_PER_MINUTE", "0.024")),
            dev_mode=dev_mode,
            trust_fly_proxy=os.getenv("ASKLIT_TRUST_FLY_PROXY", "false").lower() == "true",
            open_registration_until=os.getenv("ASKLIT_OPEN_REGISTRATION_UNTIL", "").strip(),
            require_author_approval=os.getenv("ASKLIT_REQUIRE_AUTHOR_APPROVAL", "false" if dev_mode else "true").lower() == "true",
            dev_username=os.getenv("ASKLIT_DEV_USERNAME", "dev@asklit.local"),
            dev_password=os.getenv("ASKLIT_DEV_PASSWORD", "asklit"),
            secret_key=secret,
            base_url=os.getenv("ASKLIT_BASE_URL", "http://localhost:8000").rstrip("/"),
            storage=Path(os.getenv("ASKLIT_STORAGE", "hosted-data")).resolve(),
            origins=[
                s.strip()
                for s in os.getenv(
                    "ASKLIT_CORS_ORIGINS", "http://localhost:3000"
                ).split(",")
                if s.strip()
            ],
            models=models,
            google_client_id=os.getenv("GOOGLE_CLIENT_ID", ""),
            google_client_secret=os.getenv("GOOGLE_CLIENT_SECRET", ""),
            microsoft_client_id=os.getenv("MICROSOFT_CLIENT_ID", ""),
            microsoft_client_secret=os.getenv("MICROSOFT_CLIENT_SECRET", ""),
            microsoft_tenant=os.getenv("MICROSOFT_TENANT", "organizations"),
            embedding_model=os.getenv("ASKLIT_EMBEDDING_MODEL", "all-MiniLM-L6-v2"),
            evaluation_max_calls=int(os.getenv("ASKLIT_EVALUATION_MAX_CALLS", "240")),
            daily_calls=int(os.getenv("ASKLIT_DAILY_CALLS", "500")),
            global_daily_calls=int(os.getenv("ASKLIT_GLOBAL_DAILY_CALLS", "5000")),
            public_daily_calls=int(os.getenv("ASKLIT_PUBLIC_DAILY_CALLS", "5000")),
            retention_days=int(os.getenv("ASKLIT_RETENTION_DAYS", "7")),
            job_timeout_seconds=int(os.getenv("ASKLIT_JOB_TIMEOUT_SECONDS", "1800")),
            storage_backend=os.getenv("ASKLIT_STORAGE_BACKEND", "filesystem"),
            supabase_url=os.getenv("SUPABASE_URL", "").rstrip("/"),
            supabase_bucket=os.getenv("SUPABASE_STORAGE_BUCKET", "asklit-private"),
            supabase_service_role_key=os.getenv("SUPABASE_SERVICE_ROLE_KEY", ""),
        )
