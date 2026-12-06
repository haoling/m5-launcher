// m5-launcher: 8 ビットのグレー（256 色のパレット）の BMP を作る。
//
// 端末（M5GFX）は JPEG・PNG を描くたびに展開するので、画面いっぱいの画像だと時間がかかる。
// BMP は展開しないで 1 行ずつ写すだけなので速い（時計の背景など、何度も描き直す画像向け）。
// 大きさは JPEG より大きくなる（540×960 で約 507 KB）。
//
//   BITMAPFILEHEADER（14）→ BITMAPINFOHEADER（40）→ パレット（256×4）→ 画素（下の行から）
//   1 行は 4 バイトの倍数にそろえる。

/** gray（幅×高さの Uint8Array、上の行から）を BMP のバイト列にする。 */
export function encodeGrayBmp(gray, w, h) {
  const stride = (w + 3) & ~3;
  const offset = 14 + 40 + 256 * 4;
  const size = offset + stride * h;
  const buf = new Uint8Array(size);
  const dv = new DataView(buf.buffer);
  // BITMAPFILEHEADER
  buf[0] = 0x42; // "B"
  buf[1] = 0x4d; // "M"
  dv.setUint32(2, size, true);
  dv.setUint32(10, offset, true);
  // BITMAPINFOHEADER
  dv.setUint32(14, 40, true);
  dv.setInt32(18, w, true);
  dv.setInt32(22, h, true); // 正なら下の行から並べる（ふつうの向き）
  dv.setUint16(26, 1, true); // 面の数
  dv.setUint16(28, 8, true); // 1 画素のビット数
  dv.setUint32(30, 0, true); // 圧縮しない
  dv.setUint32(34, stride * h, true);
  dv.setInt32(38, 2835, true); // 72 dpi
  dv.setInt32(42, 2835, true);
  dv.setUint32(46, 256, true); // 使う色の数
  dv.setUint32(50, 256, true);
  // パレット（青・緑・赤・0）。番号がそのまま明るさ
  for (let i = 0; i < 256; i++) {
    const p = 54 + i * 4;
    buf[p] = buf[p + 1] = buf[p + 2] = i;
  }
  for (let y = 0; y < h; y++) {
    buf.set(gray.subarray(y * w, y * w + w), offset + (h - 1 - y) * stride);
  }
  return buf;
}
