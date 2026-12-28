"""Optional end-to-end Chromium smoke, entirely fictional data and provider."""
import asyncio
import json
import os
import re
import socket
import threading
import time

import pytest

if os.getenv("ASKLIT_BROWSER_QA") != "1":
    pytest.skip("Chromium smoke is run explicitly in CI", allow_module_level=True)

from playwright.async_api import async_playwright, expect
from pypdf import PdfReader
from pathlib import Path
from fastapi.testclient import TestClient
import uvicorn

from asklit.hosted.app import create_app
from asklit.hosted.models import Store
from asklit.hosted.runtime import Runtime
from asklit.hosted.settings import Settings


def test_browser_topics_transcripts_and_ten_participants(tmp_path):
    screenshot_dir = Path(os.environ['ASKLIT_SCREENSHOTS_DIR']) if os.getenv('ASKLIT_SCREENSHOTS_DIR') else None
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    base = f"http://127.0.0.1:{port}"
    settings = Settings(
        database_url=f"sqlite:///{tmp_path}/qa.db", secret_key="x"*40,
        base_url=base, storage=tmp_path/"objects", dev_mode=True,
        dev_username="qa-teacher@example.test", dev_password="fictional-only-password",
        models={"default": {"model": "fake", "provider": "openai"}}
    )
    store = Store(settings.database_url)
    store.initialize()

    advisory_started, release_advisory = threading.Event(), threading.Event()

    def completion(messages, preset):
        if messages[0]["content"].startswith("Evaluate the participant"):
            if "A guided interview can check dates" in messages[-1]["content"]:
                return json.dumps({"complete": True, "confidence": .85,
                    "rationale": "You explained a specific advantage of deterministic logic and identified a tradeoff.",
                    "suggested_followup": "How would you test an interview when the date is uncertain?"})
            if "ADVISORY_PENDING" in messages[-1]["content"]:
                advisory_started.set()
                assert release_advisory.wait(20)
            return json.dumps({"complete": True, "confidence": .8,
                               "rationale": "Fictional feedback", "suggested_followup": "Explain a limitation."})
        if "A guided interview can check dates" in messages[-1]["content"]:
            return "That is a useful distinction. A guided interview can apply a rule consistently, while a chatbot can explain an unfamiliar question. What happens if the client is unsure of the date? How could you design for that uncertainty?"
        if messages[-1]["content"].endswith("SLOW_REFRESH"):
            time.sleep(2)
        return "Fictional coach reply."

    app = create_app(settings, store, Runtime(
        settings, embedder=lambda texts, model: [[1., 0.] for _ in texts],
        completion=completion))
    with TestClient(app) as client:
        csrf = re.search(r'name="csrf" value="([^"]+)"', client.get("/").text).group(1)
        client.post("/auth/local/login", data={"csrf": csrf, "username": settings.dev_username,
                                              "password": settings.dev_password})
        me = client.get("/api/me").json()
        client.headers["x-csrf-token"] = me["csrf"]

        def seed(title, downloadable, protected=False, showcase=False):
            bot = client.post("/api/bots", json={"title": title, "org_id": me["organizations"][0]["id"]}).json()
            config = bot["config"]
            config.update(multiple_prompts=True, default_profile="week-one",
                          visible_profiles=["week-one", "week-two"],
                          transcript_download_enabled=downloadable,
                          participant_feedback_rubric="Give evidence of reasoning." if downloadable else "",
                          topic_details={"week-one": {"question": "Fictional question one"},
                                         "week-two": {"question": "Fictional question two"}})
            config["profiles"] = [
                {"key": k, "label": label, "knowledgebase": k, "prompt": "Fictional coach"}
                for k, label in [("week-one", "Week One"), ("week-two", "Week Two")]
            ]
            if showcase:
                config.update(
                    welcome="Consider the question below, then share your own reasoning.",
                    student_instructions="Fictional course demonstration. Discuss the weekly question in your own words and download your full transcript.",
                    participant_feedback_rubric="Connect your discussion to the assigned topic. Explain your reasoning, include a concrete example, and consider a tradeoff or limitation.",
                    topic_details={
                        "week-one": {"question": "What makes a plain-language question easier to answer?", "readings": [{"label": "Example plain-language guide", "url": "https://example.org/plain-language"}]},
                        "week-two": {"question": "When would you choose a guided interview instead of a chatbot?", "readings": [{"label": "Example guided-interview reading", "url": "https://example.org/guided-interviews"}]},
                    },
                )
                config["profiles"][0].update(label="Week 1 · Plain language", prompt="Ask one focused follow-up about the participant's own reasoning.")
                config["profiles"][1].update(label="Week 2 · Guided interviews", prompt="Help the participant compare deterministic rules and conversational AI, asking one concise question at a time.")
            saved = client.put(f"/api/bots/{bot['id']}", json={"version": bot["version"], "config": config})
            assert saved.status_code == 200, saved.text
            if protected:
                sharing = client.put(f"/api/bots/{bot['id']}/sharing",
                                     json={"slug": "fictional-protected", "access_mode": "password"})
                assert sharing.status_code == 200, sharing.text
                key = client.post(f"/api/bots/{bot['id']}/passwords",
                                  json={"label": "Fictional code", "password": "fictional-code"})
                assert key.status_code == 200, key.text
            pub = client.post(f"/api/bots/{bot['id']}/publish", json={"version": saved.json()["version"]})
            assert pub.status_code == 200, pub.text
            return pub.json()["url"]
        reflections = seed("Fictional course", True)
        regular = seed("Fictional ordinary", False)
        protected = seed("Fictional protected", False, protected=True)
        showcase_url = seed("Example Legal Tech Reflections", True, showcase=True) if screenshot_dir else None

    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    for _ in range(100):
        if server.started: break
        time.sleep(.05)
    assert server.started

    async def check():
        async with async_playwright() as p:
            expect.set_options(timeout=30000)
            browser = await p.chromium.launch(headless=True, executable_path=os.getenv("ASKLIT_CHROMIUM_PATH") or None)
            async def participant(index):
                context = await browser.new_context(accept_downloads=True)
                page = await context.new_page()
                await page.goto(reflections + "?topic=week-two")
                await expect(page.locator("#topic-question-text")).to_have_text("Fictional question two")
                await expect(page.locator("#topic-intro")).to_be_visible()
                await page.locator("#reflection-student-name").fill(f"Fictional {index:02d}")
                for turn in range(3):
                    await page.locator("#chat-question").fill(f"QA{index:02d}TURN{turn}")
                    await page.locator("#chat-submit").click()
                    await expect(page.locator("#chat-messages .message.assistant")
                                 .filter(has_text="Fictional coach reply.")).to_have_count(turn+1)
                await expect(page.locator("#chat-download")).to_be_enabled()
                async with page.expect_download() as info:
                    await page.locator("#chat-download").click()
                download = await info.value
                content = "\n".join(p.extract_text() for p in PdfReader(await download.path()).pages)
                assert re.findall(r"^(Participant|Assistant):", content, re.M) == ["Participant","Assistant"]*3
                assert all(content.count(f"QA{index:02d}TURN{i}")==1 for i in range(3))
                assert f"Fictional {index:02d}" in content
                assert not any(f"QA{other:02d}TURN" in content for other in range(10) if other != index)
                await page.reload()
                await expect(page.locator("#chat-messages .message.user")).to_have_count(3)
                await page.locator("#chat-profile").select_option("week-one")
                await expect(page.locator("#topic-question-text")).to_have_text("Fictional question one")
                await expect(page.locator("#chat-messages .message.user")).to_have_count(0)
                await page.locator("#chat-profile").select_option("week-two")
                await expect(page.locator("#chat-messages .message.user")).to_have_count(3)
                await context.close()

            await asyncio.gather(*(participant(i) for i in range(10)))
            context = await browser.new_context()
            page = await context.new_page()
            await page.goto(regular+"?topic=week-two")
            await expect(page.locator("#topic-question-text")).to_have_text("Fictional question two")
            await expect(page.locator("#transcript-resume-options")).to_be_hidden()
            await expect(page.locator("#chat-download")).to_have_text("Save transcript as PDF")
            # Normal and protected AskLits now recover canonical history in the
            # same tab, including a reply committed after refresh started.
            async def ordinary_recovery(url, locked=False):
                await page.goto(url+"?topic=week-two")
                if locked:
                    await page.locator("#chat-password").fill("fictional-code")
                    await page.locator("#unlock button").click()
                await expect(page.locator("#topic-question-text")).to_have_text("Fictional question two")
                await page.locator("#chat-question").fill("NORMAL_REFRESH")
                await page.locator("#chat-submit").click()
                await expect(page.locator("#chat-messages .message.assistant").filter(has_text="Fictional coach reply.")).to_have_count(1)
                await page.reload()
                await expect(page.locator("#chat-messages .message.user")).to_have_text("NORMAL_REFRESH")
                await expect(page.locator("#chat-download")).to_be_enabled()
                await page.locator("#chat-question").fill("SLOW_REFRESH")
                async with page.expect_request(lambda req: req.method == "POST" and req.url.endswith("/messages")):
                    await page.locator("#chat-submit").click()
                await page.wait_for_timeout(250)
                await page.reload()
                await expect(page.locator("#chat-messages .message.user")).to_have_count(2)
                await expect(page.locator("#chat-messages .message.assistant")).to_have_count(2)
                await expect(page.locator("#chat-messages .message.user").last).to_have_text("SLOW_REFRESH")
                await page.locator("#chat-clear").click()
                await expect(page.locator("#chat-messages .message.user")).to_have_count(0)
                await page.reload()
                await expect(page.locator("#chat-messages .message.user")).to_have_count(0)
                assert not await page.evaluate("Object.values(sessionStorage).some(v => v.includes('NORMAL_REFRESH'))")
            page.on("dialog", lambda dialog: dialog.accept())
            await ordinary_recovery(regular)
            await ordinary_recovery(protected, locked=True)
            await page.goto(reflections + "?topic=week-one")
            await page.locator("#chat-question").fill("ADVISORY_PENDING")
            await page.locator("#chat-submit").click()
            try:
                assert await asyncio.to_thread(advisory_started.wait, 10)
                await expect(page.locator("#chat-messages .message.assistant")).to_have_text("Fictional coach reply.")
                await expect(page.locator("#chat-download")).to_be_enabled()
                await page.reload()
                await expect(page.locator("#chat-messages .message.user")).to_have_text("ADVISORY_PENDING")
                await expect(page.locator("#chat-download")).to_be_enabled()
                async with page.expect_download() as info:
                    await page.locator("#chat-download").click()
                content = "\n".join(p.extract_text() for p in PdfReader(await (await info.value).path()).pages)
                assert content.count("ADVISORY_PENDING") == 1
                assert content.count("Fictional coach reply.") == 1
            finally:
                release_advisory.set()
            await expect(page.locator("#reflection-feedback-status")).to_have_text("Looks complete")
            fresh = await browser.new_context()
            fresh_page = await fresh.new_page()
            await fresh_page.goto(protected+"?topic=week-two")
            await expect(fresh_page.locator("#unlock")).to_be_visible()
            await fresh.close()
            await page.goto(reflections+"?topic=unknown")
            await expect(page.locator("#chat-status")).to_contain_text("This topic is not available")
            # Teacher opens the existing ordinary builder: generic features are
            # tucked into optional details, not a new required workflow.
            await page.goto(base)
            await page.locator('form[action="/auth/local/login"] input[name="username"]').fill(settings.dev_username)
            await page.locator('form[action="/auth/local/login"] input[name="password"]').fill(settings.dev_password)
            await page.locator('form[action="/auth/local/login"] button').click()
            await page.get_by_role("heading", name="Fictional ordinary", exact=True).click()
            await expect(page.locator("#bot-heading")).to_have_text("Fictional ordinary")
            await page.locator('[data-tab="appearance"]').click()
            await expect(page.locator("#transcript-download-enabled")).not_to_be_checked()

            if screenshot_dir:
                screenshot_dir.mkdir(parents=True, exist_ok=True)
                # Capture the real student UI with a synthetic chat, then
                # reload the same conversation at mobile size.
                demo = await browser.new_context(viewport={"width": 1280, "height": 900}, accept_downloads=True)
                student = await demo.new_page()
                await student.goto(showcase_url + "?topic=week-two")
                await expect(student.locator("#topic-question-text")).to_have_text("When would you choose a guided interview instead of a chatbot?")
                await student.locator("#chat-question").fill("A guided interview can check dates against a rule without inventing an answer. I would still offer a chatbot for explaining a question, but check that its explanation is accurate.")
                await student.locator("#chat-submit").click()
                await expect(student.locator("#reflection-feedback-status")).to_have_text("Looks complete")
                await student.locator("#reflection-student-name").fill("Example Student")
                await expect(student.locator("#chat-download")).to_be_enabled()
                await student.screenshot(path=str(screenshot_dir / "01-student-discussion.png"), full_page=True)
                async with student.expect_download() as info:
                    await student.locator("#chat-download").click()
                await (await info.value).save_as(str(screenshot_dir / "example-transcript.pdf"))
                await student.set_viewport_size({"width": 430, "height": 932})
                await student.reload()
                await expect(student.locator("#chat-messages .message.user")).to_have_count(1)
                await expect(student.locator("#reflection-feedback-status")).to_have_text("Looks complete")
                await student.screenshot(path=str(screenshot_dir / "02-mobile-recovered-chat.png"), full_page=True)
                await demo.close()

                # Studio screenshots: one bot, topic-specific links and
                # knowledge bases, optional rubric, transcript setting.
                await page.set_viewport_size({"width": 1280, "height": 900})
                await page.locator("#editor .back").click()
                await page.get_by_role("heading", name="Example Legal Tech Reflections", exact=True).click()
                await expect(page.locator("#bot-heading")).to_have_text("Example Legal Tech Reflections")
                await page.locator('[data-tab="prompt"]').click()
                await page.locator("#profile").select_option(label="Week 2 · Guided interviews")
                await page.get_by_text("Topic question and resources (optional)", exact=True).click()
                await page.get_by_text("Participant feedback (optional)", exact=True).click()
                await page.get_by_text("Prompt settings", exact=True).click()
                await expect(page.locator("#topic-url")).to_contain_text("topic=week-two")
                await page.screenshot(path=str(screenshot_dir / "03-builder-topic-link-rubric.png"), full_page=True)

                await page.locator('[data-tab="knowledge"]').click()
                await page.get_by_text("Upload folders to existing knowledge bases", exact=True).click()
                folder = tmp_path / "sample-readings"
                for key, name in [("week-one", "Example plain-language guide.txt"), ("week-two", "Example guided-interview reading.txt"), ("unmatched", "Ignored material.txt")]:
                    (folder / key).mkdir(parents=True, exist_ok=True)
                    (folder / key / name).write_text("Synthetic material for demonstrating the folder picker.", encoding="utf-8")
                await page.locator("#knowledge-folder").set_input_files(str(folder))
                await expect(page.locator("#knowledge-folder-status")).to_contain_text("2 matching document(s)")
                await page.screenshot(path=str(screenshot_dir / "04-builder-folder-review.png"), full_page=True)

                await page.locator('[data-tab="appearance"]').click()
                await page.get_by_text("Transcript options", exact=True).click()
                await expect(page.locator("#transcript-download-enabled")).to_be_checked()
                await page.screenshot(path=str(screenshot_dir / "05-builder-transcript-options.png"), full_page=True)
            await context.close()
            await browser.close()
    try:
        asyncio.run(check())
    finally:
        server.should_exit = True
        thread.join(timeout=5)
        store.engine.dispose()
