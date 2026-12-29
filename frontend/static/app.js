const log = document.getElementById("log");
const form = document.getElementById("form");
const input = document.getElementById("input");

/* ----------------------------------------------------------------------------
 * Who is signed in. The gateway keeps the tokens; this page only gets a cookie that scripts
 * can't read. Without a gateway, on your own computer, there is no sign-in and a banner says so.
 * -------------------------------------------------------------------------- */
const gate = document.getElementById("gate");
const gateText = document.getElementById("gate-text");
const signInLink = document.getElementById("sign-in");
const retry = document.getElementById("retry");
const chat = document.getElementById("chat");
const who = document.getElementById("who");
const signOutButton = document.getElementById("sign-out");
const notice = document.getElementById("notice");

// Each person has a conversation of their own in this tab. The agent names it with its first
// reply and opens it for that person only.
let conversationKey = "";

/* What the page says in place of the chat. `offer` is the way on: "sign-in", "retry" or none. */
function closeChat(text, offer) {
  gateText.textContent = text;
  signInLink.hidden = offer !== "sign-in";
  retry.hidden = offer !== "retry";
  chat.hidden = true;
  gate.hidden = false;
}

async function openChat() {
  let res, me;
  try {
    res = await fetch("/api/me");
    me = await res.json();
  } catch {
    return closeChat("PayWise can't be reached right now.", "retry");
  }
  if (res.status === 401) return closeChat("Sign in to see your invoices.", "sign-in");
  if (!res.ok) return closeChat(me.detail || "PayWise can't be reached right now.", "retry");
  who.textContent = me.signIn ? me.name : "";
  signOutButton.hidden = !me.signIn;
  if (!me.roles.includes("member"))
    return closeChat(`Welcome, ${me.name}. Your account isn't a member yet. Ask whoever invited you.`);
  notice.hidden = me.signIn;
  conversationKey = "paywise-conversation:" + me.id;
  gate.hidden = true;
  chat.hidden = false;
  input.focus();
}

// The gateway answers a change only when its own cookie comes back in this header, which
// another site can't do. Without a gateway there is no cookie and no header.
function forgeryHeader() {
  const token = /(?:^|; )XSRF-TOKEN=([^;]+)/.exec(document.cookie);
  return token ? { "X-XSRF-TOKEN": token[1] } : {};
}

function forget() {   // nothing of one person stays for the next one
  sessionStorage.clear();
  log.textContent = "";
  who.textContent = "";
  signOutButton.hidden = true;
}

signOutButton.addEventListener("click", async () => {
  let res, done;
  try {
    res = await fetch("/auth/sign-out", { method: "POST", headers: forgeryHeader() });
    done = res.ok ? await res.json() : {};
  } catch {
    res = { ok: false };
  }
  // 401: the session had ended by itself.
  if (!res.ok && res.status !== 401) { who.textContent = "Signing out did not work. Try again."; return; }
  forget();
  closeChat(done.signedOutEverywhere === false
    ? "You are signed out here, but the sign-in page could not be told. On a shared computer, close the browser too."
    : "You are signed out.", "sign-in");
});
retry.addEventListener("click", openChat);

for (const chip of document.querySelectorAll(".example-chip")) {
  chip.addEventListener("click", () => {
    input.value = chip.dataset.say;
    form.dispatchEvent(new Event("submit", { cancelable: true }));
  });
}

function el(tag, cls, text) { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; }

function bubble(who) {
  const m = el("div", "msg " + who);
  const b = el("div", "bubble");
  m.appendChild(b); log.appendChild(m); log.scrollTop = log.scrollHeight;
  return b;
}

/* ----------------------------------------------------------------------------
 * A2UI mini-renderer (v0.8 Basic Catalog subset).
 * Renders Card / Column / Row / Text / Divider / List / Image / Icon.
 * Anything else falls back to plain text (see renderReply). All text goes in via
 * textContent and images are the person's own receipts, so agent output can't inject HTML
 * or call another site.
 * -------------------------------------------------------------------------- */

// Receipts live on this site, and the server checks whose they are. A picture from anywhere
// else could carry what's in the chat to another site in its address, so it isn't loaded.
const RECEIPT = /\/api\/receipts\/[\w.-]+\.(?:png|jpg|mp4)/;

// Text, with the address of a receipt or video turned into a link that opens it.
function textNode(tag, cls, text) {
  const e = el(tag, cls);
  let rest = text;
  for (let found; (found = RECEIPT.exec(rest)); rest = rest.slice(found.index + found[0].length)) {
    e.append(rest.slice(0, found.index));
    const a = el("a", null, found[0].endsWith(".mp4") ? "Open the video" : "Open the receipt");
    a.href = found[0]; a.target = "_blank"; a.rel = "noopener";
    e.append(a);
  }
  e.append(rest);
  return e;
}

// A "bound value" is usually {literalString: "..."}; we only support literals.
function boundStr(v) {
  if (v == null) return "";
  if (typeof v === "string") return v;
  if (typeof v.literalString === "string") return v.literalString;
  return "";
}

// child ids of a component's props: single `child` and/or `children.explicitList`.
function childIds(props) {
  const ids = [];
  if (props && typeof props.child === "string") ids.push(props.child);
  const ch = props && props.children;
  if (ch && Array.isArray(ch.explicitList)) for (const c of ch.explicitList) if (typeof c === "string") ids.push(c);
  return ids;
}

// A2UI icon names are camelCase (locationOn); Material Symbols wants snake_case.
function iconName(n) { return String(n || "").replace(/([a-z0-9])([A-Z])/g, "$1_$2").replace(/\s+/g, "_").toLowerCase(); }

function buildNode(id, comps, seen) {
  if (!id || seen.has(id)) return null;   // missing / cycle guard
  seen.add(id);
  const spec = comps[id];
  if (!spec || typeof spec !== "object") return null;
  const type = Object.keys(spec)[0];
  const props = spec[type] || {};
  const kids = () => childIds(props).map(cid => buildNode(cid, comps, seen)).filter(Boolean);

  switch (type) {
    case "Card": {
      const d = el("div", "a2card"); kids().forEach(n => d.appendChild(n)); return d;
    }
    case "Column":
    case "List": {
      const horizontal = type === "List" && props.direction === "horizontal";
      const d = el("div", horizontal ? "a2row" : "a2col"); kids().forEach(n => d.appendChild(n)); return d;
    }
    case "Row": {
      const d = el("div", "a2row" + (props.distribution === "spaceBetween" ? " between" : ""));
      kids().forEach(n => d.appendChild(n)); return d;
    }
    case "Text": {
      const t = textNode("div", "a2text", boundStr(props.text));
      const hint = String(props.usageHint || "body").toLowerCase();
      if (["h1", "h2", "h3", "h4", "h5", "h6"].includes(hint)) t.classList.add("a2-" + hint);
      else if (hint === "caption") t.classList.add("a2-caption");
      return t;
    }
    case "Divider":
      return el("hr", "a2divider");
    case "Image": {
      const src = boundStr(props.url || props.src);
      if (RECEIPT.exec(src)?.[0] !== src) return null;
      const img = el("img", "a2img"); img.src = src; img.alt = boundStr(props.alt) || ""; return img;
    }
    case "Icon": {
      const s = el("span", "material-symbols-outlined"); s.textContent = iconName(boundStr(props.name) || props.name); return s;
    }
    default:
      return null;   // unknown component -> skipped (text fallback covers content)
  }
}

// Render one or more A2UI messages (beginRendering + surfaceUpdate) into `container`.
// Returns true if anything was drawn.
function renderSurface(messages, container) {
  const comps = {};
  const roots = [];
  for (const m of messages) {
    if (m.beginRendering && typeof m.beginRendering.root === "string") roots.push(m.beginRendering.root);
    const su = m.surfaceUpdate;
    if (su && Array.isArray(su.components)) for (const c of su.components) if (c && c.id && c.component) comps[c.id] = c.component;
  }
  let rootIds = roots.filter(r => comps[r]);
  if (rootIds.length === 0) {   // no valid root given -> infer un-referenced components
    const referenced = new Set();
    for (const id in comps) { const spec = comps[id]; childIds(spec[Object.keys(spec)[0]] || {}).forEach(c => referenced.add(c)); }
    rootIds = Object.keys(comps).filter(id => !referenced.has(id));
  }
  let drew = false;
  for (const rid of rootIds) { const node = buildNode(rid, comps, new Set()); if (node) { container.appendChild(node); drew = true; } }
  return drew;
}

// Fallback: pull every Text value out of the messages as plain text.
function flattenText(messages) {
  const out = [];
  for (const m of messages) {
    const su = m.surfaceUpdate;
    if (su && Array.isArray(su.components)) for (const c of su.components) if (c && c.component && c.component.Text) out.push(boundStr(c.component.Text.text));
  }
  return out.join("\n").trim();
}

function renderReply(b, parts) {
  b.textContent = "";   // clear the "…" placeholder
  const texts = parts.filter(p => p && (p.kind === "text" || (!p.kind && p.text))).map(p => p.text || "");
  const a2ui = parts.filter(p => p && p.kind === "a2ui" && p.data).map(p => p.data);

  const textStr = texts.join("\n").trim();
  if (textStr) b.appendChild(textNode("div", null, textStr));

  if (a2ui.length) {
    b.classList.add("rich");
    if (!renderSurface(a2ui, b)) b.appendChild(el("div", null, flattenText(a2ui) || "(no card content)"));
  }
  if (!b.childNodes.length) b.textContent = "(no response)";
  log.scrollTop = log.scrollHeight;
}

// The server returns { parts: [{kind:"text",text} | {kind:"a2ui",data}], conversation }, or
// { detail } with an error status. The gateway in front of it answers errors the same way.
form.addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const text = input.value.trim();
  if (!text) return;
  bubble("user").textContent = text;
  input.value = "";
  const b = bubble("agent"); b.textContent = "…";
  const conversation = sessionStorage.getItem(conversationKey) || undefined;
  try {
    const res = await fetch("/api/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json", ...forgeryHeader() },
      body: JSON.stringify({ message: text, conversation }),
    });
    // Read as text first, then parse: a proxy on the way may answer with a page of its own.
    const raw = await res.text();
    let data;
    try { data = JSON.parse(raw); } catch { data = {}; }
    if (res.status === 401) {
      b.textContent = "Your sign-in has ended. This message wasn't sent.";
      input.value = text;
      return closeChat("Your sign-in has ended.", "sign-in");
    }
    if (res.status === 429) throw new Error("That was a lot of messages. Wait a minute and try again.");
    if (!res.ok || !data.parts) throw new Error(data.detail || `The server gave no answer (HTTP ${res.status}).`);
    if (data.conversation) sessionStorage.setItem(conversationKey, data.conversation);
    renderReply(b, data.parts);
  } catch (e) {
    b.textContent = e.message;
  }
});

openChat();
