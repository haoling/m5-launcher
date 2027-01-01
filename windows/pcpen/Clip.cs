using System;
using System.Collections.Generic;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Drawing.Imaging;
using System.IO;
using System.Windows.Forms;

namespace M5PcPen
{
    // 手書きノートが［コピー］で送ってくる線。切り抜きのドット（左上が 0）で持つ
    internal sealed class ClipItem
    {
        public Color Color;
        public bool Fill, Multiply; // 塗りつぶし・下の字が見えるように重ねる（蛍光ペン）
        public readonly List<PointF> Pts = new List<PointF>();
        public readonly List<float> R = new List<float>(); // 半径
    }

    // 切り抜き（クリップボードにコピーされた画像）。線は Kindle が持っていて、［コピー］のたびに全部送ってくる。どれも画面側（UI のスレッド）から使う
    internal sealed class Clip : IDisposable
    {
        static long _lastId;
        public readonly long Id;
        public readonly Bitmap Img;
        public readonly ulong Hash;
        public readonly DateTime Time = DateTime.UtcNow;
        public bool Opened; // Kindle が開いた
        public readonly List<ClipItem> Items = new List<ClipItem>(); // 受け取っている途中の線

        public Clip(Bitmap img)
        {
            // 起動し直しても番号が重ならないように、時刻から作る
            _lastId = Math.Max(_lastId + 1, (long)(DateTime.UtcNow - new DateTime(2026, 1, 1)).TotalSeconds);
            Id = _lastId;
            Img = img;
            Hash = ClipboardImage.HashOf(img);
        }

        // 元の大きさの絵に線を載せる
        public Bitmap Render()
        {
            var bmp = new Bitmap(Img.Width, Img.Height, PixelFormat.Format24bppRgb);
            using (var g = Graphics.FromImage(bmp))
            {
                g.DrawImage(Img, new Rectangle(0, 0, bmp.Width, bmp.Height), 0, 0, Img.Width, Img.Height, GraphicsUnit.Pixel);
                g.SmoothingMode = SmoothingMode.AntiAlias;
                foreach (var it in Items)
                {
                    if (it.Pts.Count == 0) continue;
                    if (it.Color.A == 255 && !it.Multiply) { Draw(g, it, it.Color); continue; }
                    // 透けるものは、重なった所が濃くならないよう、別の絵に描いてから重ねる
                    using (var over = new Bitmap(bmp.Width, bmp.Height, PixelFormat.Format32bppArgb))
                    {
                        using (var og = Graphics.FromImage(over))
                        {
                            og.SmoothingMode = SmoothingMode.AntiAlias;
                            Draw(og, it, Color.FromArgb(255, it.Color));
                        }
                        Blend(bmp, over, it.Color.A, it.Multiply);
                    }
                }
            }
            return bmp;
        }

        static void Draw(Graphics g, ClipItem it, Color c)
        {
            using (var b = new SolidBrush(c))
            {
                if (it.Fill && it.Pts.Count > 2) g.FillPolygon(b, it.Pts.ToArray());
                for (int i = 0; i < it.Pts.Count; i++)
                {
                    float r = Math.Max(0.25f, it.R[i]);
                    g.FillEllipse(b, it.Pts[i].X - r, it.Pts[i].Y - r, 2 * r, 2 * r);
                    if (i == 0) continue;
                    using (var p = new Pen(c, Math.Max(0.5f, it.R[i - 1] + it.R[i])) { StartCap = LineCap.Round, EndCap = LineCap.Round })
                        g.DrawLine(p, it.Pts[i - 1], it.Pts[i]);
                }
            }
        }

        static unsafe void Blend(Bitmap dst, Bitmap src, int alpha, bool multiply)
        {
            var all = new Rectangle(0, 0, dst.Width, dst.Height);
            var d = dst.LockBits(all, ImageLockMode.ReadWrite, PixelFormat.Format24bppRgb);
            var s = src.LockBits(all, ImageLockMode.ReadOnly, PixelFormat.Format32bppArgb);
            try
            {
                for (int y = 0; y < all.Height; y++)
                {
                    byte* dp = (byte*)d.Scan0 + y * d.Stride, sp = (byte*)s.Scan0 + y * s.Stride;
                    for (int x = 0; x < all.Width; x++, dp += 3, sp += 4)
                    {
                        int a = sp[3] * alpha;
                        if (a == 0) continue;
                        for (int k = 0; k < 3; k++)
                        {
                            int to = multiply ? dp[k] * sp[k] / 255 : sp[k];
                            dp[k] = (byte)(dp[k] + (to - dp[k]) * a / 65025);
                        }
                    }
                }
            }
            finally { dst.UnlockBits(d); src.UnlockBits(s); }
        }

        public void Dispose() => Img?.Dispose();
    }

    // クリップボードが変わったことを知らせる、見えない窓
    internal sealed class ClipboardWatcher : NativeWindow, IDisposable
    {
        static readonly IntPtr HWND_MESSAGE = new IntPtr(-3);
        public event Action Changed;

        public ClipboardWatcher()
        {
            CreateHandle(new CreateParams { Parent = HWND_MESSAGE });
            Native.AddClipboardFormatListener(Handle);
        }

        protected override void WndProc(ref Message m)
        {
            if (m.Msg == Native.WM_CLIPBOARDUPDATE)
            {
                try { Changed?.Invoke(); }
                catch (Exception ex) { System.Diagnostics.Debug.WriteLine("clipboard: " + ex.Message); }
            }
            base.WndProc(ref m);
        }

        public void Dispose()
        {
            Native.RemoveClipboardFormatListener(Handle);
            DestroyHandle();
        }
    }

    internal static class ClipboardImage
    {
        static uint _ownSeq; // このアプリが入れたときの番号（自分で入れた絵を、また Kindle へ送らないように）

        // クリップボードの画像。無ければ null。
        // asked でなければ、自分で入れたものと、字もあるもの（Excel や Word のコピーは絵も一緒に入る）は無いことにする
        public static Bitmap Read(bool asked)
        {
            if (!asked && Native.GetClipboardSequenceNumber() == _ownSeq) return null;
            for (int i = 0; ; i++)
            {
                try
                {
                    var d = Clipboard.GetDataObject();
                    if (d == null || (!asked && d.GetDataPresent(DataFormats.UnicodeText))) return null;
                    // PNG があればそれを使う（透けている所が黒くならない）
                    if (d.GetDataPresent("PNG") && d.GetData("PNG") is Stream png)
                        using (var b = new Bitmap(png)) return Flat(b);
                    if (d.GetDataPresent(DataFormats.Bitmap) && d.GetData(DataFormats.Bitmap) is Image img)
                        using (img) return Flat(img);
                    return null;
                }
                catch (System.Runtime.InteropServices.ExternalException)
                {
                    if (i >= 5) return null; // ほかのアプリがクリップボードを使っている
                    System.Threading.Thread.Sleep(50);
                }
            }
        }

        public static void Write(Bitmap bmp)
        {
            using (var png = new MemoryStream())
            using (var flat = Flat(bmp))
            {
                flat.Save(png, ImageFormat.Png);
                var d = new DataObject();
                d.SetData("PNG", false, png);
                d.SetData(DataFormats.Bitmap, true, flat);
                Clipboard.SetDataObject(d, true, 10, 50);
                _ownSeq = Native.GetClipboardSequenceNumber();
            }
        }

        static Bitmap Flat(Image src)
        {
            var b = new Bitmap(src.Width, src.Height, PixelFormat.Format24bppRgb);
            using (var g = Graphics.FromImage(b))
            {
                g.Clear(Color.White);
                g.DrawImage(src, new Rectangle(0, 0, b.Width, b.Height), 0, 0, src.Width, src.Height, GraphicsUnit.Pixel);
            }
            return b;
        }

        public static unsafe ulong HashOf(Bitmap b)
        {
            var d = b.LockBits(new Rectangle(0, 0, b.Width, b.Height), ImageLockMode.ReadOnly, PixelFormat.Format24bppRgb);
            try
            {
                ulong h = 14695981039346656037UL ^ ((ulong)b.Width << 32) ^ (uint)b.Height;
                for (int y = 0; y < b.Height; y++)
                {
                    byte* p = (byte*)d.Scan0 + y * d.Stride;
                    for (int x = 0; x < b.Width * 3; x++) h = (h ^ p[x]) * 1099511628211UL;
                }
                return h;
            }
            finally { b.UnlockBits(d); }
        }
    }
}
