using System;
using System.Drawing;
using System.Drawing.Imaging;
using System.Windows.Forms;

namespace M5PcPen
{
    // 透明度つきの絵（32 ビット、あらかじめ α を掛けた形）。Windows の DIB の上に GDI+ の Bitmap をかぶせ、
    // 描いた結果をコピーせずにそのまま UpdateLayeredWindow へ渡す
    internal sealed class Surface : IDisposable
    {
        public readonly int W, H;
        public readonly IntPtr Dc;
        public readonly IntPtr Bits;
        public readonly Bitmap Bmp;
        readonly IntPtr _hbmp, _old;

        public Surface(int w, int h)
        {
            W = Math.Max(1, w);
            H = Math.Max(1, h);
            var bmi = new Native.BITMAPINFOHEADER
            {
                biSize = 40, biWidth = W, biHeight = -H, biPlanes = 1, biBitCount = 32, biCompression = 0,
            };
            IntPtr screen = Native.GetDC(IntPtr.Zero);
            Dc = Native.CreateCompatibleDC(screen);
            Native.ReleaseDC(IntPtr.Zero, screen);
            _hbmp = Native.CreateDIBSection(Dc, ref bmi, 0, out Bits, IntPtr.Zero, 0);
            if (_hbmp == IntPtr.Zero)
                throw new OutOfMemoryException("CreateDIBSection");
            _old = Native.SelectObject(Dc, _hbmp);
            Bmp = new Bitmap(W, H, W * 4, PixelFormat.Format32bppPArgb, Bits);
        }

        public long Bytes => (long)W * H * 4;

        public void Clear() => Native.ZeroMemory(Bits, (UIntPtr)Bytes);

        public void CopyFrom(Surface s) => Native.CopyMemory(Bits, s.Bits, (UIntPtr)Math.Min(Bytes, s.Bytes));

        public Graphics G()
        {
            var g = Graphics.FromImage(Bmp);
            g.SmoothingMode = System.Drawing.Drawing2D.SmoothingMode.AntiAlias;
            g.CompositingQuality = System.Drawing.Drawing2D.CompositingQuality.HighSpeed;
            return g;
        }

        public void Dispose()
        {
            Bmp.Dispose();
            Native.SelectObject(Dc, _old);
            Native.DeleteObject(_hbmp);
            Native.DeleteDC(Dc);
        }
    }

    // マウスを素通りさせる、いちばん手前の透明な窓
    internal class LayeredWindow : Form
    {
        public LayeredWindow()
        {
            FormBorderStyle = FormBorderStyle.None;
            ShowInTaskbar = false;
            StartPosition = FormStartPosition.Manual;
            AutoScaleMode = AutoScaleMode.None;
            TopMost = true;
        }

        protected override bool ShowWithoutActivation => true;

        protected override CreateParams CreateParams
        {
            get
            {
                var cp = base.CreateParams;
                cp.Style = Native.WS_POPUP;
                cp.ExStyle |= Native.WS_EX_LAYERED | Native.WS_EX_TRANSPARENT | Native.WS_EX_TOOLWINDOW |
                              Native.WS_EX_NOACTIVATE | Native.WS_EX_TOPMOST;
                return cp;
            }
        }

        protected override void WndProc(ref Message m)
        {
            // 画面の拡大率が違うモニターへ動かしても、Windows に大きさを変えさせない（本当のドットで置いている）
            if (m.Msg == Native.WM_DPICHANGED)
                return;
            base.WndProc(ref m);
        }

        // 絵を (x, y) に出す（画面全体の座標、本当のドット）
        public void Push(Surface s, int x, int y)
        {
            if (!IsHandleCreated)
                return;
            var dst = new Native.POINT(x, y);
            var size = new Native.SIZE(s.W, s.H);
            var src = new Native.POINT(0, 0);
            var blend = new Native.BLENDFUNCTION
            {
                BlendOp = Native.AC_SRC_OVER, SourceConstantAlpha = 255, AlphaFormat = Native.AC_SRC_ALPHA,
            };
            IntPtr screen = Native.GetDC(IntPtr.Zero);
            Native.UpdateLayeredWindow(Handle, screen, ref dst, ref size, s.Dc, ref src, 0, ref blend, Native.ULW_ALPHA);
            Native.ReleaseDC(IntPtr.Zero, screen);
        }

        public void KeepOnTop()
        {
            if (IsHandleCreated)
                Native.SetWindowPos(Handle, Native.HWND_TOPMOST, 0, 0, 0, 0,
                    Native.SWP_NOMOVE | Native.SWP_NOSIZE | Native.SWP_NOACTIVATE);
        }
    }
}
