// Standalone text chat for public AskLIT bots. The host owns session storage.
(() => {
  "use strict";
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
        button:focus-visible,summary:focus-visible,textarea:focus-visible{outline:3px solid #dc851b;outline-offset:2px}
        #launch,section{box-shadow:0 6px 32px #132c4740}
        section{display:flex;flex-direction:column;width:min(390px,100vw - 32px);
          height:min(610px,100dvh - 48px);background:white;border:1px solid #cedbdc;
          border-radius:20px;overflow:hidden}
        header,form{display:flex;align-items:center;gap:10px;padding:12px 16px}
        header{background:#083e42;color:white}strong{flex:1;font-size:19px}
        header button{background:transparent;font-size:14px;padding:7px}
        #privacy{background:#edf6f5;padding:12px 16px;font-size:14px;max-height:40%;overflow:auto}
        summary{font-weight:600}pre{white-space:pre-wrap;overflow-wrap:anywhere;font:inherit}
        input{width:18px;height:18px;vertical-align:middle}
        #log{flex:1;overflow:auto;padding:0 16px}
        p{white-space:pre-wrap;overflow-wrap:anywhere;padding:12px;border-radius:14px;background:#f1f4f7;margin:12px 20px 12px 0}
        .user{background:#d6f1eb;margin:12px 0 12px 20px}
        #status{font-size:14px;padding:0 16px}
        form{border-top:1px solid #dde6ea}textarea{flex:1;min-width:0;border:1px solid #758692;border-radius:12px;padding:10px;resize:none}
        @media(max-width:520px){:host(.open){bottom:0;right:0}section{width:100vw;height:85dvh;border-radius:20px 20px 0 0;padding-bottom:env(safe-area-inset-bottom)}}
      </style>
      <button id="launch" aria-expanded="false" aria-controls="panel">AskLIT · Need help?</button>
      <section id="panel" role="dialog" aria-label="AskLIT chat" hidden>
        <header><strong>AskLIT</strong><button id="clear">Clear chat</button><button id="close" aria-label="Minimize chat">Minimize</button></header>
        <div id="privacy">
          AI can make mistakes. Your messages and shared details go to AskLIT and its AI providers.
          Replies may repeat details in saved chat.
          <details><summary>What will be shared?</summary><pre></pre></details>
          <label><input type="checkbox"> Share this and future screens’ question and selected answers</label>
        </div>
        <div id="log" role="log" aria-label="Chat messages"></div>
        <div role="status" id="status"></div>
        <form><textarea aria-label="Message" maxlength="8000" rows="2" placeholder="Ask a question…" required></textarea><button>Send</button></form>
      </section>`;
    document.body.append(host);
    return { host, root };
  }

  // Defer host configuration and access to saved credentials until the first click.
  function launcher(start) {
    const { host, root } = shell();
    const button = root.querySelector("#launch");
    root.addEventListener("keydown", (event) => event.stopPropagation());
    button.onclick = async () => {
      button.disabled = true;
      button.textContent = "Opening AskLIT…";
      try {
        await start();
        host.remove();
      } catch {
        button.disabled = false;
        button.textContent = "Could not open AskLIT · Retry";
      }
    };
    return { destroy: () => host.remove() };
  }

  function mount({
    baseUrl,
    botId,
    profile = "",
    consent = "opt-in",
    session = null,
    saveSession = async () => {},
    context = null,
  }) {
    const origin = new URL(baseUrl).origin;
    const { host, root } = shell();
    const el = (selector) => root.querySelector(selector);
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
    share.checked = session?.share ?? consent === "notice";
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
      el("details").hidden = el("label").hidden = !next;
      el("summary").textContent = share.checked
        ? "Details sent with your message"
        : "Preview optional details";
    }
    setContext(context);
    function lock(value) {
      busy = value;
      el("form button").disabled = value || pending || !restored;
      share.disabled = el("#clear").disabled = value || pending;
    }
    function append(role, text, sources = []) {
      const p = document.createElement("p");
      p.className = role;
      p.setAttribute("aria-label", role === "user" ? "You" : "AskLIT");
      p.textContent = text;
      for (const source of sources) {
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
      const headers = {};
      if (body) headers["Content-Type"] = "application/json";
      if (session) headers.Authorization = "Bearer " + session.token;
      const response = await fetch(origin + "/api/public/" + path, {
        method,
        headers,
        body: JSON.stringify(body),
        credentials: "omit",
        referrerPolicy: "no-referrer",
        cache: "no-store",
        redirect: "error",
      });
      if (!response.ok)
        throw Object.assign(new Error("Chat request failed"), {
          status: response.status,
        });
      return response.json();
    }
    const path = () => "conversations/" + encodeURIComponent(session.id);
    async function reset() {
      session = null;
      restored = true;
      log.replaceChildren();
      input.value = "";
      share.checked = consent === "notice";
      setContext(context);
      await saveSession(null);
    }
    async function open() {
      launch.hidden = true;
      panel.hidden = false;
      host.classList.add("open");
      launch.setAttribute("aria-expanded", "true");
      input.focus();
      if (restored || busy) return;
      lock(true);
      status.textContent = "Loading conversation…";
      try {
        const data = await request(path() + "/history");
        if (data.bot_id !== botId) throw new Error("Wrong assistant");
        for (const message of data.messages)
          append(message.role, message.content);
        restored = true;
        status.textContent = "";
      } catch (error) {
        status.textContent = "Could not resume. Reopen to retry.";
        if (error.status === 404) {
          status.textContent =
            "The previous conversation expired. Start a new chat.";
          await reset();
        }
      } finally {
        lock(false);
      }
    }
    function close() {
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
      event.stopPropagation();
      if (event.key === "Escape" && !panel.hidden) {
        close();
      }
    });
    share.onchange = async () => {
      setContext(context);
      if (!session) return;
      session.share = share.checked;
      lock(true);
      try {
        await saveSession(session);
      } catch {
        status.textContent =
          "Could not save your sharing preference. Check it after reopening.";
      } finally {
        lock(false);
      }
    };
    el("#clear").onclick = async () => {
      if (busy || !confirm("Delete the AskLIT conversation and reset sharing?"))
        return;
      lock(true);
      try {
        if (session) {
          try {
            await request(path(), "DELETE");
          } catch (error) {
            if (error.status !== 404) throw error;
          }
        }
        await reset();
        status.textContent = "Conversation cleared.";
      } catch {
        status.textContent = "Could not clear the conversation. Try again.";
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
      if (busy || pending || !restored || !message) return;
      const body = { message, request_id: crypto.randomUUID() };
      if (share.checked && context) body.context = context;
      lock(true);
      input.value = "";
      const sent = append("user", message);
      status.textContent = "Thinking…";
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
            session = null;
            throw error;
          }
        }
        if (destroyed) return;
        const result = await request(path() + "/messages", "POST", body);
        append("assistant", result.answer, result.sources);
        status.textContent = "";
      } catch (error) {
        if (session && error.status === 404) await reset();
        status.textContent =
          error.status === 404
            ? "Chat unavailable or expired. Please try again."
            : "Could not get an answer. Please try again.";
        if (!input.value) {
          input.value = message;
          sent.remove();
        } else append("assistant", "Message failed.");
      } finally {
        lock(false);
      }
    };
    return {
      setContext,
      open,
      close,
      pause() {
        pending = true;
        lock(busy);
      },
      destroy() {
        destroyed = true;
        host.remove();
      },
    };
  }
  window.AskLIT = { mount, launcher };
})();
