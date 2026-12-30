// PC に書く の中継。部屋（Kindle が決めたコード）ごとに Durable Object を 1 つ持ち、
// Kindle（role=kindle、1 台）とブラウザ（role=pc、いくつでも）の WebSocket をつなぐ。
//
//   GET /ws?room=<コード>&role=kindle|pc   （WebSocket に切り替える）
//
// - Kindle からのメッセージは、部屋のブラウザ全部へ。ブラウザからのメッセージは Kindle へ（中身は見ない）
// - 相手がつながった・切れたときは、Kindle へ「J <人数>」（今つながっているブラウザの数）を送る
// - ブラウザには、Kindle がいれば「Y 1」、いなければ「Y 0」を送る
// やりとりの中身は windows/pcpen/README.md（1 メッセージに 1 行以上。画面の絵はバイナリのメッセージ）

const ROOM_RE = /^[A-Za-z0-9]{6,32}$/;

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    if (url.pathname === "/") {
      return new Response("m5-pcpen relay\n", { headers: { "content-type": "text/plain; charset=utf-8" } });
    }
    if (url.pathname !== "/ws") return new Response("not found\n", { status: 404 });
    const room = url.searchParams.get("room") || "";
    const role = url.searchParams.get("role");
    if (!ROOM_RE.test(room) || (role !== "kindle" && role !== "pc")) {
      return new Response("bad room or role\n", { status: 400 });
    }
    if (request.headers.get("Upgrade")?.toLowerCase() !== "websocket") {
      return new Response("websocket only\n", { status: 426 });
    }
    const stub = env.ROOM.get(env.ROOM.idFromName(room.toUpperCase()));
    return stub.fetch(request);
  },
};

export class Room {
  constructor(state) {
    this.state = state;
  }

  async fetch(request) {
    const role = new URL(request.url).searchParams.get("role");
    const pair = new WebSocketPair();
    const [client, server] = Object.values(pair);
    if (role === "kindle") {
      // Kindle は 1 台だけ。前のつながりは閉じる
      for (const ws of this.state.getWebSockets("kindle")) {
        try { ws.close(4000, "replaced"); } catch (e) { /* もう閉じている */ }
      }
    }
    this.state.acceptWebSocket(server, [role]);
    if (role === "kindle") {
      server.send("J " + this.pcs().length);
      this.toPcs("Y 1");
    } else {
      server.send("Y " + (this.kindle() ? 1 : 0));
      this.toKindle("J " + this.pcs().length);
    }
    return new Response(null, { status: 101, webSocket: client });
  }

  kindle() {
    return this.state.getWebSockets("kindle")[0] || null;
  }

  pcs() {
    return this.state.getWebSockets("pc");
  }

  toKindle(msg) {
    const k = this.kindle();
    if (k) try { k.send(msg); } catch (e) { /* 切れかけ */ }
  }

  toPcs(msg) {
    for (const ws of this.pcs()) {
      try { ws.send(msg); } catch (e) { /* 切れかけ */ }
    }
  }

  webSocketMessage(ws, msg) {
    const role = this.state.getTags(ws)[0];
    if (role === "kindle") this.toPcs(msg);
    else this.toKindle(msg);
  }

  webSocketClose(ws) {
    this.left(ws);
  }

  webSocketError(ws) {
    this.left(ws);
  }

  left(ws) {
    const role = this.state.getTags(ws)[0];
    try { ws.close(1000, "bye"); } catch (e) { /* もう閉じている */ }
    if (role === "kindle") {
      if (!this.state.getWebSockets("kindle").some((k) => k !== ws)) this.toPcs("Y 0");
    } else {
      this.toKindle("J " + this.pcs().filter((p) => p !== ws).length);
    }
  }
}
