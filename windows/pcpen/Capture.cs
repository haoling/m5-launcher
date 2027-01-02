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

        // 速さ優先: 先に小さくしてから変化を見る（大きい絵を何度も縮めない）。画質も頼まれたとおりに落とす
        public byte[] GrabFast(int w, int h, bool force, bool color, int quality)
        {
            w = Math.Max(16, Math.Min(4096, w));
            h = Math.Max(16, Math.Min(4096, h));
            if (_shot == null) _shot = new Bitmap(_bounds.Width, _bounds.Height, PixelFormat.Format32bppRgb);
            using (var g = Graphics.FromImage(_shot))
                g.CopyFromScreen(_bounds.X, _bounds.Y, 0, 0, _bounds.Size, CopyPixelOperation.SourceCopy);
            using (var small = Average(_shot, w, h, color))
            {
                var thumb = Thumb(small);
                if (!force && _last != null && !Changed(_last, thumb))
                    return null;
                _last = thumb;
                return Jpeg(small, quality);
            }
        }

        Bitmap _shot; // GrabFast の撮る先（毎回作り直さない）。撮るのは Kindle 1 台の読むスレッドだけ

        // src を w x h の JPEG（白黒か、カラー）にする
        public static byte[] Encode(Bitmap src, int w, int h, bool color)
        {
            w = Math.Max(1, Math.Min(4096, w));
            h = Math.Max(1, Math.Min(4096, h));
            using (var outBmp = Shrink(src, w, h, color))
                return Jpeg(outBmp, 85);
        }

        // src（32 ビット）の升ごとの平均で縮める。GDI+ の縮め方より粗いが、ずっと速い（大きい画面を 1 秒に何度も縮めるので）
        static unsafe Bitmap Average(Bitmap src, int w, int h, bool color)
        {
            int sw = src.Width, sh = src.Height;
            var dst = new Bitmap(w, h, PixelFormat.Format24bppRgb);
            var xs = new int[w + 1];
            for (int x = 0; x <= w; x++) xs[x] = (int)((long)x * sw / w);
            var s = src.LockBits(new Rectangle(0, 0, sw, sh), ImageLockMode.ReadOnly, PixelFormat.Format32bppRgb);
            var d = dst.LockBits(new Rectangle(0, 0, w, h), ImageLockMode.WriteOnly, PixelFormat.Format24bppRgb);
            try
            {
                for (int y = 0; y < h; y++)
                {
                    int y0 = (int)((long)y * sh / h), y1 = Math.Max(y0 + 1, (int)((long)(y + 1) * sh / h));
                    byte* o = (byte*)d.Scan0 + (long)y * d.Stride;
                    for (int x = 0; x < w; x++, o += 3)
                    {
                        int x0 = xs[x], x1 = Math.Max(x0 + 1, xs[x + 1]);
                        int r = 0, g = 0, b = 0, n = (x1 - x0) * (y1 - y0);
                        for (int yy = y0; yy < y1; yy++)
                        {
                            byte* q = (byte*)s.Scan0 + (long)yy * s.Stride + x0 * 4;
                            for (int xx = x0; xx < x1; xx++, q += 4) { b += q[0]; g += q[1]; r += q[2]; }
                        }
                        b /= n; g /= n; r /= n;
                        if (!color) r = g = b = (r * 77 + g * 150 + b * 29) >> 8;
                        o[0] = (byte)b; o[1] = (byte)g; o[2] = (byte)r;
                    }
                }
            }
            finally { src.UnlockBits(s); dst.UnlockBits(d); }
            return dst;
        }

        static Bitmap Shrink(Bitmap src, int w, int h, bool color)
        {
            var outBmp = new Bitmap(w, h, PixelFormat.Format24bppRgb);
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
            return outBmp;
        }

        static byte[] Jpeg(Bitmap bmp, int quality)
        {
            var enc = ImageCodecInfo.GetImageEncoders().First(c => c.FormatID == ImageFormat.Jpeg.Guid);
            using (var ep = new EncoderParameters(1))
            using (var ms = new MemoryStream())
            {
                ep.Param[0] = new EncoderParameter(Encoder.Quality, (long)Math.Max(1, Math.Min(100, quality)));
                bmp.Save(ms, enc, ep);
                return ms.ToArray();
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
