"""Strict, data-only bot definitions and request contracts."""

from typing import Annotated, Literal
from pydantic import HttpUrl, TypeAdapter, field_validator, ValidationInfo, BaseModel, ConfigDict, Field, model_validator

from .voice_pilots import Pilot
from asklit.prompt_dates import validate_date_tokens
from .rules import DecisionRule, Key, RULE_LIMIT
from .built_in_checks import BUILT_IN_CHECKS, DEADLINE
from .tool_registry import REGISTRY, RETIRED_TOOLS


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Profile(Strict):
    key: str = Field(default="default", pattern=r"^[a-z0-9-]{1,100}$")
    label: str = Field(default="Default", min_length=1, max_length=200)
    knowledgebase: str = Field(default="default", pattern=r"^[a-z0-9-]{1,100}$")
    prompt: str = Field(
        default="You are a helpful assistant.", min_length=1, max_length=30000
    )
    conversation_starters: list[str] = Field(default_factory=list, max_length=10)
    files_enabled: bool = True
    connected_files: list[str] = Field(default_factory=list, max_length=100)

    @field_validator("prompt")
    @classmethod
    def valid_prompt_dates(cls, prompt):
        return validate_date_tokens(prompt)


class Scenario(Strict):
    input: str = Field(min_length=1, max_length=8000)
    expected: str = Field(default="", max_length=8000)
    description: str = Field(default="", max_length=2000)
    metadata: dict[str, str] = Field(default_factory=dict, max_length=50)


class EvaluationOptions(Strict):
    mode: Literal["single", "matrix"] = "single"
    prompts: list[str] = Field(default_factory=list, max_length=20)
    sources: list[str] = Field(default_factory=list, max_length=20)
    models: list[str] = Field(default_factory=list, max_length=20)
    judge_model: str = Field(default="", max_length=100)
    top_k: int = Field(default=5, ge=1, le=10)


class ScenarioCSV(Strict):
    csv: str = Field(max_length=1_000_000)


class GenerateScenarios(Strict):
    profile: str = Field(max_length=100)
    model: str = Field(max_length=100)
    count: int = Field(default=5, ge=1, le=12)


class SourceDetails(Strict):
    knowledgebase: str = Field(pattern=r"^[a-z0-9-]{1,100}$")
    filename: str = Field(min_length=1, max_length=255)
    title: str = Field(default="", max_length=300)
    url: str = Field(default="", max_length=2000)

    @field_validator("url")
    @classmethod
    def resource_url(cls, value):
        if not value:
            return ""
        return str(TypeAdapter(HttpUrl).validate_python(value))


class TopicReading(Strict):
    label: str = Field(min_length=1, max_length=300)
    url: HttpUrl


class TopicDetails(Strict):
    question: str = Field(default="", max_length=8000)
    participant_instructions: str = Field(default="", max_length=30000)

    @model_validator(mode="before")
    @classmethod
    def migrate_reading_links(cls, value):
        # Workspaces/drafts from the original draft UI used a separate list.
        # Preserve it once in the editable participant instructions instead.
        if not isinstance(value, dict) or "readings" not in value:
            return value
        value = value.copy()
        readings = TypeAdapter(Annotated[list[TopicReading], Field(max_length=30)]).validate_python(value.pop("readings"))
        if readings:
            from asklit.participant_instructions import reading_links_markdown
            links = reading_links_markdown([r.model_dump(mode="json") for r in readings])
            value["participant_instructions"] = "\n\n".join(
                x for x in (value.get("participant_instructions", ""), links) if x)
        return value


class TranscriptExport(Strict):
    student_name: str = Field(default="", max_length=200)


class BotConfig(Strict):
    # Opt-in independent, recoverable text-only conversations per topic; PDF export is universal.
    transcript_download_enabled: bool = False
    # General, optional advisory participant feedback for text chats.
    participant_feedback_rubric: str = Field(default="", max_length=8000)
    topic_details: dict[str, TopicDetails] = Field(default_factory=dict, max_length=20)
    # Unset on older drafts, where adding a tool or rule enabled it.
    tools_enabled: bool | None = None
    rules_enabled: bool | None = None
    rules: list[DecisionRule] = Field(default_factory=list, max_length=RULE_LIMIT)
    registered_tools: list[str] = Field(default_factory=list, max_length=8)
    built_in_checks: list[Literal["federal_poverty_guideline", "fictional_two_year_deadline"]] = Field(default_factory=list, max_length=2)

    source_details: list[SourceDetails] = Field(default_factory=list, max_length=100)
    show_citations: bool = True
    # Instructor-controlled voice. Participants cannot change these.
    voice_mode: Literal["browser", "stt-llm-tts", "voice-to-voice"] | None = None
    voice_funding: Literal["default", "organization", "creator"] = "default"
    voice_model: Pilot | None = None
    voice_extended_thinking: bool = False
    voice_enabled: bool = True  # master switch; free browser voice needs no opt-in, and nobody is required to use it
    voice_listen: Literal["browser", "service"] = "browser"
    voice_speak: Literal["browser", "service"] = "browser"
    voice_persona: Literal["neutral", "feminine", "masculine"] = "neutral"
    # Which paid provider serves this AskLit; "default" follows the operator's configuration.
    voice_listen_provider: Literal["default", "openai", "aws"] = "default"
    voice_speak_provider: Literal["default", "openai", "aws"] = "default"
    student_instructions: str = Field(default="", max_length=30000)
    uploads_enabled: bool = False
    upload_prompt: str = Field(default="", max_length=4000)
    title: str = Field(default="My AskLit", min_length=1, max_length=200)
    description: str = Field(default="", max_length=500)
    welcome: str = Field(default="How can I help you?", max_length=2000)
    model_preset: str = Field(default="default", max_length=100)
    profiles: list[Profile] = Field(
        default_factory=lambda: [Profile()], min_length=1, max_length=20
    )
    default_profile: str = Field(default="", max_length=100)
    multiple_prompts: bool = False
    visible_profiles: list[str] = Field(default_factory=list, max_length=20)
    scenarios: list[Scenario] = Field(default_factory=list, max_length=120)
    evaluation: EvaluationOptions = Field(default_factory=EvaluationOptions)
    rubrics: list[str] = Field(default_factory=list, max_length=10)
    footer: str = Field(default="Made with AskLit", max_length=1000)
    top_k: int = Field(default=3, ge=1, le=10)

    @model_validator(mode="before")
    @classmethod
    def discard_obsolete_upload_setting(cls, value):
        # Earlier Studio drafts included this flag even with no tools selected.
        if isinstance(value, dict) and "snap_paystub_suggestions" in value:
            value = value.copy()
            del value["snap_paystub_suggestions"]
        return value

    @field_validator("built_in_checks")
    @classmethod
    def drop_retired_example(cls, keys):
        return [key for key in keys if key != DEADLINE]

    @field_validator("registered_tools")
    @classmethod
    def drop_retired_tools(cls, keys):
        return [key for key in keys if key not in RETIRED_TOOLS]

    @model_validator(mode="after")
    def apply_voice_mode(self):
        if len({rule.key for rule in self.rules}) != len(self.rules):
            raise ValueError("Rule keys must be unique.")
        if len(set(self.built_in_checks)) != len(self.built_in_checks):
            raise ValueError("Built-in checks must be unique.")
        if len(set(self.registered_tools)) != len(self.registered_tools) or any(key not in REGISTRY for key in self.registered_tools):
            raise ValueError("Choose unique IDs from the deployment tool registry.")
        if any(rule.key in BUILT_IN_CHECKS or rule.key in REGISTRY for rule in self.rules):
            raise ValueError("This rule ID is reserved for a built-in check.")
        if self.transcript_download_enabled:
            # The opt-in independent topic recovery supports text chats only.
            # Keep tool and rule drafts saved but inactive.
            self.tools_enabled = self.rules_enabled = self.uploads_enabled = False
            self.voice_enabled = False
            self.voice_mode = "browser"
            self.voice_model = None
        active_rules = self.rules_enabled is not False and self.rules
        active_tools = self.tools_enabled is not False and (self.built_in_checks or self.registered_tools)
        if (active_rules or active_tools) and self.voice_enabled and self.voice_model and self.voice_mode in (None, "voice-to-voice"):
            raise ValueError("Choose text chat or transcribed voice to use decision rules.")
        if self.voice_mode is None:
            return self  # Older drafts may have independent listen and speak settings.
        live = self.voice_mode == "voice-to-voice"
        if live and self.voice_enabled and not self.voice_model:
            raise ValueError("Select a voice model for voice-to-voice mode.")
        if not live:
            self.voice_model = None
            self.voice_funding = "default"
        if self.voice_model != "gemini-3.8-live":
            self.voice_extended_thinking = False
        self.voice_listen = self.voice_speak = "service" if self.voice_mode == "stt-llm-tts" else "browser"
        return self


class SaveBot(Strict):
    instructor_notes: str | None = Field(default=None, max_length=30000)
    instructor_shared: bool | None = None
    instructor_password: str | None = Field(default=None, min_length=12, max_length=200)
    version: int = Field(ge=1)
    config: BotConfig


class NewBot(Strict):
    org_id: str
    title: str = Field(min_length=1, max_length=200)


class Name(Strict):
    name: str = Field(min_length=1, max_length=200)


class Invite(Strict):
    role: Literal["member", "admin"] = "member"


class Role(Strict):
    role: Literal["member", "admin", "owner"]


class Version(Strict):
    version: int = Field(ge=1)


class StartChat(Strict):
    profile: str = Field(default="", max_length=100)
    access_token: str = Field(default="", max_length=200)


class AccessRequest(Strict):
    password: str = Field(default="", max_length=200)


class GallerySettings(Strict):
    name: str | None = Field(default=None, min_length=1, max_length=200, pattern=r'\S')
    slug: str = Field(
        min_length=2, max_length=80, pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)*$"
    )
    gallery_enabled: bool = False


class OrganizationSharing(GallerySettings):
    accepts_requests: bool = False
    paid_voice_enabled: bool = False
    paid_voice_daily_calls: int = Field(default=100, ge=1, le=5000)
    allowed_domains: list[str] = Field(default_factory=list, max_length=50)
    microsoft_tenants: list[str] = Field(default_factory=list, max_length=50)


class BotSharing(Strict):
    slug: str = Field(
        min_length=2, max_length=80, pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)*$"
    )
    access_mode: Literal["public", "unlisted", "password", "organization"]


class NewPassword(Strict):
    label: str = Field(min_length=1, max_length=100)
    password: str = Field(min_length=4, max_length=200)


class PasswordState(Strict):
    enabled: bool


class VoicePilotPolicy(Strict):
    disabled_voice_pilots: set[Pilot]
    organization_voice_billing: bool = False


class TurnInput(Strict):
    paused_rule: Key | None = None
    voice: bool = False
    message: str = Field(default="", max_length=8000)
    voice_input: str | None = Field(default=None, min_length=1, max_length=1_400_000, repr=False)

    @model_validator(mode="after")
    def validate_input(self, info: ValidationInfo):
        if self.voice_input is not None:
            if self.message or not self.voice:
                raise ValueError("Send either a recording or a text message.")
            from .voice_pilots import recording_pcm
            recording_pcm(self.voice_input)
        elif self.voice:
            if not (info.context or {}).get("microphone"):
                raise ValueError("Voice-to-voice requires microphone audio.")
        elif not self.message:
            raise ValueError("A message or recording is required.")
        return self


class ContextField(Strict):
    label: str = Field(max_length=240)
    type: str = Field(default="", max_length=64)
    choices: list[Annotated[str, Field(max_length=120)]] = Field(default_factory=list, max_length=20)


class ChatContext(Strict):
    interview: str = Field(default="", max_length=256)
    question_id: str = Field(default="", max_length=256)
    question: str = Field(default="", max_length=1500)
    subquestion: str = Field(default="", max_length=3000)
    language: str = Field(default="", max_length=50)
    jurisdiction: str = Field(default="", max_length=120)
    guidance: str = Field(default="", max_length=1500)
    fields: list[ContextField] = Field(default_factory=list, max_length=20)
    answers: dict[
        Annotated[str, Field(max_length=120)], Annotated[str, Field(max_length=500)]
    ] = Field(default_factory=dict, max_length=30)

    @model_validator(mode="after")
    def check_size(self):
        if len(self.model_dump_json()) > 12000:
            raise ValueError("Context exceeds 12000 characters.")
        return self


class Message(TurnInput):
    context: ChatContext | None = Field(default=None, repr=False)
    request_id: str = Field(pattern=r"^[a-zA-Z0-9_-]{1,100}$")


class PreviewAttachment(Strict):
    filename: str = Field(min_length=1, max_length=180)
    text: str = Field(min_length=1, max_length=30000)


class Preview(TurnInput):
    attachments: list[PreviewAttachment] = Field(default_factory=list, max_length=3)
    profile: str = "default"
    history: list[dict] = Field(default_factory=list, max_length=24)


class ImportWorkspace(Strict):
    version: int = Field(ge=1)
    yaml: str = Field(max_length=1_000_000)


class Transfer(Strict):
    owner_id: str


class AcceptInvite(Strict):
    token: str = Field(min_length=20, max_length=200)


class RenameKnowledgebase(Version):
    old_name: str = Field(pattern=r"^[a-z0-9-]{1,100}$")
    new_name: str = Field(pattern=r"^[a-z0-9-]{1,100}$")


class SpeechRequest(Strict):
    request_id: str = Field(default="", max_length=100)
    text: str = Field(default="", max_length=4000)
