// カラースリザーリンクの問題の候補を作る（tools/make_cslither_stages.py が呼ぶ）。
//   node tools/cslither/gen.js <大きさ> <色数> <問題数> <種> [絵の名前の一覧(JSON)]   → 1 行に 1 問の JSON
// やさしい問題は、数字を減らし切ったあと、いくつか戻して作る。後ろの問題ほど数字が少ない。
const S = require('./engine.js');
let seed = +process.argv[5];
const R = () => { seed = seed + 0x6D2B79F5 | 0; let t = Math.imul(seed ^ seed >>> 15, 1 | seed); t = t + Math.imul(t ^ t >>> 7, 61 | t) ^ t; return ((t ^ t >>> 14) >>> 0) / 4294967296; };
const shuf = a => { for (let i = a.length - 1; i > 0; i--) { const j = R() * (i + 1) | 0; [a[i], a[j]] = [a[j], a[i]]; } return a; };
const n = +process.argv[2], k = +process.argv[3], count = +process.argv[4], pics = JSON.parse(process.argv[6] || '[]');
const nb = i => { const r = i / n | 0, c = i % n; return [r ? i - n : -1, c < n - 1 ? i + 1 : -1, r < n - 1 ? i + n : -1, c ? i - 1 : -1]; };
const sum = a => a.reduce((x, y) => x + y, 0);

// 内側 g の境目が 1 つの輪か（外側が盤の縁までつながり、角だけで触れる所が無い）
function simple(g) {
  const at = (r, c) => r < 0 || c < 0 || r >= n || c >= n ? 0 : g[r * n + c];
  for (let r = 0; r <= n; r++) for (let c = 0; c <= n; c++) if (at(r - 1, c - 1) === at(r, c) && at(r - 1, c) === at(r, c - 1) && at(r, c) !== at(r - 1, c)) return false;
  const W = n + 2, see = new Uint8Array(W * W), q = [0]; see[0] = 1; let m = 1;
  while (q.length) { const x = q.pop(), r = x / W | 0, c = x % W; for (const [a, b] of [[r + 1, c], [r - 1, c], [r, c + 1], [r, c - 1]]) { if (a < 0 || b < 0 || a >= W || b >= W || see[a * W + b] || at(a - 1, b - 1)) continue; see[a * W + b] = 1; m++; q.push(a * W + b); } }
  return m === W * W - sum(g);
}
function region() {
  const g = Array(n * n).fill(0), goal = n * n * (.46 + R() * .14); g[R() * n * n | 0] = 1; let m = 1;
  for (let t = 0; t < n * n * 30 && m < goal; t++) {
    const i = R() * n * n | 0; if (g[i]) continue;
    const c = nb(i).filter(x => x >= 0 && g[x]).length; if (!c || c > 1 && R() < .75) continue;
    g[i] = 1; if (simple(g)) m++; else g[i] = 0;
  }
  return g;
}
function paint(g) { // 3 色なら、どれか 1 色だけが反対側
  const col = Array(n * n).fill(0), base = R() < .5 ? 1 : 0, odd = k === 1 ? 0 : 1 + (R() * k | 0), dens = { 1: .28, 2: .34, 3: .36 }[k];
  for (let c = 1; c <= k; c++) {
    let m = Math.round(n * n * dens / k);
    for (const i of shuf([...g.keys()])) { if (!m) break; if (g[i] !== (c === odd ? 1 - base : base) || col[i] || nb(i).some(x => x >= 0 && col[x] === c)) continue; col[i] = c; m--; }
  }
  return col;
}
const solves = (cl, col, easy) => new S(n, n, cl, col, easy).solve().done;
function make(pos, pic) { // pos: 0（やさしい）〜1（難しい）
  const easy = pos < .8, back = pos < .8 ? .45 * (1 - pos / .8) : 0; let best = null;
  for (let good = 0, t = 0; good < (n < 10 ? 12 : 4) && t < 400; t++) {
    const g = pic || region(), col = paint(g), full = g.map((v, i) => nb(i).filter(x => (x < 0 ? 0 : g[x]) !== v).length);
    if (new Set(col).size !== k + 1) continue;
    if (!solves(full, col, easy)) continue;
    const cl = full.slice(), gone = [];
    for (const i of shuf([...g.keys()])) { cl[i] = -1; if (solves(cl, col, easy)) gone.push(i); else cl[i] = full[i]; }
    let need = 1e9; // どの色も、消すと解けなくなること
    for (let c = 1; c <= k; c++) need = Math.min(need, new S(n, n, cl, col.map(x => x === c ? 0 : x), easy).solve().left);
    if (!need) continue;
    good++;
    const score = need - 2 * cl.filter(x => x >= 0).length - 2 * cl.filter(x => x === 0).length;
    if (!best || score > best.score) best = { score, g, col, full, cl, gone };
  }
  if (!best) throw Error('no stage');
  const { cl, full, gone } = best, m = cl.filter(x => x >= 0).length;
  for (const i of shuf(gone.filter(i => full[i])).slice(0, Math.round(m * back))) cl[i] = full[i];
  return { n, k, clues: cl, colors: best.col, inside: best.g };
}
for (const p of pics) if (!simple([...p.cells].map(Number))) throw Error('bad picture ' + p.name);
for (let i = 0; i < count; i++) {
  const p = pics[i], o = make(count > 1 ? i / (count - 1) : 0, p && [...p.cells].map(Number)); o.name = p ? p.name : '';
  console.log(JSON.stringify(o));
}
