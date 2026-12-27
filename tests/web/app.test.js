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
  return { status, text: async () => raw };
}

async function startChat() {
  document.body.innerHTML = bodyHtml;
  vi.resetModules();
  await import("../../frontend/static/app.js");
}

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
    await startChat();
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
    expect(fetch).toHaveBeenCalledWith("/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        message: "show bills",
        user_id: sessionStorage.getItem("paywise-conversation"),
      }),
    });

    release(reply({ parts: [{ kind: "text", text: "You have 2 bills." }, { text: "Untyped part" }] }));
    await pending;
    await flush();

    expect(agent.textContent).toBe("You have 2 bills.\nUntyped part");
    expect(agent.classList.contains("rich")).toBe(false);
  });

  it("sends one random conversation ID per tab, also after a reload", async () => {
    const sentId = () => JSON.parse(fetch.mock.calls.at(-1)[1].body).user_id;
    const ok = () => reply({ parts: [{ kind: "text", text: "ok" }] });

    await send("one", ok());
    const first = sentId();
    await startChat(); // reload of the same tab
    await send("two", ok());
    expect(sentId()).toBe(first);

    sessionStorage.clear(); // another visitor
    await startChat();
    await send("three", ok());

    expect(first).toMatch(/^[0-9a-f]{32}$/);
    expect(sentId()).toMatch(/^[0-9a-f]{32}$/);
    expect(sentId()).not.toBe(first);
  });

  it("asks for what each example button says", async () => {
    const calls = [...document.querySelectorAll(".example-chip")].map((b) => [
      b.textContent,
      b.getAttribute("onclick"),
    ]);

    expect(calls[0][0]).toContain("pending invoices");
    expect(calls[0][1]).toContain("pending invoices");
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
      comp("img", { Image: { url: { literalString: "https://cdn.example/r.png" }, alt: "Receipt" } }),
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
    expect(kids[5].getAttribute("src")).toBe("https://cdn.example/r.png");
    expect(kids[5].alt).toBe("Receipt");
    expect(kids[6].children[0].textContent).toBe("credit_card");
    expect(kids[7].children[0].className).toBe("a2row");
  });

  it("uses an empty alt text and no title when they are missing", async () => {
    const parts = surface("img", [comp("img", { Image: { url: "http://x/y.png" } })]);

    const bubble = await send("img", reply({ parts }));

    expect(bubble.querySelector("img").alt).toBe("");
    expect(bubble.querySelector("img").getAttribute("src")).toBe("http://x/y.png");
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
    expect((await send("b", reply({}))).textContent).toBe("(no response)");
    expect((await send("c", reply({ parts: [{ kind: "text" }] }))).textContent).toBe("(no response)");
  });

  it("shows a readable error for a non-JSON server reply", async () => {
    const bubble = await send("hi", reply("Internal Server Error", 500));

    expect(bubble.textContent).toBe(
      "Error: Server returned non-JSON (HTTP 500). Internal Server Error",
    );
  });

  it("shows network failures", async () => {
    const bubble = await send("hi", new Error("Failed to fetch"));

    expect(bubble.textContent).toBe("Error: Failed to fetch");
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
