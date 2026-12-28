/* PC に書く: ブックマークレット（このタブの上に、Kindle のペンで書く）。
   pcpen.html が下の ROOM（Kindle のコード）と RELAY（中継）の印を入れ替えて javascript: の URL にする。
   もう一度押すと、線を隠す・出すを切り替える。右下の札の × で終わる。
   やりとりは windows/pcpen/README.md と同じ（中継 workers/pcpen を通す）。 */
(function () {
  if (window.__m5pcpen) { window.__m5pcpen.toggle(); return; }
  var ROOM = "__ROOM__", RELAY = "__RELAY__";
  var COLORS = ["rgba(32,32,32,1)", "rgba(229,57,53,1)", "rgba(30,99,214,1)", "rgba(255,214,0,0.43)"];
  var WIDTHS = [2.5, 5, 10], MARKER = 26, Z = 2147483647;
  var order = [], byId = {}, cur = null, cursor = null, shown = true, kshown = true, ws = null, alive = true;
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

  function send(line) { if (ws && ws.readyState === 1) ws.send(line + "\n"); }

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
      case "G": break; /* このタブの画面はまだ送れない */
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
    if (!alive) return;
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
      cursor = null; redraw();
      if (alive) { status("切れました。つなぎ直しています（" + ROOM + "）"); setTimeout(connect, 3000); }
    };
    ws.onerror = function () { status("つなげません（サイトの設定で止められているかもしれません）"); };
  }

  function stop() {
    alive = false;
    try { ws && ws.close(); } catch (e) { /* もう閉じている */ }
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
