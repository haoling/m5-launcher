// m5-launcher: グレースケール（1 成分）のベースライン JPEG を作る小さなエンコーダ。
//
// canvas.toBlob("image/jpeg") は、ブラウザによってはプログレッシブになることがあり、
// 中身がグレーでも必ず 3 成分（YCbCr）になる。端末（M5GFX）はプログレッシブ JPEG を描けず、
// 3 成分だと無駄に大きく、デコードも遅いので、ここで自前に作る。
//
//   SOI → APP0(JFIF) → DQT → SOF0（ベースライン・8 ビット・1 成分）→ DHT（DC/AC）→ SOS → データ → EOI
//   ハフマン表は JPEG 規格の付録 K の標準の表を使う。

const ZIGZAG = [
  0, 1, 8, 16, 9, 2, 3, 10, 17, 24, 32, 25, 18, 11, 4, 5, 12, 19, 26, 33, 40, 48, 41, 34, 27, 20, 13, 6, 7, 14, 21,
  28, 35, 42, 49, 56, 57, 50, 43, 36, 29, 22, 15, 23, 30, 37, 44, 51, 58, 59, 52, 45, 38, 31, 39, 46, 53, 60, 61,
  54, 47, 55, 62, 63,
];
// 自然な並びの位置 → ジグザグ順の位置
const UNZIG = new Uint8Array(64);
ZIGZAG.forEach((n, z) => (UNZIG[n] = z));

// 輝度の標準量子化表（自然な並び）
const LUMA_Q = [
  16, 11, 10, 16, 24, 40, 51, 61, 12, 12, 14, 19, 26, 58, 60, 55, 14, 13, 16, 24, 40, 57, 69, 56, 14, 17, 22, 29, 51,
  87, 80, 62, 18, 22, 37, 56, 68, 109, 103, 77, 24, 35, 55, 64, 81, 104, 113, 92, 49, 64, 78, 87, 103, 121, 120, 101,
  72, 92, 95, 98, 112, 100, 103, 99,
];

// 標準のハフマン表（輝度の DC / AC）
const DC_BITS = [0, 1, 5, 1, 1, 1, 1, 1, 1, 0, 0, 0, 0, 0, 0, 0];
const DC_VALS = [0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11];
const AC_BITS = [0, 2, 1, 3, 3, 2, 4, 3, 5, 5, 4, 4, 0, 0, 1, 0x7d];
const AC_VALS = [
  0x01, 0x02, 0x03, 0x00, 0x04, 0x11, 0x05, 0x12, 0x21, 0x31, 0x41, 0x06, 0x13, 0x51, 0x61, 0x07, 0x22, 0x71, 0x14,
  0x32, 0x81, 0x91, 0xa1, 0x08, 0x23, 0x42, 0xb1, 0xc1, 0x15, 0x52, 0xd1, 0xf0, 0x24, 0x33, 0x62, 0x72, 0x82, 0x09,
  0x0a, 0x16, 0x17, 0x18, 0x19, 0x1a, 0x25, 0x26, 0x27, 0x28, 0x29, 0x2a, 0x34, 0x35, 0x36, 0x37, 0x38, 0x39, 0x3a,
  0x43, 0x44, 0x45, 0x46, 0x47, 0x48, 0x49, 0x4a, 0x53, 0x54, 0x55, 0x56, 0x57, 0x58, 0x59, 0x5a, 0x63, 0x64, 0x65,
  0x66, 0x67, 0x68, 0x69, 0x6a, 0x73, 0x74, 0x75, 0x76, 0x77, 0x78, 0x79, 0x7a, 0x83, 0x84, 0x85, 0x86, 0x87, 0x88,
  0x89, 0x8a, 0x92, 0x93, 0x94, 0x95, 0x96, 0x97, 0x98, 0x99, 0x9a, 0xa2, 0xa3, 0xa4, 0xa5, 0xa6, 0xa7, 0xa8, 0xa9,
  0xaa, 0xb2, 0xb3, 0xb4, 0xb5, 0xb6, 0xb7, 0xb8, 0xb9, 0xba, 0xc2, 0xc3, 0xc4, 0xc5, 0xc6, 0xc7, 0xc8, 0xc9, 0xca,
  0xd2, 0xd3, 0xd4, 0xd5, 0xd6, 0xd7, 0xd8, 0xd9, 0xda, 0xe1, 0xe2, 0xe3, 0xe4, 0xe5, 0xe6, 0xe7, 0xe8, 0xe9, 0xea,
  0xf1, 0xf2, 0xf3, 0xf4, 0xf5, 0xf6, 0xf7, 0xf8, 0xf9, 0xfa,
];

// bits/vals から { 値: [符号, 長さ] } を作る
function huffCodes(bits, vals) {
  const table = [];
  let code = 0;
  let k = 0;
  for (let len = 1; len <= 16; len++) {
    for (let i = 0; i < bits[len - 1]; i++) table[vals[k++]] = [code++, len];
    code <<= 1;
  }
  return table;
}
const DC_TABLE = huffCodes(DC_BITS, DC_VALS);
const AC_TABLE = huffCodes(AC_BITS, AC_VALS);

// AAN の高速 DCT で使う、行・列ごとの倍率
const AAN = [1, 1.387039845, 1.306562965, 1.175875602, 1, 0.785694958, 0.5411961, 0.275899379];

function quantTable(quality) {
  quality = Math.min(100, Math.max(1, Math.round(quality)));
  const scale = quality < 50 ? 5000 / quality : 200 - quality * 2;
  const q = new Uint8Array(64); // ジグザグ順（DQT に書く順）
  const fdtbl = new Float64Array(64); // 自然な並びで、DCT の倍率込みの割る数の逆数
  for (let i = 0; i < 64; i++) {
    const v = Math.min(255, Math.max(1, Math.floor((LUMA_Q[i] * scale + 50) / 100)));
    q[UNZIG[i]] = v;
  }
  for (let row = 0; row < 8; row++) {
    for (let col = 0; col < 8; col++) {
      const i = row * 8 + col;
      fdtbl[i] = 1 / (q[UNZIG[i]] * AAN[row] * AAN[col] * 8);
    }
  }
  return { q, fdtbl };
}

// 8x8 の前方 DCT（AAN）。data は自然な並びの 64 個、その場で書き換える
function fdct(d) {
  for (let i = 0; i < 64; i += 8) {
    const t0 = d[i] + d[i + 7], t7 = d[i] - d[i + 7];
    const t1 = d[i + 1] + d[i + 6], t6 = d[i + 1] - d[i + 6];
    const t2 = d[i + 2] + d[i + 5], t5 = d[i + 2] - d[i + 5];
    const t3 = d[i + 3] + d[i + 4], t4 = d[i + 3] - d[i + 4];
    let t10 = t0 + t3, t13 = t0 - t3, t11 = t1 + t2, t12 = t1 - t2;
    d[i] = t10 + t11;
    d[i + 4] = t10 - t11;
    const z1 = (t12 + t13) * 0.707106781;
    d[i + 2] = t13 + z1;
    d[i + 6] = t13 - z1;
    t10 = t4 + t5; t11 = t5 + t6; t12 = t6 + t7;
    const z5 = (t10 - t12) * 0.382683433;
    const z2 = 0.5411961 * t10 + z5;
    const z4 = 1.306562965 * t12 + z5;
    const z3 = t11 * 0.707106781;
    const z11 = t7 + z3, z13 = t7 - z3;
    d[i + 5] = z13 + z2;
    d[i + 3] = z13 - z2;
    d[i + 1] = z11 + z4;
    d[i + 7] = z11 - z4;
  }
  for (let i = 0; i < 8; i++) {
    const t0 = d[i] + d[i + 56], t7 = d[i] - d[i + 56];
    const t1 = d[i + 8] + d[i + 48], t6 = d[i + 8] - d[i + 48];
    const t2 = d[i + 16] + d[i + 40], t5 = d[i + 16] - d[i + 40];
    const t3 = d[i + 24] + d[i + 32], t4 = d[i + 24] - d[i + 32];
    let t10 = t0 + t3, t13 = t0 - t3, t11 = t1 + t2, t12 = t1 - t2;
    d[i] = t10 + t11;
    d[i + 32] = t10 - t11;
    const z1 = (t12 + t13) * 0.707106781;
    d[i + 16] = t13 + z1;
    d[i + 48] = t13 - z1;
    t10 = t4 + t5; t11 = t5 + t6; t12 = t6 + t7;
    const z5 = (t10 - t12) * 0.382683433;
    const z2 = 0.5411961 * t10 + z5;
    const z4 = 1.306562965 * t12 + z5;
    const z3 = t11 * 0.707106781;
    const z11 = t7 + z3, z13 = t7 - z3;
    d[i + 40] = z13 + z2;
    d[i + 24] = z13 - z2;
    d[i + 8] = z11 + z4;
    d[i + 56] = z11 - z4;
  }
}

class Writer {
  constructor(size) {
    this.buf = new Uint8Array(size);
    this.pos = 0;
    this.bits = 0;
    this.nbits = 0;
  }
  grow(n) {
    if (this.pos + n <= this.buf.length) return;
    const b = new Uint8Array(Math.max(this.buf.length * 2, this.pos + n));
    b.set(this.buf.subarray(0, this.pos));
    this.buf = b;
  }
  byte(v) {
    this.grow(1);
    this.buf[this.pos++] = v;
  }
  word(v) {
    this.byte(v >> 8);
    this.byte(v & 255);
  }
  bytes(arr) {
    this.grow(arr.length);
    this.buf.set(arr, this.pos);
    this.pos += arr.length;
  }
  // ハフマン符号を書く。0xFF の後には 0x00 を挟む
  put(code, len) {
    this.bits = (this.bits << len) | code;
    this.nbits += len;
    while (this.nbits >= 8) {
      const b = (this.bits >> (this.nbits - 8)) & 255;
      this.byte(b);
      if (b === 0xff) this.byte(0);
      this.nbits -= 8;
      this.bits &= (1 << this.nbits) - 1;
    }
  }
  flush() {
    if (this.nbits > 0) this.put((1 << (8 - this.nbits)) - 1, 8 - this.nbits); // 残りは 1 で埋める
  }
}

// 値の「ビット数」と、そのビット列（負の数は 1 の補数）
function category(v) {
  let a = v < 0 ? -v : v;
  let n = 0;
  while (a) {
    n++;
    a >>= 1;
  }
  return [n, v < 0 ? v + (1 << n) - 1 : v];
}

/**
 * グレーの画素（Uint8Array、width*height、0=黒 255=白）をベースライン JPEG にする。
 * quality は 1〜100。戻り値は Uint8Array。
 */
export function encodeGrayJpeg(gray, width, height, quality = 85) {
  const { q, fdtbl } = quantTable(quality);
  const w = new Writer(Math.max(4096, (width * height) >> 1));

  w.word(0xffd8); // SOI
  // APP0 JFIF 1.01、縦横比 1:1
  w.word(0xffe0);
  w.word(16);
  w.bytes([0x4a, 0x46, 0x49, 0x46, 0, 1, 1, 0, 0, 1, 0, 1, 0, 0]);
  // DQT（表 0、8 ビット）
  w.word(0xffdb);
  w.word(67);
  w.byte(0);
  w.bytes(q);
  // SOF0: ベースライン、8 ビット、1 成分（id 1、間引きなし、表 0）
  w.word(0xffc0);
  w.word(11);
  w.byte(8);
  w.word(height);
  w.word(width);
  w.byte(1);
  w.bytes([1, 0x11, 0]);
  // DHT: DC 表 0、AC 表 0
  w.word(0xffc4);
  w.word(2 + 1 + 16 + DC_VALS.length + 1 + 16 + AC_VALS.length);
  w.byte(0x00);
  w.bytes(DC_BITS);
  w.bytes(DC_VALS);
  w.byte(0x10);
  w.bytes(AC_BITS);
  w.bytes(AC_VALS);
  // SOS
  w.word(0xffda);
  w.word(8);
  w.byte(1);
  w.bytes([1, 0x00]);
  w.bytes([0, 63, 0]);

  const blk = new Float64Array(64);
  const coef = new Int32Array(64); // ジグザグ順
  let prevDC = 0;
  for (let by = 0; by < height; by += 8) {
    for (let bx = 0; bx < width; bx += 8) {
      // 端のはみ出した所は、端の画素をくり返す
      for (let y = 0; y < 8; y++) {
        const row = Math.min(by + y, height - 1) * width;
        for (let x = 0; x < 8; x++) blk[y * 8 + x] = gray[row + Math.min(bx + x, width - 1)] - 128;
      }
      fdct(blk);
      for (let i = 0; i < 64; i++) coef[UNZIG[i]] = Math.round(blk[i] * fdtbl[i]);

      const diff = coef[0] - prevDC;
      prevDC = coef[0];
      let [n, bits] = category(diff);
      w.put(DC_TABLE[n][0], DC_TABLE[n][1]);
      if (n) w.put(bits, n);

      let end = 63;
      while (end > 0 && coef[end] === 0) end--;
      let run = 0;
      for (let i = 1; i <= end; i++) {
        if (coef[i] === 0) {
          run++;
          continue;
        }
        while (run >= 16) {
          w.put(AC_TABLE[0xf0][0], AC_TABLE[0xf0][1]); // ZRL
          run -= 16;
        }
        [n, bits] = category(coef[i]);
        const sym = (run << 4) | n;
        w.put(AC_TABLE[sym][0], AC_TABLE[sym][1]);
        w.put(bits, n);
        run = 0;
      }
      if (end < 63) w.put(AC_TABLE[0][0], AC_TABLE[0][1]); // EOB
    }
  }
  w.flush();
  w.word(0xffd9); // EOI
  return w.buf.slice(0, w.pos);
}

/** RGBA（ImageData.data）をグレーにする。透明な所は白に重ねる。 */
export function rgbaToGray(rgba, gamma = 1) {
  const n = rgba.length >> 2;
  const out = new Uint8Array(n);
  for (let i = 0, j = 0; i < n; i++, j += 4) {
    const a = rgba[j + 3] / 255;
    // ITU-R BT.601 の輝度
    let y = 0.299 * rgba[j] + 0.587 * rgba[j + 1] + 0.114 * rgba[j + 2];
    y = y * a + 255 * (1 - a);
    if (gamma !== 1) y = 255 * Math.pow(y / 255, gamma);
    out[i] = y < 0 ? 0 : y > 255 ? 255 : Math.round(y);
  }
  return out;
}
