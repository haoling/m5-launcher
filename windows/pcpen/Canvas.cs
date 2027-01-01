using System;
using System.Collections.Generic;
using System.Drawing;
using System.Drawing.Drawing2D;

namespace M5PcPen
{
    // 線（Scribe が決めた番号で持つ）。座標は画面の左上 0・右下 1 にならしたもの
    internal sealed class Stroke
    {
        public int Id, Color, Width;
        public bool Hidden;
        public readonly List<PointF> Pts = new List<PointF>();
        public readonly List<float> Pr = new List<float>();
    }

    // 画面に重ねる透明な層: 線を持ち、絵にして LayeredWindow に出す
    internal sealed class Canvas : IDisposable
    {
        // 色: 0 黒・1 赤・2 青・3 マーカー（黄、半透明）。Scribe 側の COLORS と同じ並び
        static readonly Color[] Colors =
        {
            Color.FromArgb(255, 32, 32, 32), Color.FromArgb(255, 229, 57, 53), Color.FromArgb(255, 30, 99, 214),
            Color.FromArgb(110, 255, 214, 0),
        };
        public const int Marker = 3;
        // 太さ（1080 ドットの高さの画面でのドット）。細・中・太
        static readonly float[] Widths = { 2.5f, 5f, 10f };
        const float MarkerWidth = 26f;

        readonly LayeredWindow _win = new LayeredWindow();
        readonly LayeredWindow _cursor = new LayeredWindow();
        readonly List<Stroke> _order = new List<Stroke>();
        readonly Dictionary<int, Stroke> _byId = new Dictionary<int, Stroke>();
        Surface _ink, _frame, _cur;
        Rectangle _bounds;
        Stroke _drawing;
        bool _dirty, _visible = true;
        int _curX = int.MinValue, _curY, _curMode = -1;
        public float Scale => _bounds.Height / 1080f;

        public Rectangle Bounds => _bounds;

        public bool Visible
        {
            get => _visible;
            set
            {
                if (_visible == value) return;
                _visible = value;
                if (value) { _win.Show(); _dirty = true; } else _win.Hide();
            }
        }

        public void SetBounds(Rectangle b)
        {
            if (b == _bounds && _ink != null) return;
            _bounds = b;
            _ink?.Dispose();
            _frame?.Dispose();
            _ink = new Surface(b.Width, b.Height);
            _frame = new Surface(b.Width, b.Height);
            if (_visible && !_win.Visible) _win.Show();
            Native.SetWindowPos(_win.Handle, Native.HWND_TOPMOST, b.X, b.Y, b.Width, b.Height, Native.SWP_NOACTIVATE);
            Redraw();
        }

        // --- Scribe からの命令

        public void Reset()
        {
            _order.Clear();
            _byId.Clear();
            _drawing = null;
            Redraw();
        }

        public void Begin(int id, int color, int width)
        {
            End();
            var s = new Stroke { Id = id, Color = Math.Max(0, Math.Min(Colors.Length - 1, color)), Width = Math.Max(0, Math.Min(Widths.Length - 1, width)) };
            if (_byId.TryGetValue(id, out var old)) _order.Remove(old);
            _byId[id] = s;
            _order.Add(s);
            _drawing = s;
        }

        public void Add(float x, float y, float p)
        {
            var s = _drawing;
            if (s == null) return;
            s.Pts.Add(new PointF(x, y));
            s.Pr.Add(p);
            if (s.Color == Marker)
            {
                _dirty = true; // マーカーは重なりで濃くならないよう、線全体を毎回まとめて描く（Flush で）
                return;
            }
            using (var g = _ink.G())
                DrawSegment(g, s, s.Pts.Count - 1);
            _dirty = true;
        }

        public void End()
        {
            var s = _drawing;
            if (s == null) return;
            _drawing = null;
            if (s.Color == Marker)
            {
                using (var g = _ink.G())
                    DrawStroke(g, s);
                _dirty = true;
            }
        }

        public void SetHidden(IEnumerable<int> ids, bool hidden)
        {
            bool any = false;
            foreach (int id in ids)
                if (_byId.TryGetValue(id, out var s) && s.Hidden != hidden)
                {
                    s.Hidden = hidden;
                    any = true;
                }
            if (any) Redraw();
        }

        public int Count
        {
            get
            {
                int n = 0;
                foreach (var s in _order) if (!s.Hidden) n++;
                return n;
            }
        }

        // ペンの位置の印。mode: 0 消す・1 ペン・2 消しゴム。color はペンの色
        public void Cursor(float x, float y, int mode, int color)
        {
            if (mode <= 0)
            {
                if (_curMode > 0) _cursor.Hide();
                _curMode = 0;
                return;
            }
            int size = (int)(Math.Max(28, (mode == 2 ? 60 : 22) * Scale)) | 1;
            if (_cur == null || _cur.W != size || _curMode != mode || color != _curColor)
            {
                _cur?.Dispose();
                _cur = new Surface(size, size);
                _cur.Clear();
                using (var g = _cur.G())
                {
                    float r = size / 2f - 2;
                    var c = mode == 2 ? Color.FromArgb(220, 90, 90, 90) : Colors[Math.Max(0, Math.Min(Colors.Length - 1, color))];
                    var solid = Color.FromArgb(230, c.R, c.G, c.B);
                    using (var white = new Pen(Color.FromArgb(200, 255, 255, 255), 4f))
                    using (var pen = new Pen(solid, 2f))
                    {
                        g.DrawEllipse(white, size / 2f - r, size / 2f - r, 2 * r, 2 * r);
                        g.DrawEllipse(pen, size / 2f - r, size / 2f - r, 2 * r, 2 * r);
                    }
                    if (mode == 1)
                        using (var dot = new SolidBrush(solid))
                            g.FillEllipse(dot, size / 2f - 2.5f, size / 2f - 2.5f, 5, 5);
                }
                _curColor = color;
                _curX = int.MinValue;
            }
            int px = _bounds.X + (int)(x * _bounds.Width) - size / 2;
            int py = _bounds.Y + (int)(y * _bounds.Height) - size / 2;
            if (_curMode <= 0) { _cursor.Show(); _cursor.KeepOnTop(); }
            _curMode = mode;
            if (px != _curX || py != _curY)
            {
                _curX = px;
                _curY = py;
                _cursor.Push(_cur, px, py);
            }
        }

        int _curColor = -1;

        // 溜まった変更を画面に出す（タイマーから呼ぶ）
        public void Flush()
        {
            if (!_dirty || _ink == null) return;
            _dirty = false;
            if (!_visible) return;
            var s = _drawing;
            if (s != null && s.Color == Marker)
            {
                _frame.CopyFrom(_ink);
                using (var g = _frame.G())
                    DrawStroke(g, s);
                _win.Push(_frame, _bounds.X, _bounds.Y);
            }
            else
                _win.Push(_ink, _bounds.X, _bounds.Y);
        }

        // 保存用の絵: 線だけ（背景は透明）か、書く画面を撮った上に線
        public Bitmap Render(bool withScreen)
        {
            var bmp = new Bitmap(_bounds.Width, _bounds.Height, System.Drawing.Imaging.PixelFormat.Format32bppArgb);
            using (var g = Graphics.FromImage(bmp))
            {
                if (withScreen)
                    g.CopyFromScreen(_bounds.X, _bounds.Y, 0, 0, _bounds.Size, CopyPixelOperation.SourceCopy); // この層は写らない
                if (_ink != null)
                    g.DrawImage(_ink.Bmp, 0, 0);
                if (_drawing != null && _drawing.Color == Marker)
                {
                    g.SmoothingMode = SmoothingMode.AntiAlias;
                    DrawStroke(g, _drawing);
                }
            }
            return bmp;
        }

        public void KeepOnTop()
        {
            _win.KeepOnTop();
            if (_curMode > 0) _cursor.KeepOnTop();
        }

        // --- 描く

        void Redraw()
        {
            if (_ink == null) return;
            _ink.Clear();
            using (var g = _ink.G())
                foreach (var s in _order)
                    if (!s.Hidden && s != _drawing)
                        DrawStroke(g, s);
            if (_drawing != null && _drawing.Color != Marker)
                using (var g = _ink.G())
                    DrawStroke(g, _drawing);
            _dirty = true;
        }

        void DrawSegment(Graphics g, Stroke s, int i) => DrawSegment(g, s, i, _bounds.Size, Scale);

        void DrawStroke(Graphics g, Stroke s) => DrawStroke(g, s, _bounds.Size, Scale);

        // size の大きさの絵に描く（切り抜き Clip からも使う）。scale は線の太さの倍率
        static PointF Px(PointF p, Size size) => new PointF(p.X * size.Width, p.Y * size.Height);

        static float WidthAt(Stroke s, int i, float scale)
        {
            float p = i < s.Pr.Count ? s.Pr[i] : 1f;
            return Math.Max(1f, Widths[s.Width] * scale * (0.35f + 0.65f * p));
        }

        static void DrawSegment(Graphics g, Stroke s, int i, Size size, float scale)
        {
            var c = Colors[s.Color];
            if (i == 0)
            {
                float w = WidthAt(s, 0, scale);
                var p = Px(s.Pts[0], size);
                using (var b = new SolidBrush(c))
                    g.FillEllipse(b, p.X - w / 2, p.Y - w / 2, w, w);
                return;
            }
            float wd = (WidthAt(s, i - 1, scale) + WidthAt(s, i, scale)) / 2;
            using (var pen = new Pen(c, wd) { StartCap = LineCap.Round, EndCap = LineCap.Round })
                g.DrawLine(pen, Px(s.Pts[i - 1], size), Px(s.Pts[i], size));
        }

        public static void DrawStroke(Graphics g, Stroke s, Size size, float scale)
        {
            if (s.Pts.Count == 0) return;
            if (s.Color != Marker)
            {
                for (int i = 0; i < s.Pts.Count; i++)
                    DrawSegment(g, s, i, size, scale);
                return;
            }
            float w = MarkerWidth * scale * (1 + 0.5f * s.Width);
            var c = Colors[Marker];
            if (s.Pts.Count == 1)
            {
                var p = Px(s.Pts[0], size);
                using (var b = new SolidBrush(c))
                    g.FillEllipse(b, p.X - w / 2, p.Y - w / 2, w, w);
                return;
            }
            var pts = new PointF[s.Pts.Count];
            for (int i = 0; i < pts.Length; i++) pts[i] = Px(s.Pts[i], size);
            using (var pen = new Pen(c, w) { StartCap = LineCap.Round, EndCap = LineCap.Round, LineJoin = LineJoin.Round })
                g.DrawLines(pen, pts);
        }

        public void Dispose()
        {
            _win.Close();
            _cursor.Close();
            _ink?.Dispose();
            _frame?.Dispose();
            _cur?.Dispose();
        }
    }
}
