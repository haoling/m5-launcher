/* PC に書く: ブックマークレット（このタブの上に、Kindle のペンで書く）。
   pcpen.html が下の ROOM（Kindle のコード）と RELAY（中継）の印を入れ替えて javascript: の URL にする。
   もう一度押すと、線を隠す・出すを切り替える。右下の札の × で終わる。
   やりとりは windows/pcpen/README.md と同じ。Wi-Fi があれば中継 workers/pcpen を通す（コードが要る）。
   札の［BT］で Bluetooth（Chrome の Web Bluetooth。Kindle の「M5 PC Pen xxxx」）に切り替えられる（Wi-Fi が無くてよい）。
   札の［映］でこのタブを撮れるようにすると、Kindle の［映す］でこのタブの画面が Kindle に出る（Bluetooth は 15 秒に 1 回）。 */
(function () {
  if (window.__m5pcpen) { window.__m5pcpen.toggle(); return; }
  var ROOM = "__ROOM__", RELAY = "__RELAY__";
  var COLORS = ["rgba(32,32,32,1)", "rgba(229,57,53,1)", "rgba(30,99,214,1)", "rgba(255,214,0,0.43)"];
  var WIDTHS = [2.5, 5, 10], MARKER = 26, Z = 2147483647;
  var NUS = "6e400001-b5a3-f393-e0a9-e50e24dcca9e", NUS_RX = "6e400002-b5a3-f393-e0a9-e50e24dcca9e",
    NUS_TX = "6e400003-b5a3-f393-e0a9-e50e24dcca9e";
  var order = [], byId = {}, cur = null, cursor = null, shown = true, kshown = true, ws = null, alive = true;
  var bt = null, btq = [], btBusy = false, btChunk = 180, btBuf = "", dec = new TextDecoder();
  var cap = null, capVideo = null, lastThumb = null;
  var dpr = window.devicePixelRatio || 1;

  var cv = document.createElement("canvas");
  cv.style.cssText = "position:fixed;left:0;top:0;width:100vw;height:100vh;pointer-events:none;z-index:" + Z + ";";
  var tag = document.createElement("div");
  tag.style.cssText = "position:fixed;right:12px;bottom:12px;z-index:" + Z + ";font:13px/1.4 system-ui,sans-serif;" +
    "background:#222;color:#fff;border-radius:8px;padding:6px 10px;box-shadow:0 2px 8px rgba(0,0,0,.3);display:flex;gap:8px;align-items:center;";
  var label = document.createElement("span");
  function btn(t, title, fn) {
    var b = document.createElement("button");
    b.textContent = t;
    b.title = title;
    b.style.cssText = "all:unset;cursor:pointer;padding:0 4px;color:#fff;";
    b.onclick = fn;
    tag.appendChild(b);
    return b;
  }
  tag.appendChild(label);
  btn("消", "線を全部消す（Kindle で戻せます）", function () { send("C"); });
  var capBtn = btn("映", "このタブを Kindle に映せるようにする（ブラウザが画面の共有を確かめます）", function () { capture(); });
  if (navigator.bluetooth) btn("BT", "Bluetooth で Kindle とつなぐ（Wi-Fi が無くてもよい。Chrome だけ）", function () { btConnect(); });
  var eye = btn("隠", "線を隠す・出す", function () { toggle(); });
  btn("×", "終わる", function () { stop(); });
  document.documentElement.appendChild(cv);
  document.documentElement.appendChild(tag);
  var g = cv.getContext("2d");

  function status(t) { label.textContent = "✎ " + t; }

  function size() {
    dpr = window.devicePixelRatio || 1;
    cv.width = Math.round(innerWidth * dpr);
    cv.height = Math.round(innerHeight * dpr);
    redraw();
  }

  function sendSize() {
    send("S " + Math.round(innerWidth * dpr) + " " + Math.round(innerHeight * dpr) + " " +
      (location.host || "ブラウザ").replace(/\s/g, ""));
  }

  function send(line) {
    if (bt) btSend(new TextEncoder().encode(line + "\n"));
    else if (ws && ws.readyState === 1) ws.send(line + "\n");
  }

  /* ---- Bluetooth（Kindle は Nordic UART Service。こちらから RX に書き、TX の通知で受け取る） */
  function btSend(bytes) {
    for (var i = 0; i < bytes.length; i += 4096) btq.push(bytes.subarray(i, i + 4096));
    btPump();
  }
  function btPump() {
    if (btBusy || !bt || !btq.length) return;
    btBusy = true;
    var b = btq[0], n = Math.min(btChunk, b.length), part = b.subarray(0, n);
    bt.rx.writeValueWithoutResponse(part).then(function () {
      if (n >= b.length) btq.shift(); else btq[0] = b.subarray(n);
      btBusy = false; btPump();
    }, function (e) {
      btBusy = false;
      if (!bt) return;
      if (btChunk > 20) { btChunk = 20; btPump(); return; } /* 1 回に送れる長さが短い相手 */
      status("Bluetooth で送れません: " + e.message);
    });
  }
  function btConnect() {
    status("Bluetooth の Kindle を選んでください");
    var dev;
    navigator.bluetooth.requestDevice({ filters: [{ namePrefix: "M5 PC Pen" }, { services: [NUS] }], optionalServices: [NUS] })
      .then(function (d) {
        dev = d;
        status(d.name + " につないでいます");
        d.addEventListener("gattserverdisconnected", btLost);
        return d.gatt.connect();
      })
      .then(function (srv) { return srv.getPrimaryService(NUS); })
      .then(function (svc) { return Promise.all([svc.getCharacteristic(NUS_RX), svc.getCharacteristic(NUS_TX)]); })
      .then(function (c) {
        c[1].addEventListener("characteristicvaluechanged", function (ev) {
          btBuf += dec.decode(ev.target.value, { stream: true });
          var i;
          while ((i = btBuf.indexOf("\n")) >= 0) { var l = btBuf.slice(0, i); btBuf = btBuf.slice(i + 1); if (l) apply(l); }
        });
        return c[1].startNotifications().then(function () { return c; });
      })
      .then(function (c) {
        bt = { dev: dev, rx: c[0] };
        btq = []; btBuf = ""; btChunk = 180; lastThumb = null;
        try { ws && ws.close(); } catch (e) { /* もう閉じている */ }
        ws = null;
        status(dev.name + " と Bluetooth でつながっています");
        sendSize();
      })
      .catch(function (e) {
        status("Bluetooth でつなげません: " + e.message);
        if (dev && dev.gatt.connected) dev.gatt.disconnect();
        if (!bt && ROOM && !ws) setTimeout(connect, 1000);
      });
  }
  function btLost() {
    if (!bt) return;
    bt = null; btq = []; btBusy = false;
    cursor = null; redraw();
    status("Bluetooth が切れました（［BT］でつなぎ直せます）");
    if (alive && ROOM) setTimeout(connect, 2000);
  }

  /* ---- このタブの画面を撮る（Kindle の［映す］の「G <幅> <高さ> <強制> <カラー>」に「I」＋JPEG で答える） */
  function capture() {
    if (cap) { cap.getTracks().forEach(function (t) { t.stop(); }); cap = null; capBtn.style.color = "#fff"; return; }
    if (!navigator.mediaDevices || !navigator.mediaDevices.getDisplayMedia) { status("このブラウザでは画面を撮れません"); return; }
    navigator.mediaDevices.getDisplayMedia({ video: { displaySurface: "browser" }, audio: false, preferCurrentTab: true,
      selfBrowserSurface: "include" })
      .then(function (st) {
        cap = st; lastThumb = null;
        capVideo = document.createElement("video");
        capVideo.muted = true; capVideo.srcObject = st; capVideo.play();
        capBtn.style.color = "#7cf";
        st.getVideoTracks()[0].addEventListener("ended", function () { cap = null; capBtn.style.color = "#fff"; });
      })
      .catch(function (e) { status("画面を撮れません: " + e.message); });
  }
  function frame(a) {
    if (!cap || !capVideo || !capVideo.videoWidth) return;
    var w = Math.max(16, Math.min(4096, +a[1])), h = Math.max(16, Math.min(4096, +a[2])), force = a[3] === "1", color = a[4] === "1";
    var c = document.createElement("canvas");
    c.width = w; c.height = h;
    var x = c.getContext("2d");
    if (!color) x.filter = "grayscale(1)";
    x.drawImage(capVideo, 0, 0, w, h);
    /* 前に送ったときから変わっていなければ送らない（小さく縮めて比べる） */
    var t = document.createElement("canvas");
    t.width = 64; t.height = 36;
    var tx = t.getContext("2d");
    tx.drawImage(c, 0, 0, 64, 36);
    var px = tx.getImageData(0, 0, 64, 36).data, diff = 0;
    if (lastThumb) for (var i = 0; i < px.length; i += 4) if (Math.abs(px[i] - lastThumb[i]) + Math.abs(px[i + 1] - lastThumb[i + 1]) > 24) diff++;
    if (!force && lastThumb && diff < 3) return;
    lastThumb = px;
    c.toBlob(function (b) {
      b.arrayBuffer().then(function (ab) {
        var jpg = new Uint8Array(ab);
        if (bt) {
          var head = new TextEncoder().encode("I " + jpg.length + "\n"), all = new Uint8Array(head.length + jpg.length);
          all.set(head); all.set(jpg, head.length);
          btSend(all);
        } else if (ws && ws.readyState === 1) ws.send(ab);
      });
    }, "image/jpeg", bt ? 0.55 : 0.8);
  }

  function wAt(s, i) {
    var p = i < s.pr.length ? s.pr[i] : 1;
    return Math.max(1, WIDTHS[s.w] * (cv.height / 1080) * (0.35 + 0.65 * p));
  }

  function drawStroke(s) {
    var n = s.pts.length, W = cv.width, H = cv.height;
    if (!n) return;
    g.lineCap = "round";
    g.lineJoin = "round";
    g.strokeStyle = g.fillStyle = COLORS[s.c];
    if (s.c === 3) {
      var mw = MARKER * (H / 1080) * (1 + 0.5 * s.w);
      g.lineWidth = mw;
      g.beginPath();
      g.moveTo(s.pts[0][0] * W, s.pts[0][1] * H);
      for (var k = 1; k < n; k++) g.lineTo(s.pts[k][0] * W, s.pts[k][1] * H);
      if (n === 1) g.lineTo(s.pts[0][0] * W + 0.01, s.pts[0][1] * H);
      g.stroke();
      return;
    }
    if (n === 1) {
      var r = wAt(s, 0) / 2;
      g.beginPath();
      g.arc(s.pts[0][0] * W, s.pts[0][1] * H, r, 0, 7);
      g.fill();
      return;
    }
    for (var i = 1; i < n; i++) {
      g.lineWidth = (wAt(s, i - 1) + wAt(s, i)) / 2;
      g.beginPath();
      g.moveTo(s.pts[i - 1][0] * W, s.pts[i - 1][1] * H);
      g.lineTo(s.pts[i][0] * W, s.pts[i][1] * H);
      g.stroke();
    }
  }

  var pending = false;
  function redraw() {
    if (pending) return;
    pending = true;
    requestAnimationFrame(function () {
      pending = false;
      g.clearRect(0, 0, cv.width, cv.height);
      for (var i = 0; i < order.length; i++) if (!order[i].hidden) drawStroke(order[i]);
      if (cursor) {
        var x = cursor[0] * cv.width, y = cursor[1] * cv.height;
        var r = Math.max(8, (cursor[2] === 2 ? 30 : 11) * cv.height / 1080);
        g.lineWidth = 4 * dpr / 2;
        g.strokeStyle = "rgba(255,255,255,.8)";
        g.beginPath(); g.arc(x, y, r, 0, 7); g.stroke();
        g.lineWidth = 2;
        g.strokeStyle = cursor[2] === 2 ? "rgba(90,90,90,.9)" : COLORS[cursor[3]].replace(/[\d.]+\)$/, "0.9)");
        g.beginPath(); g.arc(x, y, r, 0, 7); g.stroke();
      }
    });
  }

  function apply(line) {
    var a = line.split(" "), f = function (v) { return (+v) / 10000; };
    switch (a[0]) {
      case "Y": status(a[1] === "1" ? "Kindle とつながっています（" + ROOM + "）" : "Kindle を待っています（" + ROOM + "）"); break;
      case "H": status(a.slice(1).join(" ") + " とつながっています"); sendSize(); break;
      case "Z": order = []; byId = {}; cur = null; break;
      case "B":
        var s = { id: +a[1], c: Math.min(3, Math.max(0, +a[2])), w: Math.min(2, Math.max(0, +a[3])), pts: [], pr: [], hidden: false };
        if (byId[s.id]) order.splice(order.indexOf(byId[s.id]), 1);
        byId[s.id] = s; order.push(s); cur = s;
        break;
      case "P":
        if (cur) for (var i = 1; i + 2 < a.length; i += 3) { cur.pts.push([f(a[i]), f(a[i + 1])]); cur.pr.push(f(a[i + 2])); }
        break;
      case "E": cur = null; break;
      case "X": case "R":
        for (var j = 1; j < a.length; j++) if (byId[+a[j]]) byId[+a[j]].hidden = a[0] === "X";
        break;
      case "O": cursor = +a[3] > 0 ? [f(a[1]), f(a[2]), +a[3], +(a[4] || 0)] : null; break;
      case "V": kshown = a[1] !== "0"; vis(); break;
      case "W": save(); break;
      case "G": frame(a); return;
      default: return;
    }
    redraw();
  }

  function save() {
    /* ブラウザからはページの見た目を撮れないので、線だけ（背景は透明）をダウンロードに保存する */
    var name = "pcpen-" + new Date().toISOString().replace(/[-:T]/g, "").slice(0, 14) + "-lines.png";
    var c2 = document.createElement("canvas");
    c2.width = cv.width; c2.height = cv.height;
    var keep = g; g = c2.getContext("2d");
    for (var i = 0; i < order.length; i++) if (!order[i].hidden) drawStroke(order[i]);
    g = keep;
    c2.toBlob(function (b) {
      var u = URL.createObjectURL(b), l = document.createElement("a");
      l.href = u; l.download = name; document.body.appendChild(l); l.click(); l.remove();
      setTimeout(function () { URL.revokeObjectURL(u); }, 5000);
      send("K " + name + "（ブラウザからは線だけ）");
    });
  }

  function vis() { cv.style.display = shown && kshown ? "" : "none"; eye.textContent = shown ? "隠" : "出"; }
  function toggle() { shown = !shown; vis(); }

  function connect() {
    if (!alive || bt) return;
    if (!ROOM) { status(navigator.bluetooth ? "［BT］で Kindle とつないでください" : "コードが入っていません"); return; }
    status("中継につないでいます（" + ROOM + "）");
    try { ws = new WebSocket(RELAY + "/ws?role=pc&room=" + encodeURIComponent(ROOM)); }
    catch (e) { status("つなげません: " + e.message); return; }
    ws.onopen = function () { sendSize(); };
    ws.onmessage = function (ev) {
      /* 1 メッセージは行の切れ目で終わる（最後の改行は無いこともある） */
      if (typeof ev.data !== "string") return;
      var lines = ev.data.split("\n");
      for (var i = 0; i < lines.length; i++) if (lines[i]) apply(lines[i]);
    };
    ws.onclose = function () {
      if (bt) return; /* Bluetooth に切り替えた */
      cursor = null; redraw();
      if (alive) { status("切れました。つなぎ直しています（" + ROOM + "）"); setTimeout(connect, 3000); }
    };
    ws.onerror = function () { status("つなげません（サイトの設定で止められているかもしれません）"); };
  }

  function stop() {
    alive = false;
    try { ws && ws.close(); } catch (e) { /* もう閉じている */ }
    if (bt) { var d = bt.dev; bt = null; try { d.gatt.disconnect(); } catch (e) { /* もう切れている */ } }
    if (cap) cap.getTracks().forEach(function (t) { t.stop(); });
    cv.remove(); tag.remove();
    removeEventListener("resize", onResize);
    delete window.__m5pcpen;
  }

  var rt = 0;
  function onResize() { size(); clearTimeout(rt); rt = setTimeout(sendSize, 300); }
  addEventListener("resize", onResize);
  window.__m5pcpen = { toggle: toggle, stop: stop };
  size();
  connect();
})();
