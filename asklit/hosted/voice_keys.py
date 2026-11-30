"""Write-only BYOK storage for voice pilots. Bind ciphertext to its account and provider."""
import base64
import hmac
import json
import os
from dataclasses import dataclass, field
from typing import Literal

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, SecretStr

from .models import Organization, User
from .security import audit, login_session, membership

Provider = Literal["google", "aws", "openai"]
REGIONS = {"us-east-1", "us-west-2", "eu-north-1", "ap-northeast-1"}


class KeyPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    api_key: SecretStr | None = None
    access_key_id: SecretStr | None = None
    secret_access_key: SecretStr | None = None
    session_token: SecretStr | None = None
    region: str | None = None

    def fields_for(self, provider):
        values = {k: (v.get_secret_value() if isinstance(v, SecretStr) else v).strip()
                  for k, v in self if v is not None}
        required = {"access_key_id", "secret_access_key", "region"} if provider == "aws" else {"api_key"}
        allowed = required | ({"session_token"} if provider == "aws" else set())
        if (not required <= values.keys() <= allowed or any(not v or len(v) > 8192 for v in values.values())
                or (provider == "aws" and values["region"] not in REGIONS)):
            raise ValueError("Invalid voice credential")
        return values


@dataclass(frozen=True)
class Billing:
    source: str = "hosted"
    account: str = ""
    provider: str = ""
    ciphertext: str = field(default="", repr=False)

    def aad(self):
        return json.dumps([self.source, self.account, self.provider]).encode()

    def unlock(self, settings):
        if self.source == "hosted":
            return {}
        try:
            data = base64.b64decode(self.ciphertext, validate=True)
            return json.loads(cipher(settings).decrypt(data[:12], data[12:], self.aad()))
        except Exception:
            raise HTTPException(503, "The saved voice credential could not be opened. Replace it in voice key settings.") from None


def cipher(settings):
    if settings.secret_key == "asklit-local-development-secret-only":
        raise HTTPException(503, "Configure a private ASKLIT_SECRET_KEY before saving provider credentials.")
    key = hmac.digest(settings.secret_key.encode(), b"AskLit hosted voice credentials v1", "sha256")
    return AESGCM(key)


def pilot_admin(db, org_id, request, mutation=False):
    session = login_session(db, request, mutation)
    if not db.get(User, session.user_id).platform_admin:
        membership(db, org_id, session.user_id, True)
    org = db.get(Organization, org_id, with_for_update=mutation)
    if not org or org.archived:
        raise HTTPException(404, "Organization not found.")
    return session, org


def voice_key_router(settings, store):
    router = APIRouter(prefix="/api/voice-keys")

    def account(db, scope, request, mutation=False):
        if scope == "me":
            session = login_session(db, request, mutation)
            return session, "creator", db.get(User, session.user_id, with_for_update=mutation)
        session, org = pilot_admin(db, scope, request, mutation)
        return session, "organization", org

    @router.get("/{scope}")
    def status(scope: str, request: Request):
        with store.transaction() as db:
            _, _, owner = account(db, scope, request)
            return {"configured": sorted(owner.voice_keys)}

    def change(scope, provider, request, values):
        with store.transaction() as db:
            session, source, owner = account(db, scope, request, True)
            keys = dict(owner.voice_keys)
            if values is None:
                keys.pop(provider, None)
            else:
                nonce = os.urandom(12)
                aad = Billing(source, owner.id, provider).aad()
                encrypted = cipher(settings).encrypt(nonce, json.dumps(values).encode(), aad)
                keys[provider] = base64.b64encode(nonce + encrypted).decode()
            owner.voice_keys = keys
            if source == "organization":
                audit(db, session.user_id, owner.id, "voice_key.remove" if values is None else "voice_key.set", provider)
            return {"configured": sorted(keys)}

    @router.put("/{scope}/{provider}")
    async def save(scope: str, provider: Provider, request: Request):
        # FastAPI validation errors can echo submitted inputs. Return only a fixed error.
        try:
            values = KeyPayload.model_validate(await request.json()).fields_for(provider)
        except ValueError:
            raise HTTPException(422, "Enter valid credentials for the selected voice provider.") from None
        return change(scope, provider, request, values)

    @router.delete("/{scope}/{provider}")
    def remove(scope: str, provider: Provider, request: Request):
        return change(scope, provider, request, None)

    return router
