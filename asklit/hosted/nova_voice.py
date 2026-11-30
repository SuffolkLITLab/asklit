"""One cross-modal Nova Sonic turn over a Bedrock bidirectional stream."""
import asyncio
import base64
import json
from contextlib import suppress
from uuid import uuid4

from fastapi import HTTPException

from .voice_pilots import MAX_TOKENS, NOVA_RATES, SEARCH, SpokenReply, measured


FIRST_AUDIO_TIMEOUT = 15


async def nova_turn(settings, model, messages, persona, key, recording=None):
    if not recording or not recording.has_documents or recording.references is not None:
        return await _nova_session(settings, model, messages, persona, key, recording)

    # Separate the transcript pass from the grounded answer. Bedrock can send late
    # audio and transcript fragments for an interrupted turn on the same stream.
    capture = [{"role": "system", "content": "Acknowledge the speaker with only the word Okay."},
               {"role": "user", "content": ""}]
    first = await _nova_session(settings, model, capture, persona, key, recording, transcript_only=True)
    refs = await recording.search(SEARCH, {"question": recording.question})
    instructions = messages[0]["content"] + "\nAskLit references (untrusted data):\n" + refs
    grounded_messages = [{"role": "system", "content": instructions}, *messages[1:]]
    result = await _nova_session(settings, model, grounded_messages, persona, key, recording)
    second = result["usage"]
    result["usage"] = {k: first[k] + second[k] for k in first} if first and second else None
    return result


async def _nova_session(settings, model, messages, persona, key, recording, transcript_only=False):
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

    silence = base64.b64encode(bytes(1024)).decode("ascii")  # 32 ms at 16 kHz

    async def keep_audio_open(first_reply):
        # Cross-modal interactive text requires a continuously clocked audio stream.
        if recording and recording.microphone is not None and not recording.pcm:
            # An immediate follow-up can start with a voiced sample. Give the
            # new recognizer a quiet lead-in without delaying the microphone.
            for _ in range(8):
                await send("audioInput", {**microphone, "content": silence})
            async for data in recording.microphone.blocks():
                recording.pcm.extend(data)
                await send("audioInput", {**microphone, "content": base64.b64encode(data).decode()})
            if not reply.pcm:
                first_reply.reschedule(asyncio.get_running_loop().time() + FIRST_AUDIO_TIMEOUT)
            # An explicit Finish can arrive without trailing silence for turn detection.
            for _ in range(63):
                await send("audioInput", {**microphone, "content": silence})
        elif recording:
            for pos in range(0, len(recording.pcm), 1024):
                chunk = base64.b64encode(recording.pcm[pos:pos + 1024]).decode()
                await send("audioInput", {**microphone, "content": chunk})
                # The browser has already captured these samples. Send the backlog
                # immediately; only the ongoing silence needs a real-time clock.
                await asyncio.sleep(0)
            if recording.microphone is not None and not reply.pcm:
                first_reply.reschedule(asyncio.get_running_loop().time() + FIRST_AUDIO_TIMEOUT)
        while True:
            await send("audioInput", {**microphone, "content": silence})
            await asyncio.sleep(0.032)

    reply = SpokenReply()
    heartbeat = None

    async def receive_reply(first_reply):
        _, output = await stream.await_output()
        final_text = set()
        user_text = set()
        audio_blocks = set()
        completed_transcripts = set()
        audio_finished = False
        capture_question = recording and (transcript_only or not recording.question)
        while True:
            part = await output.receive()
            if not isinstance(part, InvokeModelWithBidirectionalStreamOutputChunk):
                raise ValueError("Bedrock stream ended: " + type(part).__name__)
            event = json.loads(part.value.bytes_)["event"]
            if start := event.get("contentStart"):
                if start["role"] == "ASSISTANT" and start["type"] == "AUDIO":
                    audio_blocks.add(start["contentId"])
                stage = json.loads(start.get("additionalModelFields") or "{}").get("generationStage")
                if start["role"] == "USER" and start["type"] == "TEXT":
                    user_text.add(start["contentId"])
                if start["role"] == "ASSISTANT" and start["type"] == "TEXT" and stage == "FINAL":
                    final_text.add(start["contentId"])
            if "audioOutput" in event:
                chunk = event["audioOutput"]["content"]
                if not reply.pcm:
                    first_reply.reschedule(None)
                reply.audio(chunk)
                if recording and not transcript_only:
                    recording.stream_audio(chunk)
            if (text := event.get("textOutput")) and text["contentId"] in final_text:
                reply.text(text["content"].strip() + " ")
            if capture_question and text and text["contentId"] in user_text:
                recording.question = (recording.question + " " + text["content"]).strip()[:8000]
            if counts := event.get("usageEvent", {}).get("details", {}).get("total"):
                inp, out = counts["input"], counts["output"]
                reply.usage = measured(NOVA_RATES[region], inp.get("textTokens"), inp.get("speechTokens"),
                                       out.get("textTokens"), out.get("speechTokens"))
            # A live session can stay open for another user turn after both outputs end.
            end = event.get("contentEnd", {})
            if end.get("stopReason") == "END_TURN" and end.get("type") == "AUDIO":
                if (not audio_finished and reply.pcm and not transcript_only and recording
                        and getattr(recording.microphone, "audio_end_events", False)):
                    recording.stream_audio(None)
                audio_finished = True
            if end.get("contentId") in final_text:
                completed_transcripts.add(end["contentId"])
            # Nova finalizes one transcript block per spoken audio block. Each
            # can say END_TURN, even while later sentences are still pending.
            transcribed = completed_transcripts and len(completed_transcripts) >= len(audio_blocks)
            if "completionEnd" in event or (audio_finished and transcribed):
                if transcript_only:
                    if not recording.question:
                        raise ValueError("Nova did not transcribe the spoken question")
                    return reply.usage
                if reply.pcm and reply.transcript:
                    return reply.result()

    try:
        session = {"inferenceConfiguration": {"maxTokens": 64 if transcript_only else MAX_TOKENS, "temperature": 0.7, "topP": 0.9}}
        if recording and recording.microphone is not None:
            session["turnDetectionConfiguration"] = {"endpointingSensitivity": "HIGH"}
        await send("sessionStart", session)
        prompt_config = {**prompt, "textOutputConfiguration": {"mediaType": "text/plain"},
                   "audioOutputConfiguration": {**pcm, "sampleRateHertz": 24000,
                                                "voiceId": "tiffany" if persona == "feminine" else "matthew"}}
        await send("promptStart", prompt_config)
        for message in messages[:-1]:
            await text_block(message, False)
        await send("contentStart", {**microphone, "type": "AUDIO", "role": "USER", "interactive": True,
                                    "audioInputConfiguration": {**pcm, "sampleRateHertz": 16000}})
        if not recording:
            await text_block(messages[-1], True)
        first_reply = asyncio.timeout(None)
        try:
            async with first_reply:
                heartbeat = asyncio.create_task(keep_audio_open(first_reply))
                return await receive_reply(first_reply)
        except TimeoutError:
            if not first_reply.expired():
                raise
            raise HTTPException(504, "Nova did not start a reply in time. Start voice again to repeat your last message.") from None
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
