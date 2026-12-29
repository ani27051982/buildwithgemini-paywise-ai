import { readFileSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const indexHtml = readFileSync(
  resolve(dirname(fileURLToPath(import.meta.url)), "../../frontend/static/index.html"),
  "utf8",
);
const bodyHtml = indexHtml
  .match(/<body[^>]*>([\s\S]*)<\/body>/)[1]
  .replace(/<script[\s\S]*?<\/script>/g, "");

const flush = async () => {
  for (let i = 0; i < 5; i += 1) {
    await new Promise((r) => setImmediate(r));
  }
};

function reply(body, status = 200) {
  const raw = typeof body === "string" ? body : JSON.stringify(body);
  return { status, ok: status < 400, text: async () => raw, json: async () => JSON.parse(raw) };
}

const ADA = { id: "ada", name: "Ada Member", roles: ["member"], signIn: true };

/* Opens the page. `me` is how the server answers the question who is signed in. */
async function openPage(me = reply(ADA)) {
  document.body.innerHTML = bodyHtml;
  vi.resetModules();
  if (me instanceof Error) fetch.mockRejectedValueOnce(me);
  else fetch.mockResolvedValueOnce(me);
  await import("../../frontend/static/app.js");
  await flush();
}

const byId = (id) => document.getElementById(id);
const click = async (id) => { byId(id).click(); await flush(); };

async function send(message, response) {
  if (response instanceof Error) fetch.mockRejectedValueOnce(response);
  else if (response) fetch.mockResolvedValueOnce(response);
  document.getElementById("input").value = message;
  document.getElementById("form").dispatchEvent(new Event("submit", { cancelable: true }));
  await flush();
  const bubbles = document.querySelectorAll(".msg.agent .bubble");
  return bubbles[bubbles.length - 1];
}

const surface = (root, components) => [
  { kind: "a2ui", data: { beginRendering: { surfaceId: "s", root } } },
  { kind: "a2ui", data: { surfaceUpdate: { surfaceId: "s", components } } },
];
const comp = (id, component) => ({ id, component });

describe("PayWise chat UI", () => {
  beforeEach(async () => {
    globalThis.fetch = vi.fn();
    sessionStorage.clear();
    document.cookie = "XSRF-TOKEN=; max-age=0";
    await openPage();
    fetch.mockClear();
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("ignores an empty message", async () => {
    await send("   ");

    expect(fetch).not.toHaveBeenCalled();
    expect(document.querySelectorAll(".msg")).toHaveLength(0);
  });

  it("posts the message and shows a placeholder until the reply arrives", async () => {
    let release;
    fetch.mockReturnValueOnce(new Promise((r) => (release = r)));

    const pending = send("  show bills  ");
    await flush();

    const user = document.querySelector(".msg.user .bubble");
    expect(user.textContent).toBe("show bills");
    expect(document.getElementById("input").value).toBe("");
    const agent = document.querySelector(".msg.agent .bubble");
    expect(agent.textContent).toBe("…");
    expect(fetch).toHaveBeenCalledWith("/api/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ message: "show bills" }),
    });

    release(reply({ parts: [{ kind: "text", text: "You have 2 bills." }, { text: "Untyped part" }] }));
    await pending;
    await flush();

    expect(agent.textContent).toBe("You have 2 bills.\nUntyped part");
    expect(agent.classList.contains("rich")).toBe(false);
  });

  it("goes on with the conversation that the agent named, for the same person only", async () => {
    const sent = () => JSON.parse(fetch.mock.calls.at(-1)[1].body).conversation;
    const ok = (conversation) => reply({ parts: [{ kind: "text", text: "ok" }], conversation });

    await send("one", ok("chat-1"));
    expect(sent()).toBeUndefined();
    await openPage(); // reload of the same tab
    await send("two", ok("chat-1"));
    expect(sent()).toBe("chat-1");

    await openPage(reply({ ...ADA, id: "bob" })); // another person in the same tab
    await send("three", ok(null));
    expect(sent()).toBeUndefined();
  });

  it("sends the value of the gateway's cookie with a message", async () => {
    document.cookie = "XSRF-TOKEN=abc-123";
    await send("hi", reply({ parts: [] }));
    expect(fetch.mock.calls[0][1].headers["X-XSRF-TOKEN"]).toBe("abc-123");
  });

  it("sends what an example button says", async () => {
    fetch.mockResolvedValueOnce(reply({ parts: [{ kind: "text", text: "ok" }] }));
    const chip = document.querySelector(".example-chip");
    expect(chip.textContent).toContain("pending invoices");

    chip.click();
    await flush();

    expect(JSON.parse(fetch.mock.calls[0][1].body).message).toBe("Show my pending invoices");
  });

  it("renders an A2UI card with every supported component", async () => {
    const parts = surface("card", [
      comp("card", { Card: { child: "col" } }),
      comp("col", {
        Column: {
          children: {
            explicitList: ["title", "sub", "body", "row", "div", "img", "badimg", "hlist", "vlist", "mystery", 42],
          },
        },
      }),
      comp("title", { Text: { text: { literalString: "Invoices" }, usageHint: "h2" } }),
      comp("sub", { Text: { text: "Due soon", usageHint: "caption" } }),
      comp("body", { Text: { text: { path: "/bound" } } }),
      comp("row", { Row: { distribution: "spaceBetween", children: { explicitList: ["label", "icon"] } } }),
      comp("label", { Text: { text: { literalString: "Acme" }, usageHint: "BODY" } }),
      comp("icon", { Icon: { name: { literalString: "locationOn" } } }),
      comp("div", { Divider: {} }),
      comp("img", { Image: { url: { literalString: "/api/receipts/receipt_1.png" }, alt: "Receipt" } }),
      comp("badimg", { Image: { src: "receipt_1.png" } }),
      comp("hlist", { List: { direction: "horizontal", children: { explicitList: ["icon2"] } } }),
      comp("icon2", { Icon: { name: "credit Card" } }),
      comp("vlist", { List: { children: { explicitList: ["plainrow"] } } }),
      comp("plainrow", { Row: {} }),
      comp("mystery", { Table: {} }),
    ]);

    const bubble = await send("card please", reply({ parts }));

    expect(bubble.classList.contains("rich")).toBe(true);
    const card = bubble.querySelector(":scope > .a2card");
    const col = card.querySelector(":scope > .a2col");
    const kids = [...col.children];
    expect(kids.map((k) => k.className)).toEqual([
      "a2text a2-h2",
      "a2text a2-caption",
      "a2text",
      "a2row between",
      "a2divider",
      "a2img",
      "a2row",
      "a2col",
    ]);
    expect(kids[0].textContent).toBe("Invoices");
    expect(kids[1].textContent).toBe("Due soon");
    expect(kids[2].textContent).toBe("");
    expect(kids[3].children[0].textContent).toBe("Acme");
    expect(kids[3].children[1].className).toBe("material-symbols-outlined");
    expect(kids[3].children[1].textContent).toBe("location_on");
    expect(kids[5].getAttribute("src")).toBe("/api/receipts/receipt_1.png");
    expect(kids[5].alt).toBe("Receipt");
    expect(kids[6].children[0].textContent).toBe("credit_card");
    expect(kids[7].children[0].className).toBe("a2row");
  });

  it("uses an empty alt text and no title when they are missing", async () => {
    const parts = surface("img", [comp("img", { Image: { url: "/api/receipts/y.jpg" } })]);

    const bubble = await send("img", reply({ parts }));

    expect(bubble.querySelector("img").alt).toBe("");
    expect(bubble.querySelector("img").getAttribute("src")).toBe("/api/receipts/y.jpg");
  });

  it("loads no picture from another site, which could carry what is in the chat there", async () => {
    for (const url of ["https://evil.example/p.png?d=250", "//evil.example/api/receipts/a.png", "/api/receipts/a.png?x", "/api/receipts/../me.png"]) {
      const bubble = await send("img", reply({ parts: surface("c", [comp("c", { Card: { child: "i" } }), comp("i", { Image: { url } })]) }));
      expect(bubble.querySelector("img")).toBeNull();
    }
  });

  it("turns the address of a receipt or video into a link", async () => {
    const video = "/api/receipts/payment_summary_1.mp4";
    const bubble = await send("video", reply({ parts: [{ kind: "text", text: `Here: ${video}. And /api/receipts/r.png` }] }));

    expect(bubble.textContent).toBe("Here: Open the video. And Open the receipt");
    const links = [...bubble.querySelectorAll("a")];
    expect(links.map((a) => a.getAttribute("href"))).toEqual([video, "/api/receipts/r.png"]);

    const card = await send("card", reply({ parts: surface("t", [comp("t", { Text: { text: video } })]) }));
    expect(card.querySelector(".a2text a").getAttribute("href")).toBe(video);
  });

  it("infers root components when beginRendering names no valid root", async () => {
    const parts = surface("missing", [
      comp("a", { Card: { child: "b" } }),
      comp("b", { Text: { text: "inside" } }),
      comp("c", { Text: { text: "second root" } }),
      comp("d", "not an object"),
      comp("e", { Column: null }),
      { id: "f" },
      null,
    ]);

    const bubble = await send("roots", reply({ parts }));

    const roots = [...bubble.children].map((n) => n.className);
    expect(roots).toEqual(["a2card", "a2text", "a2col"]);
    expect(bubble.textContent).toBe("insidesecond root");
  });

  it("guards against component cycles", async () => {
    const parts = surface("loop", [comp("loop", { Card: { children: { explicitList: ["loop"] } } })]);

    const bubble = await send("cycle", reply({ parts }));

    expect(bubble.querySelectorAll(".a2card")).toHaveLength(1);
  });

  it("falls back to the text values when no component can be drawn", async () => {
    // The only root is an unsupported Table, so its Text children are never drawn.
    const parts = [
      { kind: "a2ui", data: { beginRendering: { root: 7 } } },
      {
        kind: "a2ui",
        data: {
          surfaceUpdate: {
            components: [
              comp("t", { Table: { children: { explicitList: ["x", "y"] } } }),
              comp("x", { Text: { text: { literalString: "Total: $265" } } }),
              comp("y", { Text: { text: "Due Friday" } }),
              "bad",
            ],
          },
        },
      },
    ];

    const bubble = await send("fallback", reply({ parts }));

    expect(bubble.classList.contains("rich")).toBe(true);
    expect(bubble.textContent).toBe("Total: $265\nDue Friday");
  });

  it("says when a card has no content at all", async () => {
    const parts = [
      { kind: "a2ui", data: { beginRendering: { root: "none" } } },
      { kind: "a2ui", data: { surfaceUpdate: {} } },
      { kind: "a2ui", data: { deleteSurface: {} } },
      { kind: "a2ui" },
      null,
    ];

    const bubble = await send("empty card", reply({ parts }));

    expect(bubble.textContent).toBe("(no card content)");
  });

  it("shows text and a card together", async () => {
    const parts = [
      { kind: "text", text: "Here you go:" },
      ...surface("t", [comp("t", { Text: { text: "Card body" } })]),
    ];

    const bubble = await send("both", reply({ parts }));

    expect(bubble.children[0].textContent).toBe("Here you go:");
    expect(bubble.children[1].textContent).toBe("Card body");
  });

  it("says when the reply is empty", async () => {
    expect((await send("a", reply({ parts: [] }))).textContent).toBe("(no response)");
    expect((await send("c", reply({ parts: [{ kind: "text" }] }))).textContent).toBe("(no response)");
  });

  it("shows readable errors", async () => {
    const shown = async (answer) => (await send("hi", answer)).textContent;

    expect(await shown(reply({ detail: "Try again shortly." }, 502))).toBe("Try again shortly.");
    expect(await shown(reply("<h1>Bad gateway</h1>", 502))).toBe("The server gave no answer (HTTP 502).");
    expect(await shown(reply({}))).toBe("The server gave no answer (HTTP 200).");
    expect(await shown(reply("", 429))).toBe("That was a lot of messages. Wait a minute and try again.");
    expect(await shown(new Error("Failed to fetch"))).toBe("Failed to fetch");
    expect(byId("chat").hidden).toBe(false);
  });

  it("asks to sign in again when the session has ended, and keeps the message", async () => {
    await send("pay inv_101", reply({}, 401));

    expect(byId("gate").hidden).toBe(false);
    expect(byId("sign-in").hidden).toBe(false);
    expect(byId("input").value).toBe("pay inv_101");
  });

  it("keeps a running conversation log", async () => {
    await send("one", reply({ parts: [{ kind: "text", text: "1" }] }));
    await send("two", reply({ parts: [{ kind: "text", text: "2" }] }));

    const messages = [...document.querySelectorAll("#log .msg")].map(
      (m) => `${m.className}:${m.textContent}`,
    );
    expect(messages).toEqual(["msg user:one", "msg agent:1", "msg user:two", "msg agent:2"]);
  });
});

describe("Who is signed in", () => {
  beforeEach(() => {
    globalThis.fetch = vi.fn();
    sessionStorage.clear();
  });

  it("offers to sign in when nobody is", async () => {
    await openPage(reply({ detail: "Sign in first" }, 401));

    expect(byId("gate-text").textContent).toBe("Sign in to see your invoices.");
    expect(byId("sign-in").hidden).toBe(false);
    expect(byId("sign-in").getAttribute("href")).toBe("/auth/sign-in?returnTo=/");
    expect(byId("chat").hidden).toBe(true);
    expect(byId("sign-out").hidden).toBe(true);
  });

  it("opens the chat for a member", async () => {
    await openPage();

    expect(byId("chat").hidden).toBe(false);
    expect(byId("gate").hidden).toBe(true);
    expect(byId("who").textContent).toBe("Ada Member");
    expect(byId("sign-out").hidden).toBe(false);
    expect(byId("notice").hidden).toBe(true);
  });

  it("says so when sign-in is off", async () => {
    await openPage(reply({ id: "local", name: "Local user", roles: ["member"], signIn: false }));

    expect(byId("notice").hidden).toBe(false);
    expect(byId("sign-out").hidden).toBe(true);
    expect(byId("chat").hidden).toBe(false);
  });

  it("tells somebody without the role whom to ask", async () => {
    await openPage(reply({ ...ADA, name: "Nora", roles: [] }));

    expect(byId("gate-text").textContent).toContain("Welcome, Nora. Your account isn't a member yet.");
    expect(byId("sign-in").hidden).toBe(true);
    expect(byId("sign-out").hidden).toBe(false);
  });

  it("offers another try when the server or Keycloak is away", async () => {
    await openPage(new Error("Failed to fetch"));
    expect(byId("gate-text").textContent).toBe("PayWise can't be reached right now.");

    fetch.mockResolvedValueOnce(reply({ detail: "Sign-in is not available right now." }, 503));
    await click("retry");
    expect(byId("gate-text").textContent).toBe("Sign-in is not available right now.");
    fetch.mockResolvedValueOnce(reply({}, 500));
    await click("retry");
    expect(byId("gate-text").textContent).toBe("PayWise can't be reached right now.");

    fetch.mockResolvedValueOnce(reply(ADA));
    await click("retry");
    expect(byId("chat").hidden).toBe(false);
  });

  it("signs out and leaves nothing for the next person", async () => {
    document.cookie = "XSRF-TOKEN=abc-123";
    await openPage();
    await send("my secret", reply({ parts: [{ kind: "text", text: "kept" }], conversation: "chat-1" }));

    fetch.mockResolvedValueOnce(reply({ signedOutEverywhere: true }));
    await click("sign-out");

    expect(fetch).toHaveBeenLastCalledWith("/auth/sign-out", { method: "POST", headers: { "X-XSRF-TOKEN": "abc-123" } });
    expect(byId("gate-text").textContent).toBe("You are signed out.");
    expect(byId("log").textContent + byId("who").textContent).toBe("");
    expect(sessionStorage).toHaveLength(0);
    expect(byId("chat").hidden).toBe(true);
  });

  it("says when the sign-in page could not be told, and when signing out failed", async () => {
    await openPage();
    fetch.mockRejectedValueOnce(new Error("offline"));
    await click("sign-out");
    expect(byId("who").textContent).toBe("Signing out did not work. Try again.");
    expect(byId("chat").hidden).toBe(false);

    fetch.mockResolvedValueOnce(reply({ signedOutEverywhere: false }));
    await click("sign-out");
    expect(byId("gate-text").textContent).toContain("close the browser too");
  });

  it("counts a session that had ended by itself as signed out", async () => {
    await openPage();
    fetch.mockResolvedValueOnce(reply({}, 401));
    await click("sign-out");
    expect(byId("gate-text").textContent).toBe("You are signed out.");
  });
});
