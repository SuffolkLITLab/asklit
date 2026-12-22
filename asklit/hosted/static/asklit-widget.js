// Standalone text chat for public AskLIT bots. The host owns session storage.
(() => {
  "use strict";
  const english = {
    launch: "AskLIT · Need help?",
    clear: "Clear chat",
    minimize: "Minimize",
    notice:
      "AskLIT and its AI provider see these details when you send. Question labels may reveal choices you haven’t submitted.",
    privacy: "Sharing details, terms & privacy",
    terms: "Terms of service",
    policy: "Privacy policy",
    retry: "Reload screen details",
    send: "Send",
    share:
      "Include the current question and selected past answers with each message",
    provider:
      "AskLIT sends your message and any shared details to its AI provider to answer your question.",
    replies: "Replies may repeat shared details.",
    mistakes: "AI can make mistakes.",
    stopSharing:
      "You can turn sharing off at any time. Changing screens doesn’t send these details to AskLIT.",
    chat: "AskLIT chat",
    minimizeChat: "Minimize chat",
    policies: "AskLIT policies",
    messages: "Chat messages",
    message: "Message",
    placeholder: "Ask a question…",
    noTraining:
      "AskLIT doesn’t use them to train AI or save shared details separately.",
    retentionDay:
      "Messages and replies are saved for up to 1 day after the chat starts.",
    retentionDays:
      "Messages and replies are saved for up to {days} days after the chat starts.",
    review:
      "Only authorized LIT Lab staff may review chats for safety, security or support.",
    otherHost:
      "See this service’s privacy policy for how it uses, stores and reviews chats.",
    you: "You:",
    assistant: "AskLIT:",
    notSent: "(not sent)",
    preferenceError:
      "Could not save your sharing preference. Check it after reopening.",
    opening: "Opening AskLIT…",
    openFailed: "Could not open AskLIT · Retry",
    sharing: "Details sent with your message",
    preview: "Preview optional details",
    conflict: "Chat changed in another tab. Reload the page to continue.",
    expired: "The previous conversation expired. Start a new chat.",
    expiredPreference: "Chat expired. Could not save your sharing preference.",
    loading: "Loading conversation…",
    unsupported:
      "History unavailable. Check that this server supports embedded chat.",
    resumeFailed: "Could not resume. Reopen to retry.",
    confirmClear:
      "Delete the AskLIT conversation? Sharing will stay off if you turned it off.",
    cleared: "Conversation cleared.",
    resetFailed:
      "Chat cleared on AskLIT, but your saved chat connection couldn’t be removed. Try Clear chat again before leaving.",
    clearFailed: "Could not clear the conversation. Try again.",
    thinking: "Thinking…",
    limit:
      "This chat has reached its question limit. Clear chat to start over.",
    waiting: "Still waiting for an answer. Try again shortly.",
    rejected:
      "This server rejected the message. Check the shared details or try without sharing.",
    failed: "Could not get an answer. Please try again.",
    updating: "Updating screen details…",
    screenFailed: "Could not load this screen. Reload the details to continue.",
  };

  function shell() {
    const host = document.createElement("div");
    host.className = "asklit-widget";
    const root = host.attachShadow({ mode: "open" });
    root.innerHTML = `
      <style>
        :host{all:initial;position:fixed;bottom:max(16px,env(safe-area-inset-bottom));right:16px;
          z-index:1040;color:#173248;font:16px/1.45 system-ui,sans-serif}
        *{box-sizing:border-box} [hidden]{display:none!important}
        button,textarea{font:inherit}button,summary{cursor:pointer}
        button{border:0;border-radius:24px;background:#075c58;color:white;font-weight:600;padding:10px 17px}
        button:disabled{opacity:.6;cursor:wait}
        :focus-visible{outline:3px solid #884603;outline-offset:2px}
        header :focus-visible, #launch:focus-visible{outline:3px solid #ffca70;box-shadow:0 0 0 6px #083e42}
        .speaker{position:absolute;clip-path:inset(50%);width:1px;height:1px;overflow:hidden}
        #launch,section{box-shadow:0 6px 32px #132c4740}
        section{display:flex;flex-direction:column;width:min(390px,100vw - 32px);
          height:min(610px,100dvh - 48px);background:white;border:1px solid #cedbdc;
          border-radius:20px;overflow:hidden}
        header,form{display:flex;align-items:center;gap:10px;padding:12px 16px}
        header{background:#083e42;color:white}strong{flex:1;font-size:19px}
        button,summary,label{overflow-wrap:anywhere}
        #launch{max-width:calc(100vw - 32px)}
        header button{background:transparent;font-size:14px;padding:7px}
        #privacy{background:#edf6f5;padding:6px 16px;font-size:14px;max-height:40%;overflow:auto}
        label{display:flex;align-items:flex-start;gap:6px;font-weight:600;cursor:pointer}
        input{flex:none;margin:2px 0;width:18px;height:18px}a{color:#075c58}
        @media(min-height:521px) and (max-width:520px){#privacy{max-height:48%}}
        summary{color:#075c58;text-decoration:underline;font-size:13px;padding:3px 0}
        #preview{margin-top:8px}pre{margin:4px 0;white-space:pre-wrap;overflow-wrap:anywhere;font:inherit}
        #log{flex:1;overflow:auto;padding:0 16px}
        p{white-space:pre-wrap;overflow-wrap:anywhere;padding:12px;border-radius:14px;background:#f1f4f7;margin:12px 20px 12px 0}
        .user{background:#d6f1eb;margin:12px 0 12px 20px}
        #status,#screen-status{font-size:14px;padding:0 16px}
        footer{color:#435d68;font-size:13px;text-align:center;padding:5px 12px 0;border-top:1px solid #dde6ea;max-height:15%;overflow:auto;overflow-wrap:anywhere}
        footer[hidden]+form{border-top:1px solid #dde6ea}
        footer:not([hidden])+form{padding-top:5px}
        textarea{flex:1;min-width:0;border:1px solid #758692;border-radius:12px;padding:10px;resize:none}
        @media(max-width:520px){:host(.open){bottom:0;right:0}section{width:100vw;height:85dvh;border-radius:20px 20px 0 0;padding-bottom:env(safe-area-inset-bottom)}}
        @media(max-height:520px){#privacy{max-height:25%;padding:6px 12px}header,form{padding:5px 10px}textarea{height:46px}#log{min-height:60px}section{overflow:auto}}
      </style>
      <button id="launch" aria-live="polite" aria-expanded="false" aria-controls="panel" data-text="launch"></button>
      <section id="panel" role="dialog" data-aria="chat" hidden>
        <header><strong>AskLIT</strong><button id="clear" data-text="clear"></button><button id="close" data-aria="minimizeChat" data-text="minimize"></button></header>
        <div id="privacy">
          <label><input type="checkbox"> <span data-text="share"></span></label>
          <div id="notice" hidden data-text="notice"></div>
          <details>
            <summary data-text="privacy"></summary>
            <span data-text="provider"></span>
            <div id="retention"></div>
            <span data-text="replies"></span>
            <span data-text="mistakes"></span>
            <nav data-aria="policies">
              <a id="terms" target="_blank" rel="noopener noreferrer" data-text="terms"></a> ·
              <a id="policy" target="_blank" rel="noopener noreferrer" data-text="policy"></a>
            </nav>
            <div id="preview">
              <span data-text="stopSharing"></span>
              <div><b id="preview-title"></b></div>
              <pre></pre>
            </div>
          </details>
        </div>
        <div id="log" role="log" data-aria="messages"></div>
        <div role="status" id="status"></div>
        <div role="status" id="screen-status"></div>
        <button id="retry" hidden data-text="retry"></button>
        <footer id="footer" hidden></footer>
        <form><textarea data-aria="message" maxlength="8000" rows="2" required></textarea><button data-text="send"></button></form>
      </section>`;
    document.body.append(host);
    return { host, root };
  }

  // Defer host configuration and access to saved credentials until the first click.
  function launcher(start, strings = {}) {
    let text = { ...english, ...strings };
    const { host, root } = shell();
    const button = root.querySelector("#launch");
    let state = "launch";
    button.textContent = text[state];
    root.addEventListener("keydown", (event) => event.stopPropagation());
    button.onclick = async () => {
      button.disabled = true;
      state = "opening";
      button.textContent = text[state];
      try {
        await start();
        host.remove();
      } catch {
        button.disabled = false;
        state = "openFailed";
        button.textContent = text[state];
        if (host.isConnected) button.focus();
      }
    };
    return {
      setLanguage(strings) {
        text = { ...english, ...strings };
        button.textContent = text[state];
      },
      destroy: () => host.remove(),
    };
  }

  function mount({
    baseUrl,
    botId,
    profile = "",
    strings = {},
    footer = "",
    retentionDays = null,
    litLabPolicy,
    consent = "opt-in",
    session = null,
    saveSession: persist = async () => {},
    context = null,
  }) {
    const url = new URL(baseUrl);
    if (
      url.protocol !== "https:" &&
      !(
        url.protocol === "http:" &&
        ["localhost", "127.0.0.1", "[::1]"].includes(url.hostname)
      )
    ) {
      throw new Error("Use HTTPS for AskLIT outside localhost.");
    }
    const origin = url.origin;
    const initialShare = session?.share ?? consent === "notice";
    if (!session?.id) session = null;
    const lifetime = new AbortController();
    const { host, root } = shell();
    const el = (selector) => root.querySelector(selector);
    const lab = litLabPolicy ?? origin === "https://asklit.suffolklitlab.org";
    const days = retentionDays ?? (lab ? 7 : null);
    let text = english;
    function setStatus(key, node = status) {
      if (key) node.dataset.text = key;
      else delete node.dataset.text;
      node.textContent = key ? text[key] : "";
    }
    function setLanguage(strings, footer) {
      text = { ...english, ...strings };
      for (const node of root.querySelectorAll("[data-text]"))
        node.textContent = text[node.dataset.text];
      for (const node of root.querySelectorAll("[data-aria]"))
        node.setAttribute("aria-label", text[node.dataset.aria]);
      input.placeholder = text.placeholder;
      el("#footer").textContent = footer || "";
      el("#footer").hidden = !footer;
      if (footer) input.setAttribute("aria-describedby", "footer");
      else input.removeAttribute("aria-describedby");
      const period =
        Number.isSafeInteger(days) && days > 0
          ? days === 1
            ? text.retentionDay
            : text.retentionDays.replaceAll("{days}", String(days))
          : "";
      el("#retention").textContent = (
        lab ? [text.noTraining, period, text.review] : [period, text.otherHost]
      )
        .filter(Boolean)
        .join(" ");
      updatePreviewTitle();
    }
    el("#terms").href = origin + "/terms";
    el("#policy").href = origin + "/privacy";
    const launch = el("#launch"),
      panel = el("section"),
      log = el("#log");
    const status = el("#status"),
      input = el("textarea"),
      share = el("input");
    let busy = false,
      restored = !session,
      destroyed = false,
      pending = false;
    let conflict = false;
    async function saveSession(value) {
      try {
        await persist(value);
      } catch (error) {
        if (error?.code === "session_changed") conflict = true;
        throw error;
      }
    }
    share.checked = initialShare;
    function describe(data) {
      if (!data) return "";
      const lines = [
        data.interview,
        data.jurisdiction,
        data.language,
        data.question_id,
        data.question,
        data.subquestion,
        data.guidance,
      ];
      for (const field of data.fields || []) {
        lines.push(
          [field.label, field.type, ...(field.choices || [])]
            .filter(Boolean)
            .join(" · "),
        );
      }
      for (const [label, answer] of Object.entries(data.answers || {})) {
        lines.push(label + " — " + answer);
      }
      return lines.filter(Boolean).join("\n");
    }
    function setContext(next) {
      context = next;
      pending = false;
      lock(busy);
      el("pre").textContent = describe(next);
      el("#preview").hidden = el("label").hidden = !next;
      el("#retry").hidden = true;
      setStatus("", el("#screen-status"));
      updatePreviewTitle();
    }
    function updatePreviewTitle() {
      el("#notice").hidden = !share.checked || !context;
      el("#preview-title").textContent = share.checked
        ? text.sharing
        : text.preview;
    }
    setLanguage(strings, footer);
    setContext(context);
    function lock(value) {
      busy = value;
      if (conflict) {
        setStatus("conflict");
        el("form button").disabled =
          share.disabled =
          el("#clear").disabled =
            true;
        return;
      }
      el("form button").disabled = value || pending || !restored;
      share.disabled = el("#clear").disabled = value || pending;
    }
    function append(role, content, sources = []) {
      const p = document.createElement("p");
      p.className = role;
      const speaker = document.createElement("span");
      speaker.className = "speaker";
      speaker.dataset.text = role === "user" ? "you" : "assistant";
      speaker.textContent = text[speaker.dataset.text];
      p.append(speaker, " ", content);
      for (const source of sources || []) {
        const link = document.createElement("a");
        link.textContent = source.title || source.filename;
        if (/^https?:\/\//i.test(source.url)) {
          link.href = source.url;
          link.target = "_blank";
          link.rel = "noopener noreferrer";
        }
        p.append(document.createElement("br"), link);
      }
      log.append(p);
      log.scrollTop = log.scrollHeight;
      return p;
    }
    async function request(path, method = "GET", body) {
      const controller = new AbortController();
      const cancel = () => controller.abort();
      if (destroyed) throw new Error("Chat closed");
      lifetime.signal.addEventListener("abort", cancel, { once: true });
      const timer = setTimeout(cancel, 120000);
      try {
        const headers = {};
        if (body) headers["Content-Type"] = "application/json";
        if (session) headers.Authorization = "Bearer " + session.token;
        const response = await fetch(origin + "/api/public/" + path, {
          signal: controller.signal,
          method,
          headers,
          body: JSON.stringify(body),
          credentials: "omit",
          referrerPolicy: "no-referrer",
          cache: "no-store",
          redirect: "error",
        });
        if (!response.ok) {
          const data = await response.json().catch(() => ({}));
          throw Object.assign(new Error("Chat request failed"), {
            status: response.status,
            code: data.code,
            expired:
              response.status === 404 &&
              data.detail === "Conversation not found or expired.",
          });
        }
        return response.status === 204 ? null : await response.json();
      } finally {
        clearTimeout(timer);
        lifetime.signal.removeEventListener("abort", cancel);
      }
    }
    const path = () => "conversations/" + encodeURIComponent(session.id);
    // A connection may fail after the server has already answered.
    let retryTurn = null;
    input.oninput = () => {
      retryTurn = null;
    };
    async function reset(explicit = false) {
      if (destroyed) return;
      retryTurn = null;
      session = null;
      restored = true;
      log.replaceChildren();
      if (explicit) {
        input.value = "";
        share.checked = share.checked && consent === "notice";
      }
      // A preference change must never resume a paused screen.
      updatePreviewTitle();
      await saveSession(
        explicit && share.checked ? null : { share: share.checked },
      );
    }
    async function expire() {
      setStatus("expired");
      try {
        await reset();
      } catch {
        setStatus("expiredPreference");
      }
    }
    async function open() {
      launch.hidden = true;
      panel.hidden = false;
      host.classList.add("open");
      launch.setAttribute("aria-expanded", "true");
      input.focus();
      if (restored || busy) return;
      lock(true);
      setStatus("loading");
      try {
        const data = await request(path() + "/history");
        if (destroyed) return;
        if (data.bot_id !== botId) throw new Error("Wrong assistant");
        for (const message of data.messages)
          append(message.role, message.content);
        restored = true;
        setStatus("");
      } catch (error) {
        if (destroyed) return;
        if (error.expired) await expire();
        else setStatus(error.status === 404 ? "unsupported" : "resumeFailed");
      } finally {
        lock(false);
      }
    }
    function close() {
      el("details").open = false;
      panel.hidden = true;
      host.classList.remove("open");
      launch.hidden = false;
      launch.setAttribute("aria-expanded", "false");
      launch.focus();
    }
    launch.onclick = open;
    el("#close").onclick = close;
    root.addEventListener("keydown", (event) => {
      // Host pages such as Docassemble use Enter to submit their own form.
      if (event.key === "Enter") event.stopPropagation();
      if (event.key === "Escape" && !event.isComposing && !panel.hidden) {
        event.stopPropagation();
        close();
      }
    });
    share.onchange = async () => {
      updatePreviewTitle();
      if (session) session.share = share.checked;
      lock(true);
      try {
        await saveSession(session || { share: share.checked });
        if (status.dataset.text === "preferenceError") setStatus("");
      } catch {
        setStatus("preferenceError");
      } finally {
        lock(false);
      }
    };
    el("#clear").onclick = async () => {
      if (busy || !confirm(text.confirmClear)) return;
      lock(true);
      try {
        if (session) {
          try {
            await request(path(), "DELETE");
          } catch (error) {
            if (!error.expired) throw error;
          }
        }
        try {
          await reset(true);
          setStatus("cleared");
        } catch {
          setStatus("resetFailed");
        }
      } catch {
        setStatus("clearFailed");
      } finally {
        lock(false);
      }
    };
    input.onkeydown = (event) => {
      if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
        event.preventDefault();
        el("form").requestSubmit();
      }
    };
    el("form").onsubmit = async (event) => {
      event.preventDefault();
      const message = input.value.trim();
      if (conflict || busy || pending || !restored || !message) return;
      const snapshot = share.checked ? context : null;
      const signature = JSON.stringify([message, snapshot]);
      const request_id =
        retryTurn?.signature === signature
          ? retryTurn.id
          : (crypto.randomUUID?.() ??
            Array.from(crypto.getRandomValues(new Uint8Array(16)), (n) =>
              n.toString(16).padStart(2, "0"),
            ).join(""));
      el("details").open = false;
      retryTurn = null;
      const body = { message, request_id };
      if (snapshot) body.context = snapshot;
      lock(true);
      input.value = "";
      const sent = append("user", message);
      setStatus("thinking");
      try {
        if (!session) {
          const result = await request(
            "bots/" + encodeURIComponent(botId) + "/conversations",
            "POST",
            { profile },
          );
          if (destroyed) return;
          session = {
            id: result.id,
            token: result.token,
            share: share.checked,
          };
          try {
            await saveSession(session);
          } catch (error) {
            if (!destroyed) await request(path(), "DELETE").catch(() => {});
            session = null;
            throw error;
          }
        }
        if (destroyed) return;
        try {
          const result = await request(path() + "/messages", "POST", body);
          if (destroyed) return;
          append("assistant", result.answer, result.sources);
        } catch (error) {
          if (
            !error.status ||
            error.code === "turn_pending" ||
            error.status >= 502
          )
            retryTurn = { signature, id: request_id };
          throw error;
        }
        setStatus("");
      } catch (error) {
        if (destroyed) return;
        if (session && error.expired) await expire();
        else
          setStatus(
            error.status === 429 && error.code === "turn_limit"
              ? "limit"
              : error.code === "turn_pending"
                ? "waiting"
                : error.status === 422
                  ? "rejected"
                  : "failed",
          );
        if (!input.value) {
          input.value = message;
          sent.remove();
        } else if (sent.isConnected) {
          const note = document.createElement("span");
          note.dataset.text = "notSent";
          note.textContent = text.notSent;
          sent.append(" ", note);
        }
      } finally {
        lock(false);
      }
    };
    return {
      setContext,
      setLanguage,
      open,
      close,
      pause() {
        pending = true;
        if (root.activeElement === el("#retry")) input.focus();
        setStatus("", el("#screen-status"));
        el("pre").textContent = text.updating;
        el("#retry").hidden = true;
        lock(busy);
      },
      refreshFailed(retry) {
        const button = el("#retry");
        button.hidden = false;
        button.onclick = retry;
        setStatus("screenFailed", el("#screen-status"));
        el("pre").textContent = "";
      },
      destroy() {
        destroyed = true;
        lifetime.abort();
        host.remove();
      },
    };
  }
  window.AskLIT = { mount, launcher };
})();
