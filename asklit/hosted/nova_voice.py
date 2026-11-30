"""One cross-modal Nova Sonic turn over a Bedrock bidirectional stream."""
import asyncio
import base64
import json
from uuid import uuid4
from contextlib import suppress

from .voice_pilots import MAX_TOKENS, NOVA_RATES, SEARCH, SEARCH_DESCRIPTION, SEARCH_PARAMETERS, SpokenReply, measured


async def nova_turn(settings, model, messages, persona, key, recording=None):
    import boto3
    from aws_sdk_bedrock_runtime.client import BedrockRuntimeClient
    from aws_sdk_bedrock_runtime.config import Config
    from aws_sdk_bedrock_runtime.models import (
        BidirectionalInputPayloadPart, InvokeModelWithBidirectionalStreamInputChunk,
        InvokeModelWithBidirectionalStreamOperationInput, InvokeModelWithBidirectionalStreamOutputChunk,
    )
    from smithy_aws_core.identity.static import StaticCredentialsResolver
    from smithy_core.retries import SimpleRetryStrategy

    if key:
        access_key, secret, token = key["access_key_id"], key["secret_access_key"], key.get("session_token")
        region = key["region"]
    else:
        credentials = boto3.Session().get_credentials().get_frozen_credentials()
        access_key, secret, token = credentials.access_key, credentials.secret_key, credentials.token
        region = settings.speech_region
    client = BedrockRuntimeClient(config=Config(
        retry_strategy=SimpleRetryStrategy(max_attempts=1),
        region=region, endpoint_uri=f"https://bedrock-runtime.{region}.amazonaws.com",
        aws_credentials_identity_resolver=StaticCredentialsResolver(), aws_access_key_id=access_key,
        aws_secret_access_key=secret, aws_session_token=token))
    stream = await client.invoke_model_with_bidirectional_stream(InvokeModelWithBidirectionalStreamOperationInput(model_id=model))
    prompt = {"promptName": uuid4().hex}
    microphone = {**prompt, "contentName": uuid4().hex}
    pcm = {"mediaType": "audio/lpcm", "sampleSizeBits": 16, "channelCount": 1, "encoding": "base64", "audioType": "SPEECH"}

    async def send(name, data):
        payload = json.dumps({"event": {name: data}}).encode()
        await stream.input_stream.send(InvokeModelWithBidirectionalStreamInputChunk(value=BidirectionalInputPayloadPart(bytes_=payload)))

    async def text_block(message, interactive):
        block = {**prompt, "contentName": uuid4().hex}
        await send("contentStart", {**block, "type": "TEXT", "role": message["role"].upper(),
                   "interactive": interactive, "textInputConfiguration": {"mediaType": "text/plain"}})
        await send("textInput", {**block, "content": message["content"]})
        await send("contentEnd", block)

    async def keep_audio_open():
        # Cross-modal interactive text requires a continuously clocked audio stream.
        if recording:
            for pos in range(0, len(recording.pcm), 1024):
                chunk = base64.b64encode(recording.pcm[pos:pos + 1024]).decode()
                await send("audioInput", {**microphone, "content": chunk})
                await asyncio.sleep(0.032)
        silence = base64.b64encode(bytes(1024)).decode("ascii")
        while True:
            await send("audioInput", {**microphone, "content": silence})
            await asyncio.sleep(0.032)

    reply = SpokenReply()
    heartbeat = None
    try:
        await send("sessionStart", {"inferenceConfiguration": {"maxTokens": MAX_TOKENS, "temperature": 0.7, "topP": 0.9}})
        prompt_config = {**prompt, "textOutputConfiguration": {"mediaType": "text/plain"},
                   "audioOutputConfiguration": {**pcm, "sampleRateHertz": 24000,
                                                "voiceId": "tiffany" if persona == "feminine" else "matthew"}}
        if recording and recording.has_documents:
            spec = {"name": SEARCH, "description": SEARCH_DESCRIPTION, "inputSchema": {"json": json.dumps(SEARCH_PARAMETERS)}}
            prompt_config.update(toolConfiguration={"tools": [{"toolSpec": spec}]}, toolUseOutputConfiguration={"mediaType": "application/json"})
        await send("promptStart", prompt_config)
        for message in messages[:-1]:
            await text_block(message, False)
        await send("contentStart", {**microphone, "type": "AUDIO", "role": "USER", "interactive": True,
                                    "audioInputConfiguration": {**pcm, "sampleRateHertz": 16000}})
        if not recording:
            await text_block(messages[-1], True)
        heartbeat = asyncio.create_task(keep_audio_open())
        _, output = await stream.await_output()
        final_text = set()
        user_text = set()
        tool = None
        audio_finished = transcript_finished = False
        while True:
            part = await output.receive()
            if not isinstance(part, InvokeModelWithBidirectionalStreamOutputChunk):
                raise ValueError("Bedrock stream ended: " + type(part).__name__)
            event = json.loads(part.value.bytes_)["event"]
            if start := event.get("contentStart"):
                stage = json.loads(start.get("additionalModelFields") or "{}").get("generationStage")
                if start["role"] == "USER" and start["type"] == "TEXT":
                    user_text.add(start["contentId"])
                if start["role"] == "ASSISTANT" and start["type"] == "TEXT" and stage == "FINAL":
                    final_text.add(start["contentId"])
            if "audioOutput" in event:
                reply.audio(event["audioOutput"]["content"])
            if (text := event.get("textOutput")) and text["contentId"] in final_text:
                reply.text(text["content"] + " ")
            if recording and text and text["contentId"] in user_text:
                recording.question = (recording.question + " " + text["content"]).strip()[:8000]
            if "toolUse" in event:
                tool = event["toolUse"]
            if tool and event.get("contentEnd", {}).get("type") == "TOOL":
                refs = recording.search(tool["toolName"], json.loads(tool["content"]))
                block = {**prompt, "contentName": uuid4().hex}
                await send("contentStart", {**block, "interactive": False, "type": "TOOL", "role": "TOOL",
                           "toolResultInputConfiguration": {"toolUseId": tool["toolUseId"], "type": "TEXT",
                                                           "textInputConfiguration": {"mediaType": "text/plain"}}})
                await send("toolResult", {**block, "content": json.dumps({"references": refs})})
                await send("contentEnd", block)
                tool = None
            if counts := event.get("usageEvent", {}).get("details", {}).get("total"):
                inp, out = counts["input"], counts["output"]
                reply.usage = measured(NOVA_RATES[region], inp.get("textTokens"), inp.get("speechTokens"),
                                       out.get("textTokens"), out.get("speechTokens"))
            # A live session can stay open for another user turn after both outputs end.
            end = event.get("contentEnd", {})
            if end.get("stopReason") == "END_TURN":
                if end.get("type") == "AUDIO":
                    audio_finished = True
                elif end.get("contentId") in final_text:
                    transcript_finished = True
            if ("completionEnd" in event or (audio_finished and transcript_finished)) and reply.pcm and reply.transcript:
                return reply.result()
    finally:
        if heartbeat:
            heartbeat.cancel()
            await asyncio.gather(heartbeat, return_exceptions=True)
        with suppress(Exception):
            async with asyncio.timeout(2):
                await send("contentEnd", microphone)
                await send("promptEnd", prompt)
                await send("sessionEnd", {})
        with suppress(Exception):
            await asyncio.wait_for(stream.close(), 2)
