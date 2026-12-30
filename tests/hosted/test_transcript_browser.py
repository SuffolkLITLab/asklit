"""Optional end-to-end Chromium smoke, entirely fictional data and provider."""
import asyncio
import json
import os
import re
import socket
import threading
import time
from pathlib import Path

import pytest

if os.getenv("ASKLIT_BROWSER_QA") != "1":
    pytest.skip("Chromium smoke is run explicitly in CI", allow_module_level=True)

from playwright.async_api import async_playwright, expect
from pypdf import PdfReader
from fastapi.testclient import TestClient
import uvicorn

from asklit.hosted.app import create_app
from asklit.hosted.models import Store
from asklit.hosted.runtime import Runtime
from asklit.hosted.settings import Settings


def test_browser_topics_transcripts_and_ten_participants(tmp_path):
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
            if "ADVISORY_PENDING" in messages[-1]["content"]:
                advisory_started.set()
                assert release_advisory.wait(20)
            return json.dumps({"complete": True, "confidence": .8,
                               "rationale": "Fictional feedback", "suggested_followup": "Explain a limitation."})
        if messages[-1]["content"].endswith("SLOW_REFRESH"):
            time.sleep(2)
        if messages[-1]["content"].startswith("A guided interview"):
            return "That is a useful distinction. Which facts would the interview need to ask for, and how would you check that its answer is accurate?"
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

        def seed(title, downloadable, protected=False, capabilities=False):
            bot = client.post("/api/bots", json={"title": title, "org_id": me["organizations"][0]["id"]}).json()
            config = bot["config"]
            config.update(multiple_prompts=True, default_profile="week-one",
                          student_instructions="Read the [shared course instructions](https://example.test/course), write your own response, and download the PDF.",
                          welcome="Share your own thinking about the topic.",
                          visible_profiles=["week-one", "week-two"],
                          transcript_download_enabled=downloadable,
                          voice_enabled=not downloadable or capabilities, uploads_enabled=capabilities,
                          participant_feedback_rubric="Give evidence of reasoning." if downloadable else "",
                          topic_details={"week-one": {"question": "Fictional question one"},
                                         "week-two": {"question": "When would a guided interview be preferable to a general chatbot? Give a specific legal-service example and explain your reasoning.",
                                                      "participant_instructions": "Before discussion, read the [Fictional reading](https://example.test/reading)."}})
            config["profiles"] = [
                {"key": k, "label": label, "knowledgebase": k, "prompt": "Fictional coach"}
                for k, label in [("week-one", "Week One"), ("week-two", "Week Two · Comparing LLMs and guided interviews")]
            ]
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
        flexible = seed("Fictional independent topics", True, capabilities=True)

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
                await expect(page.locator("#topic-question-text")).to_have_text("When would a guided interview be preferable to a general chatbot? Give a specific legal-service example and explain your reasoning.")
                await expect(page.locator("#topic-intro")).to_be_visible()
                await expect(page.locator("#reflection-student-name")).to_be_visible()
                assert await page.locator("#reflection-student-name").evaluate("(el) => el.getBoundingClientRect().top < document.getElementById('chat-question').getBoundingClientRect().top")
                await page.locator("#reflection-student-name").fill(f"Fictional {index:02d}")
                await expect(page.locator("#reflection-remember")).to_be_hidden()
                await expect(page.locator("#reflection-feedback-panel")).to_be_hidden()
                await expect(page.locator("#topic-resource-list")).to_have_count(0)
                await expect(page.locator("#student-instructions summary")).to_have_text("Instructions")
                await page.locator("#student-instructions summary").click()
                await expect(page.get_by_role("link", name="Fictional reading")).to_be_visible()
                await expect(page.get_by_role("link", name="shared course instructions")).to_be_visible()
                await expect(page.get_by_role("link", name="Fictional reading")).to_have_attribute("href", "https://example.test/reading")
                await page.locator("#student-instructions summary").click()
                responses = [
                    "I would use a guided interview for tenant intake because it asks each applicant the same questions.",
                    "For example, I would ask about notice dates and offer an option for an unknown date.",
                    "A fixed path could miss unusual facts. I would test edge cases with a clinic reviewer.",
                ]
                for turn, response in enumerate(responses):
                    await page.locator("#chat-question").fill(f"QA{index:02d}TURN{turn} {response}")
                    await page.locator("#chat-submit").click()
                    await expect(page.locator("#chat-messages .message.assistant")
                                 .filter(has_text="Fictional coach reply.")).to_have_count(turn+1)
                await expect(page.locator("#chat-download")).to_be_enabled()
                await page.locator("#conversation-options summary").click()
                await expect(page.locator("#chat-print")).to_be_enabled()
                await page.locator("#conversation-options summary").click()
                async with page.expect_download() as info:
                    await page.locator("#chat-download").click()
                download = await info.value
                content = "\n".join(p.extract_text() for p in PdfReader(await download.path()).pages)
                assert re.findall(r"^(Participant|Assistant):", content, re.M) == ["Participant","Assistant"]*3
                assert all(content.count(f"QA{index:02d}TURN{i}")==1 for i in range(3))
                assert f"Fictional {index:02d}" in content
                assert not any(f"QA{other:02d}TURN" in content for other in range(10) if other != index)
                assert not await page.evaluate("(name) => [...Object.values(sessionStorage), ...Object.values(localStorage)].some(v => v.includes(name))", f"Fictional {index:02d}")
                await page.reload()
                await expect(page.locator("#chat-messages .message.user")).to_have_count(3)
                await expect(page.locator("#reflection-student-name")).to_have_value("")
                if index == 0:
                    await page.locator("#reflection-student-name").fill("李明 مرحبا")
                    await page.locator("#chat-download").click()
                    await expect(page.locator("#export-status")).to_contain_text("print preview")
                    await expect(page.locator("#chat-print")).to_be_visible()
                    await page.evaluate('window.dispatchEvent(new Event("beforeprint"))')
                    await expect(page.locator("#print-transcript")).to_contain_text("李明 مرحبا")
                    await page.evaluate('window.dispatchEvent(new Event("afterprint"))')
                await page.locator("#chat-profile").select_option("week-one")
                await expect(page.locator("#reflection-student-name")).to_have_value("")
                await expect(page.locator("#confirm-saved")).to_be_hidden()
                await expect(page.locator("#topic-question-text")).to_have_text("Fictional question one")
                await expect(page.locator("#chat-messages .message.user")).to_have_count(0)
                await page.locator("#student-instructions summary").click()
                await expect(page.get_by_role("link", name="shared course instructions")).to_be_visible()
                await expect(page.get_by_role("link", name="Fictional reading")).to_have_count(0)
                await page.locator("#chat-profile").select_option("week-two")
                await expect(page.locator("#chat-messages .message.user")).to_have_count(3)
                await context.close()

            await asyncio.gather(*(participant(i) for i in range(10)))
            for viewport in ({"width": 430, "height": 900}, {"width": 1280, "height": 800}):
                layout = await browser.new_context(viewport=viewport)
                layout_page = await layout.new_page()
                await layout_page.goto(reflections + "?topic=week-two")
                await expect(layout_page.locator("#chat-question")).to_be_visible()
                await expect(layout_page.locator("#conversation-options")).not_to_have_attribute("open", "")
                assert await layout_page.locator("#chat-question").evaluate(
                    "(el) => el.getBoundingClientRect().top < window.innerHeight - 60"
                )
                assert await layout_page.locator("#conversation-options").evaluate(
                    "(el) => el.getBoundingClientRect().top > document.getElementById('chat-question').getBoundingClientRect().bottom"
                )
                screenshots = os.getenv("ASKLIT_SCREENSHOTS_DIR")
                if screenshots:
                    folder = Path(screenshots)
                    folder.mkdir(parents=True, exist_ok=True)
                    size = "mobile" if viewport["width"] < 600 else "desktop"
                    await layout_page.screenshot(path=str(folder / f"{size}-before-discussion.png"))
                    await layout_page.locator("#chat-question").fill("A guided interview might help a tenant check eligibility for a service because it can ask for the necessary information in a predictable order.")
                    await layout_page.locator("#chat-submit").click()
                    await expect(layout_page.locator("#chat-messages .message.assistant")).to_contain_text("That is a useful distinction.")
                    await expect(layout_page.locator("#reflection-feedback-summary")).to_contain_text("Looks complete")
                    await layout_page.locator("#chat-question").scroll_into_view_if_needed()
                    await layout_page.screenshot(path=str(folder / f"{size}-discussion.png"))
                await layout.close()
            context = await browser.new_context()
            page = await context.new_page()
            await page.goto(regular+"?topic=week-two")
            await expect(page.locator("#topic-question-text")).to_have_text("When would a guided interview be preferable to a general chatbot? Give a specific legal-service example and explain your reasoning.")
            await expect(page.locator("#transcript-resume-options")).to_be_hidden()
            await expect(page.locator("#chat-download")).to_have_text("Download transcript (PDF)")
            # Normal and protected AskLits now recover canonical history in the
            # same tab, including a reply committed after refresh started.
            async def ordinary_recovery(url, locked=False):
                await page.goto(url+"?topic=week-two")
                if locked:
                    await page.locator("#chat-password").fill("fictional-code")
                    await page.locator("#unlock button").click()
                await expect(page.locator("#topic-question-text")).to_have_text("When would a guided interview be preferable to a general chatbot? Give a specific legal-service example and explain your reasoning.")
                await page.locator("#chat-question").fill("NORMAL_REFRESH")
                await page.locator("#chat-submit").click()
                await expect(page.locator("#chat-messages .message.assistant").filter(has_text="Fictional coach reply.")).to_have_count(1)
                await page.reload()
                await expect(page.locator("#chat-messages .message.user")).to_have_text("NORMAL_REFRESH")
                await expect(page.locator("#chat-download")).to_be_enabled()
                # Failed direct export followed by a dismissed browser print
                # must not clear an unsaved-conversation warning. Simulate the
                # dialog lifecycle, since headless Chromium has no native dialog.
                await page.locator("#reflection-student-name").fill("Fictional Print Name")
                await page.route("**/transcript-pdf", lambda route: route.fulfill(status=503, json={"detail": "Fictional outage"}))
                await page.locator("#chat-download").click()
                await expect(page.locator("#export-status")).to_contain_text("Print / save as PDF instead")
                await expect(page.locator("#chat-print")).to_be_enabled()
                guard = """() => {
                    const event = new Event("beforeunload", {cancelable: true});
                    window.dispatchEvent(event);
                    return event.defaultPrevented;
                }"""
                assert await page.evaluate(guard)
                await page.evaluate("""window.print = () => {
                    window.__testPrinted = true;
                    window.dispatchEvent(new Event("beforeprint"));
                    window.__printText = document.getElementById("print-transcript").textContent;
                    window.dispatchEvent(new Event("afterprint"));
                }""")
                await page.locator("#chat-print").click()
                assert await page.evaluate("window.__testPrinted === true")
                assert await page.evaluate(guard)
                print_text = await page.evaluate("window.__printText")
                assert "Week Two · Comparing LLMs and guided interviews" in print_text
                assert "Fictional Print Name" in print_text
                assert print_text.index("NORMAL_REFRESH") < print_text.index("Fictional coach reply.")
                assert await page.locator("#print-transcript").text_content() == ""
                # Chromium generates an actual print-media PDF; verify extracted
                # title, participant and message order. This doesn't simulate a
                # user accepting a native print dialog or infer that they did.
                printed = await page.pdf(format="Letter")
                from io import BytesIO
                printed_text = "\n".join(p.extract_text() for p in PdfReader(BytesIO(printed)).pages)
                assert "Week Two" in printed_text and "Fictional Print Name" in printed_text
                assert printed_text.index("NORMAL_REFRESH") < printed_text.index("Fictional coach reply.")
                assert await page.evaluate(guard)
                await page.unroute("**/transcript-pdf")
                # Simulate a cancelled save even though the PDF request succeeds.
                await page.evaluate("""document.addEventListener('click', function cancel(e) {
                    if (!e.target.matches('a[download]')) return;
                    e.preventDefault();
                    document.removeEventListener('click', cancel);
                    window.cancelledDownload = true;
                })""")
                await page.locator("#chat-download").click()
                await expect(page.locator("#export-status")).to_contain_text("PDF download started")
                assert await page.evaluate("window.cancelledDownload === true")
                assert await page.evaluate(guard)
                async with page.expect_download() as info:
                    await page.locator("#chat-download").click()
                content = "\n".join(p.extract_text() for p in PdfReader(await (await info.value).path()).pages)
                assert "NORMAL_REFRESH" in content
                assert await page.evaluate(guard)
                await page.locator("#confirm-saved").click()
                assert not await page.evaluate(guard)
                await page.locator("#chat-print").click()
                assert not await page.evaluate(guard)
                await page.locator("#reflection-student-name").fill("Revised Print Name")
                assert await page.evaluate(guard)
                await expect(page.locator("#export-status")).to_be_empty()
                await page.locator("#conversation-options summary").click()
                await page.locator("#chat-question").fill("SLOW_REFRESH")
                async with page.expect_request(lambda req: req.method == "POST" and req.url.endswith("/messages")):
                    await page.locator("#chat-submit").click()
                await page.wait_for_timeout(250)
                await page.reload()
                await expect(page.locator("#chat-messages .message.user")).to_have_count(2)
                await expect(page.locator("#chat-messages .message.assistant")).to_have_count(2)
                await expect(page.locator("#chat-messages .message.user").last).to_have_text("SLOW_REFRESH")
                await page.locator("#conversation-options summary").click()
                await page.locator("#chat-clear").click()
                await expect(page.locator("#chat-messages .message.user")).to_have_count(0)
                await page.reload()
                await expect(page.locator("#chat-messages .message.user")).to_have_count(0)
                assert not await page.evaluate("Object.values(sessionStorage).some(v => v.includes('NORMAL_REFRESH'))")
            page.on("dialog", lambda dialog: dialog.accept())
            await ordinary_recovery(regular)
            await ordinary_recovery(protected, locked=True)
            await page.goto(flexible + "?topic=week-one")
            await expect(page.locator("#chat-attach")).to_be_visible()
            await expect(page.locator("#chat-voice-toggle")).to_be_visible()
            await page.locator("#chat-file").set_input_files({"name": "fictional.txt", "mimeType": "text/plain", "buffer": b"Only topic one"})
            await expect(page.locator("#chat-files")).to_contain_text("fictional.txt")
            await page.locator("#chat-question").fill("TOPIC_ONE_WITH_FILE")
            await page.locator("#chat-submit").click()
            await expect(page.locator("#chat-messages .message.assistant")).to_have_count(1)
            await page.locator("#chat-profile").select_option("week-two")
            await expect(page.locator("#chat-files")).not_to_contain_text("fictional.txt")
            await expect(page.locator("#chat-messages .message.user")).to_have_count(0)
            await page.locator("#chat-question").fill("TOPIC_TWO_NO_FILE")
            await page.locator("#chat-submit").click()
            await expect(page.locator("#chat-messages .message.assistant")).to_have_count(1)
            await page.locator("#chat-profile").select_option("week-one")
            await expect(page.locator("#chat-files")).to_contain_text("fictional.txt")
            await expect(page.locator("#chat-messages .message.user")).to_have_text("TOPIC_ONE_WITH_FILE")
            await expect(page.locator("#chat-profile")).to_be_enabled()
            await page.reload()
            await expect(page.locator("#chat-files")).to_contain_text("fictional.txt")
            await expect(page.locator("#chat-messages .message.user")).to_have_text("TOPIC_ONE_WITH_FILE")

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
            await expect(page.locator("#reflection-feedback-panel")).to_contain_text("Looks complete")
            assert (await page.locator("#reflection-feedback-panel").text_content()).count("Looks complete") == 1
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
            await page.locator('[data-tab="prompt"]').click()
            await page.locator("#shared-participant-settings > summary").click()
            await expect(page.locator("#student-instructions")).to_be_visible()
            await expect(page.locator("#welcome")).to_be_hidden()
            if os.getenv("ASKLIT_SCREENSHOTS_DIR"):
                await page.locator("#shared-participant-settings").screenshot(path=str(Path(os.environ["ASKLIT_SCREENSHOTS_DIR"]) / "builder-shared-instructions.png"))
            await page.locator("#topic-details-settings summary").click()
            await expect(page.get_by_label("Additional participant instructions for this topic")).to_be_visible()
            await expect(page.locator("#topic-readings")).to_have_count(0)
            await page.get_by_label("Additional participant instructions for this topic").fill("Read the [Preview document](https://example.test/preview).")
            if os.getenv("ASKLIT_SCREENSHOTS_DIR"):
                await page.locator("#topic-details-settings").screenshot(path=str(Path(os.environ["ASKLIT_SCREENSHOTS_DIR"]) / "builder-topic-instructions.png"))
            await page.locator('[data-tab="chat"]').click()
            await expect(page.get_by_role("link", name="Preview document")).to_be_visible()
            await expect(page.get_by_role("link", name="shared course instructions")).to_be_visible()
            await page.locator('[data-tab="appearance"]').click()
            await expect(page.locator("#transcript-download-enabled")).not_to_be_checked()
            await page.locator("#transcript-download-enabled").check()
            await page.locator('[data-tab="prompt"]').click()
            await expect(page.locator("#uploads-enabled")).to_be_visible()
            await expect(page.locator("#tools-enabled")).to_be_visible()
            await context.close()
            await browser.close()
    try:
        asyncio.run(check())
    finally:
        server.should_exit = True
        thread.join(timeout=5)
        store.engine.dispose()
