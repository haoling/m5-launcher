using System;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Drawing.Imaging;
using System.IO;
using System.Linq;

namespace M5PcPen
{
    // 書く画面（モニター）を撮って、Scribe の枠の大きさの白黒（Colorsoft で頼まれたらカラー）の JPEG にする。
    // 撮るのは普通の BitBlt（CAPTUREBLT 無し）なので、この層（透明な窓）とマウスの矢印は写らない（Scribe は自分で線を描く）。
    // 前に送った絵と比べて変わっていなければ送らない。小さく縮めた絵（64x36）の升ごとに比べ、文字のカーソルの点滅くらいの
    // 小さな変化は無視する（そのたびに電子ペーパーを書き換えないように）
    internal sealed class Capture
    {
        const int TW = 64, TH = 36, CellDiff = 12;
        readonly Rectangle _bounds;
        byte[] _last;

        public Capture(Rectangle bounds) { _bounds = bounds; }

        public byte[] Grab(int w, int h, bool force, bool color = false)
        {
            w = Math.Max(16, Math.Min(4096, w));
            h = Math.Max(16, Math.Min(4096, h));
            using (var shot = new Bitmap(_bounds.Width, _bounds.Height, PixelFormat.Format24bppRgb))
            {
                using (var g = Graphics.FromImage(shot))
                    g.CopyFromScreen(_bounds.X, _bounds.Y, 0, 0, _bounds.Size, CopyPixelOperation.SourceCopy);
                var thumb = Thumb(shot);
                if (!force && _last != null && !Changed(_last, thumb))
                    return null;
                _last = thumb;
                return Encode(shot, w, h, color);
            }
        }

        // src を w x h の JPEG（白黒か、カラー）にする
        public static byte[] Encode(Bitmap src, int w, int h, bool color)
        {
            w = Math.Max(1, Math.Min(4096, w));
            h = Math.Max(1, Math.Min(4096, h));
            using (var outBmp = new Bitmap(w, h, PixelFormat.Format24bppRgb))
            {
                using (var g = Graphics.FromImage(outBmp))
                using (var ia = new ImageAttributes())
                {
                    // 白黒にする（明るさ = 0.3R + 0.59G + 0.11B）
                    ia.SetColorMatrix(new ColorMatrix(new[]
                    {
                        new[] { .3f, .3f, .3f, 0, 0 }, new[] { .59f, .59f, .59f, 0, 0 },
                        new[] { .11f, .11f, .11f, 0, 0 }, new float[] { 0, 0, 0, 1, 0 }, new float[] { 0, 0, 0, 0, 1 },
                    }));
                    g.InterpolationMode = InterpolationMode.HighQualityBicubic;
                    g.PixelOffsetMode = PixelOffsetMode.HighQuality;
                    g.DrawImage(src, new Rectangle(0, 0, w, h), 0, 0, src.Width, src.Height, GraphicsUnit.Pixel,
                        color ? null : ia); // カラー（Colorsoft）なら色のまま
                }
                var enc = ImageCodecInfo.GetImageEncoders().First(c => c.FormatID == ImageFormat.Jpeg.Guid);
                using (var ep = new EncoderParameters(1))
                using (var ms = new MemoryStream())
                {
                    ep.Param[0] = new EncoderParameter(Encoder.Quality, 85L);
                    outBmp.Save(ms, enc, ep);
                    return ms.ToArray();
                }
            }
        }

        static byte[] Thumb(Bitmap shot)
        {
            using (var t = new Bitmap(TW, TH, PixelFormat.Format24bppRgb))
            {
                using (var g = Graphics.FromImage(t))
                {
                    g.InterpolationMode = InterpolationMode.HighQualityBilinear; // 広い範囲をならす
                    g.DrawImage(shot, new Rectangle(0, 0, TW, TH));
                }
                var r = new byte[TW * TH];
                var d = t.LockBits(new Rectangle(0, 0, TW, TH), ImageLockMode.ReadOnly, PixelFormat.Format24bppRgb);
                try
                {
                    unsafe
                    {
                        for (int y = 0; y < TH; y++)
                        {
                            byte* row = (byte*)d.Scan0 + y * d.Stride;
                            for (int x = 0; x < TW; x++)
                                r[y * TW + x] = (byte)((row[x * 3] * 29 + row[x * 3 + 1] * 150 + row[x * 3 + 2] * 77) >> 8);
                        }
                    }
                }
                finally { t.UnlockBits(d); }
                return r;
            }
        }

        static bool Changed(byte[] a, byte[] b)
        {
            for (int i = 0; i < a.Length; i++)
                if (Math.Abs(a[i] - b[i]) > CellDiff) return true;
            return false;
        }
    }
}
