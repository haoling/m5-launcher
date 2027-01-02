// 色つきスリザーリンクの解き手。各マスは「輪の内か外か」を持ち、
// 2マスの関係（同じ側=0 / 反対側=1）だけを積み上げて解く。線 = 隣り合う2マスが反対側。
class Slither {
  constructor(h, w, clues, colors, easy = false) { // easy: 線と×と色だけを手がかりにする（離れたマスの関係を覚えない）
    // clues: 数字 or -1 / colors: 0=なし,1..k
    this.h = h; this.w = w; this.clues = clues; this.colors = colors;
    const O = this.OUT = h * w, cell = (r, c) => r < 0 || c < 0 || r >= h || c >= w ? O : r * w + c;
    this.edges = []; // {a,b: 両側のマス, u,v: 両端の点}
    const V = (r, c) => r * (w + 1) + c, E = (a, b, u, v) => this.edges.push({ a, b, u, v });
    for (let r = 0; r <= h; r++) for (let c = 0; c < w; c++) E(cell(r - 1, c), cell(r, c), V(r, c), V(r, c + 1));
    for (let r = 0; r < h; r++) for (let c = 0; c <= w; c++) E(cell(r, c - 1), cell(r, c), V(r, c), V(r + 1, c));
    this.around = []; for (let r = 0; r < h; r++) for (let c = 0; c < w; c++) this.around.push([cell(r, c), cell(r - 1, c), cell(r, c + 1), cell(r + 1, c), cell(r, c - 1)]);
    this.corners = []; for (let r = 0; r <= h; r++) for (let c = 0; c <= w; c++) this.corners.push([cell(r - 1, c - 1), cell(r - 1, c), cell(r, c), cell(r, c - 1)]);
    this.easy = easy; this.adj = new Set(this.edges.flatMap(e => [e.a * 1000 + e.b, e.b * 1000 + e.a]));
    this.nv = (h + 1) * (w + 1);
  }
  start() {
    const s = { p: new Int16Array(this.OUT + 1).map((_, i) => i), q: new Uint8Array(this.OUT + 1), bad: false }, first = {};
    this.colors.forEach((k, i) => { if (k) { if (k in first) this.join(s, first[k], i, 0); else first[k] = i; } });
    const ks = this.reps = Object.values(first); if (ks.length === 2) this.join(s, ks[0], ks[1], 1); // ルール: 2色なら必ず反対側
    return s;
  }
  clone(s) { return { p: s.p.slice(), q: s.q.slice(), bad: s.bad }; }
  rel(s, a, b) { // -1=不明
    let x = 0; while (s.p[a] !== a) { x ^= s.q[a]; a = s.p[a]; }
    while (s.p[b] !== b) { x ^= s.q[b]; b = s.p[b]; }
    return a === b ? x : -1;
  }
  join(s, a, b, d) { // 新しく分かったら true
    while (s.p[a] !== a) { d ^= s.q[a]; a = s.p[a]; }
    while (s.p[b] !== b) { d ^= s.q[b]; b = s.p[b]; }
    if (a === b) { if (d) s.bad = true; return false; }
    s.p[a] = b; s.q[a] = d; return true;
  }
  // 数マスの内外の組を全部試し、いつも同じになる関係を返す。null=矛盾
  local(s, n, ok) {
    const m = n.length, pairs = [], out = [];
    for (let i = 0; i < m; i++) for (let j = i + 1; j < m; j++) pairs.push([i, j, this.rel(s, n[i], n[j]), 0]);
    let any = false;
    for (let t = 0; t < 1 << m; t += 2) {
      if (!ok(t) || pairs.some(([i, j, r]) => r >= 0 && ((t >> i ^ t >> j) & 1) !== r)) continue;
      any = true; for (const p of pairs) p[3] |= 1 << ((p[0] === p[1] ? 0 : t >> p[0] ^ t >> p[1]) & 1);
    }
    if (!any) return null;
    for (const [i, j, r, seen] of pairs) if (r < 0 && seen !== 3) out.push([n[i], n[j], seen - 1]);
    return out;
  }
  clueFacts(s, i) { const k = this.clues[i]; return this.local(s, this.around[i], t => (t >> 1 & 1) + (t >> 2 & 1) + (t >> 3 & 1) + (t >> 4 & 1) === k); }
  cornerFacts(s, i) { return this.local(s, this.corners[i], t => t !== 10 && t !== 5); }
  // 途中で閉じる輪を禁止。null=矛盾
  loopFacts(s) {
    const g = new Int16Array(this.nv).map((_, i) => i), f = x => { while (g[x] !== x) x = g[x]; return x; };
    const st = this.edges.map(e => this.rel(s, e.a, e.b)); let lines = 0, closed = -1, cnt = new Map();
    this.edges.forEach((e, i) => { if (st[i] === 1) { lines++; const a = f(e.u), b = f(e.v); if (a === b) closed = a; else g[a] = b; } });
    this.edges.forEach((e, i) => { if (st[i] === 1) { const k = f(e.u); cnt.set(k, (cnt.get(k) || 0) + 1); } });
    const fits = x => { // 今の線(+x)だけで全部の数字が合うか
      const n = new Uint8Array(this.OUT + 1);
      this.edges.forEach((e, i) => { if (st[i] === 1 || i === x) { n[e.a]++; n[e.b]++; } });
      return this.clues.every((k, i) => k < 0 || n[i] === k);
    };
    const out = [];
    if (closed >= 0) {
      if (cnt.get(f(closed)) !== lines || !fits(-1)) return null;
      this.edges.forEach((e, i) => { if (st[i] < 0) out.push([e.a, e.b, 0]); }); return out;
    }
    this.edges.forEach((e, i) => { if (st[i] < 0 && f(e.u) === f(e.v) && !(cnt.get(f(e.u)) === lines && fits(i))) out.push([e.a, e.b, 0]); });
    return out;
  }
  propagate(s, sweeps = 1e9) {
    for (let go = true; go && !s.bad && sweeps-- > 0;) {
      go = false;
      if (this.reps.length === 3) for (const [a, b, c] of [[0, 1, 2], [0, 2, 1], [1, 2, 0]]) // ルール: 3 色なら、同じ側は 2 色だけ
        if (this.rel(s, this.reps[a], this.reps[b]) === 0 && this.join(s, this.reps[a], this.reps[c], 1)) go = true;
      const put = fs => { if (!fs) { s.bad = true; return; } for (const [a, b, d] of fs) if ((!this.easy || this.adj.has(a * 1000 + b)) && this.join(s, a, b, d)) go = true; };
      for (let i = 0; i < this.OUT && !s.bad; i++) if (this.clues[i] >= 0) put(this.clueFacts(s, i));
      for (let i = 0; i < this.corners.length && !s.bad; i++) put(this.cornerFacts(s, i));
      if (!s.bad) put(this.loopFacts(s));
    }
    return s;
  }
  open(s) { return this.edges.filter(e => this.rel(s, e.a, e.b) < 0); }
  // 仮定を1つ置いて sweeps 巡以内に矛盾する辺を1つ探す
  probe(s, sweeps) {
    for (const e of this.open(s)) for (const d of [1, 0]) {
      const t = this.clone(s); this.join(t, e.a, e.b, d); if (this.propagate(t, sweeps).bad) return [e.a, e.b, d ^ 1];
    }
    return null;
  }
  solve(depth = 0, maxProbes = 99) {
    const s = this.propagate(this.start()); let probes = 0;
    while (!s.bad && depth && this.open(s).length) {
      const f = probes < maxProbes && this.probe(s, depth); if (!f) break;
      probes++; this.join(s, ...f); this.propagate(s);
    }
    return { s, probes, left: this.open(s).length, done: !s.bad && !this.open(s).length };
  }
}
if (typeof module !== 'undefined') module.exports = Slither;
