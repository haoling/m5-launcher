using System;
using System.Collections.Generic;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Drawing.Imaging;
using System.IO;
using System.Windows.Forms;

namespace M5PcPen
{
    // 切り抜き（クリップボードにコピーされた画像）と、Kindle がその上に書いた線。
    // 線は覚えておくだけで、［コピー］か［保存］のときに元の大きさの絵に描く。どれも画面側（UI のスレッド）から使う
    internal sealed class Clip : IDisposable
    {
        static long _lastId;
        readonly List<Stroke> _order = new List<Stroke>();
        readonly Dictionary<int, Stroke> _byId = new Dictionary<int, Stroke>();
        Stroke _drawing;

        public readonly long Id;
        public readonly Bitmap Img; // 無ければ null（アプリを起動し直した後に、Kindle だけが覚えている切り抜き）
        public readonly ulong Hash;
        public readonly DateTime Time = DateTime.UtcNow;
        public bool Opened; // Kindle が開いた
        public float Scale = 1; // 線の太さの倍率（Kindle が決める）

        public Clip(Bitmap img)
        {
            // 起動し直しても番号が重ならないように、時刻から作る
            _lastId = Math.Max(_lastId + 1, (long)(DateTime.UtcNow - new DateTime(2026, 1, 1)).TotalSeconds);
            Id = _lastId;
            Img = img;
            Hash = ClipboardImage.HashOf(img);
        }

        public Clip(long id) { Id = id; }

        public void Reset()
        {
            _order.Clear();
            _byId.Clear();
            _drawing = null;
        }

        public void Begin(int id, int color, int width)
        {
            if (_byId.TryGetValue(id, out var old)) _order.Remove(old);
            _drawing = new Stroke { Id = id, Color = Math.Max(0, Math.Min(3, color)), Width = Math.Max(0, Math.Min(2, width)) };
            _byId[id] = _drawing;
            _order.Add(_drawing);
        }

        public void Add(float x, float y, float p)
        {
            if (_drawing == null) return;
            _drawing.Pts.Add(new PointF(x, y));
            _drawing.Pr.Add(p);
        }

        public void SetHidden(IEnumerable<int> ids, bool hidden)
        {
            foreach (int id in ids)
                if (_byId.TryGetValue(id, out var s)) s.Hidden = hidden;
        }

        // 元の大きさの絵に線を載せる（withImage が false なら線だけで、背景は透明）
        public Bitmap Render(bool withImage)
        {
            var bmp = new Bitmap(Img.Width, Img.Height, PixelFormat.Format32bppArgb);
            using (var g = Graphics.FromImage(bmp))
            {
                if (withImage) g.DrawImage(Img, new Rectangle(0, 0, bmp.Width, bmp.Height), 0, 0, Img.Width, Img.Height, GraphicsUnit.Pixel);
                g.SmoothingMode = SmoothingMode.AntiAlias;
                foreach (var s in _order)
                    if (!s.Hidden) Canvas.DrawStroke(g, s, bmp.Size, Scale);
            }
            return bmp;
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
