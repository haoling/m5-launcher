using System;
using System.Collections.Generic;
using System.Drawing;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Threading;
using System.Windows.Forms;

namespace M5PcPen
{
    // PC に書く（Windows 側）。タスクバーの通知領域にペンの印を出して常駐し、Scribe から来た線を画面の上の透明な層に描く。
    // 層はマウスを素通りさせるので、下のアプリはそのまま使える
    internal static class Program
    {
        [STAThread]
        static void Main()
        {
            using (var mutex = new Mutex(true, "M5PcPen.single", out bool first))
            {
                if (!first)
                {
                    MessageBox.Show("PC に書く はもう動いています（画面右下の通知領域にあります）。", "PC に書く");
                    return;
                }
                Application.EnableVisualStyles();
                Application.SetCompatibleTextRenderingDefault(false);
                Application.Run(new App());
            }
        }
    }

    internal sealed class App : ApplicationContext
    {
        readonly Server _server = new Server();
        readonly Canvas _canvas = new Canvas();
        readonly NotifyIcon _tray = new NotifyIcon();
        readonly System.Windows.Forms.Timer _timer = new System.Windows.Forms.Timer { Interval = 8 };
        readonly ToolStripMenuItem _status = new ToolStripMenuItem("Scribe を待っています") { Enabled = false };
        readonly ToolStripMenuItem _show = new ToolStripMenuItem("線を見せる") { Checked = true, CheckOnClick = true };
        readonly ToolStripMenuItem _auto = new ToolStripMenuItem("切り抜き（クリップボードの画像）を自動で Kindle へ") { Checked = true, CheckOnClick = true };
        readonly ClipboardWatcher _watcher = new ClipboardWatcher();
        // 切り抜き: _next は最後にコピーされたもの（Kindle がまだ開いていないこともある）、_clip は Kindle が書いているもの（null なら PC の画面に書いている）
        Clip _next, _clip;
        readonly ToolStripMenuItem _screens = new ToolStripMenuItem("書く画面");
        readonly string _confPath = Path.Combine(
            Environment.GetFolderPath(Environment.SpecialFolder.ApplicationData), "M5PcPen", "settings.txt");
        string _screenName;
        int _color;
        int _tick;
        bool _scribeHidden; // Scribe から「線を隠す」と言われている
        volatile bool _displayChanged;

        public App()
        {
            LoadConf();
            var menu = new ContextMenuStrip();
            menu.Items.Add(_status);
            menu.Items.Add(new ToolStripSeparator());
            _show.CheckedChanged += (s, e) => ApplyVisible();
            menu.Items.Add(_show);
            menu.Items.Add("線を全部消す", null, (s, e) => ClearAll());
            menu.Items.Add(_screens);
            menu.Items.Add(new ToolStripSeparator());
            menu.Items.Add("クリップボードの画像を Kindle へ", null, (s, e) => { if (!TakeClipboard(true)) Say("クリップボードに画像がありません"); });
            _auto.CheckedChanged += (s, e) => SaveConf();
            menu.Items.Add(_auto);
            menu.Items.Add(new ToolStripSeparator());
            menu.Items.Add("終わる", null, (s, e) => Quit());
            menu.Opening += (s, e) => FillScreens();
            _tray.ContextMenuStrip = menu;
            _tray.Icon = MakeIcon(false);
            _tray.Text = "PC に書く";
            _tray.Visible = true;
            _tray.DoubleClick += (s, e) => { _show.Checked = !_show.Checked; };

            UseScreen(FindScreen(_screenName));
            // 画面の構成が変わったら（別のスレッドから来ることがあるので、Tick で）層を合わせ直す
            Microsoft.Win32.SystemEvents.DisplaySettingsChanged += (s, e) => _displayChanged = true;
            try
            {
                _server.Start();
            }
            catch (Exception ex)
            {
                MessageBox.Show("Scribe を待つ口（TCP " + Server.TcpPort + " 番）を開けませんでした。\n" + ex.Message, "PC に書く");
            }
            _tray.ShowBalloonTip(4000, "PC に書く", "Scribe で「PC に書く」を開くと、この PC が出ます。" +
                "初めてのときに Windows の「アクセスを許可」が出たら、許可してください。", ToolTipIcon.Info);
            _watcher.Changed += () => { if (_auto.Checked) TakeClipboard(false); };
            _timer.Tick += (s, e) => Tick();
            _timer.Start();
        }

        // --- 画面（モニター）

        static Screen FindScreen(string name) =>
            Screen.AllScreens.FirstOrDefault(s => s.DeviceName == name) ?? Screen.PrimaryScreen;

        void UseScreen(Screen s)
        {
            _screenName = s.DeviceName;
            _canvas.SetBounds(s.Bounds);
            _server.Capture = new Capture(s.Bounds);
            _server.ScreenW = s.Bounds.Width;
            _server.ScreenH = s.Bounds.Height;
            _server.SendScreen();
            SaveConf();
        }

        void FillScreens()
        {
            _screens.DropDownItems.Clear();
            int i = 1;
            foreach (var s in Screen.AllScreens)
            {
                var b = s.Bounds;
                var item = new ToolStripMenuItem($"画面 {i++}（{b.Width}×{b.Height}{(s.Primary ? "・メイン" : "")}）")
                {
                    Checked = s.DeviceName == _screenName,
                };
                var screen = s;
                item.Click += (o, e) => UseScreen(screen);
                _screens.DropDownItems.Add(item);
            }
        }

        void ApplyVisible() => _canvas.Visible = _show.Checked && !_scribeHidden;

        void ClearAll()
        {
            // 線は Scribe が持っているので、Scribe に消してもらう（Scribe で「戻す」もできる）。つながっていなければここで消す
            if (_server.Peer != null) _server.Send("C");
            else _canvas.Reset();
        }

        // --- Scribe からの行

        void Tick()
        {
            if (_displayChanged)
            {
                _displayChanged = false;
                UseScreen(FindScreen(_screenName));
            }
            int n = 0;
            while (n++ < 2000 && _server.Lines.TryDequeue(out var line))
            {
                try { Apply(line); }
                catch (Exception ex) { System.Diagnostics.Debug.WriteLine("bad line: " + line + " " + ex.Message); }
            }
            _canvas.Flush();
            if (++_tick % 250 == 0) _canvas.KeepOnTop(); // ほかの「いちばん手前」の窓に隠されないように、ときどき前に出す
        }

        // --- 切り抜き

        void Say(string text) => _tray.ShowBalloonTip(3000, "PC に書く", text, ToolTipIcon.None);

        // クリップボードの画像を Kindle に知らせる。asked はメニューから頼まれたとき（同じ絵でももう一度送る）
        bool TakeClipboard(bool asked)
        {
            var img = ClipboardImage.Read(asked);
            if (img == null) return false;
            var c = new Clip(img);
            if (!asked && _next != null && _next.Hash == c.Hash && (DateTime.UtcNow - _next.Time).TotalSeconds < 5)
            {
                c.Dispose(); // 1 回の切り抜きで、何度も知らせが来ることがある
                return true;
            }
            if (_next != null && _next != _clip) _next.Dispose();
            _next = c;
            OfferClip();
            if (asked && _server.Peer == null) Say("Kindle で「PC に書く」を開くと、この画像が出ます");
            return true;
        }

        void OfferClip()
        {
            // Kindle が一度開いたものと、古いものは、つなぎ直しても出さない
            if (_next == null || _next.Opened || (DateTime.UtcNow - _next.Time).TotalMinutes > 5) return;
            _server.Send($"Q {_next.Id} {_next.Img.Width} {_next.Img.Height}");
        }

        // これから来る線の相手を選ぶ。無い番号（PC のアプリを起動し直したなど）なら、絵の無いものとして受ける
        void Target(long id, float scale)
        {
            var old = _clip;
            _clip = id == 0 ? null : old != null && old.Id == id ? old : _next != null && _next.Id == id ? _next : new Clip(id);
            if (_clip != null)
            {
                _clip.Scale = scale;
                _clip.Opened = true;
                _canvas.Cursor(0, 0, 0, 0);
            }
            if (old != null && old != _clip && old != _next) old.Dispose();
        }

        void SendClipImage(string[] a)
        {
            if (_clip == null || _clip.Id != long.Parse(a[1])) return;
            if (_clip.Img == null) { _server.Send($"L {_clip.Id} 0"); return; }
            _server.SendClip(_clip.Id, Capture.Encode(_clip.Img, int.Parse(a[2]), int.Parse(a[3]), a.Length > 4 && a[4] == "1"));
        }

        void CopyClip(string id)
        {
            bool ok = false;
            if (_clip != null && _clip.Img != null && _clip.Id == long.Parse(id))
                try
                {
                    using (var bmp = _clip.Render(true))
                        ClipboardImage.Write(bmp);
                    ok = true;
                    Say("書き込んだ画像をクリップボードに入れました。貼り付けられます");
                }
                catch (Exception ex) { System.Diagnostics.Debug.WriteLine("clipboard: " + ex.Message); }
            _server.Send($"L {id} {(ok ? 1 : 0)}");
        }

        static float F(string s) => int.Parse(s, CultureInfo.InvariantCulture) / 10000f;

        void Apply(string line)
        {
            var a = line.Split(' ');
            switch (a[0])
            {
                case "!connected":
                    _status.Text = _server.Peer + " とつながっています";
                    _tray.Icon = MakeIcon(true);
                    _tray.Text = "PC に書く: " + _server.Peer;
                    _tray.ShowBalloonTip(2000, "PC に書く", _server.Peer + " とつながりました", ToolTipIcon.None);
                    OfferClip(); // つながる前に切り抜いていたら出す
                    break;
                case "!disconnected":
                    _status.Text = "Scribe を待っています";
                    _tray.Icon = MakeIcon(false);
                    _tray.Text = "PC に書く";
                    _canvas.Cursor(0, 0, 0, 0);
                    break;
                case "Z": // 全部消して、これから送り直す
                    if (_clip != null) _clip.Reset(); else _canvas.Reset();
                    break;
                case "D": // D <番号> <太さの倍率×1000>: これから来る線の相手（0 なら画面）
                    Target(long.Parse(a[1]), a.Length > 2 ? int.Parse(a[2]) / 1000f : 1f);
                    break;
                case "T": // T <番号> <幅> <高さ> <カラー>: 切り抜きの絵が欲しい
                    SendClipImage(a);
                    break;
                case "U": // U <番号>: 線を載せてクリップボードへ
                    CopyClip(a[1]);
                    break;
                case "B": // B <番号> <色> <太さ>
                    _color = int.Parse(a[2]);
                    if (_clip != null) _clip.Begin(int.Parse(a[1]), _color, int.Parse(a[3]));
                    else _canvas.Begin(int.Parse(a[1]), _color, int.Parse(a[3]));
                    break;
                case "P": // P <x> <y> <筆圧> [<x> <y> <筆圧> ...]（0〜10000）
                    for (int i = 1; i + 2 < a.Length; i += 3)
                        if (_clip != null) _clip.Add(F(a[i]), F(a[i + 1]), F(a[i + 2]));
                        else _canvas.Add(F(a[i]), F(a[i + 1]), F(a[i + 2]));
                    break;
                case "E":
                    if (_clip == null) _canvas.End();
                    break;
                case "X": // X <番号>...: 隠す（消した・戻した）
                case "R": // R <番号>...: また見せる
                    var ids = a.Skip(1).Where(t => t.Length > 0).Select(int.Parse);
                    if (_clip != null) _clip.SetHidden(ids, a[0] == "X");
                    else _canvas.SetHidden(ids, a[0] == "X");
                    break;
                case "O": // O <x> <y> <0 消す|1 ペン|2 消しゴム> <色>
                    _canvas.Cursor(F(a[1]), F(a[2]), int.Parse(a[3]), a.Length > 4 ? int.Parse(a[4]) : _color);
                    break;
                case "W": // W 0|1: ダウンロードフォルダに保存（0 線だけ・1 線と画面）
                    Save(a.Length > 1 && a[1] == "1");
                    break;
                case "V": // V 0|1: 線を隠す・見せる
                    _scribeHidden = a.Length > 1 && a[1] == "0";
                    ApplyVisible();
                    break;
            }
        }

        void Save(bool withScreen)
        {
            try
            {
                string dir = Native.Downloads();
                Directory.CreateDirectory(dir);
                string name = (_clip != null ? "pcpen-clip-" : "pcpen-") + DateTime.Now.ToString("yyyyMMdd-HHmmss") + (withScreen ? "" : "-lines") + ".png";
                if (_clip != null && _clip.Img == null) throw new InvalidOperationException("元の切り抜きがありません");
                using (var bmp = _clip != null ? _clip.Render(withScreen) : _canvas.Render(withScreen))
                    bmp.Save(Path.Combine(dir, name), System.Drawing.Imaging.ImageFormat.Png);
                _server.Send("K " + name);
                _tray.ShowBalloonTip(3000, "PC に書く", "ダウンロードに保存しました: " + name, ToolTipIcon.None);
            }
            catch (Exception ex)
            {
                _server.Send("K （失敗: " + ex.Message.Replace("\n", " ") + "）");
            }
        }

        // --- 設定・後片付け

        void LoadConf()
        {
            try
            {
                foreach (var l in File.ReadAllLines(_confPath))
                    if (l.StartsWith("screen=")) _screenName = l.Substring(7);
                    else if (l == "auto=0") _auto.Checked = false;
            }
            catch (Exception) { }
        }

        void SaveConf()
        {
            try
            {
                Directory.CreateDirectory(Path.GetDirectoryName(_confPath));
                File.WriteAllLines(_confPath, new[] { "screen=" + _screenName, "auto=" + (_auto.Checked ? "1" : "0") });
            }
            catch (Exception) { }
        }

        void Quit()
        {
            _timer.Stop();
            _watcher.Dispose();
            _tray.Visible = false;
            _server.Dispose();
            _canvas.Dispose();
            ExitThread();
        }

        // 通知領域の印（ペン先）。つながっていれば青、待っている間は灰色
        static Icon MakeIcon(bool on)
        {
            using (var bmp = new Bitmap(32, 32))
            {
                using (var g = Graphics.FromImage(bmp))
                {
                    g.SmoothingMode = System.Drawing.Drawing2D.SmoothingMode.AntiAlias;
                    var c = on ? Color.FromArgb(30, 99, 214) : Color.FromArgb(120, 120, 120);
                    using (var b = new SolidBrush(c))
                    {
                        g.FillPolygon(b, new[] { new PointF(22, 3), new PointF(29, 10), new PointF(11, 28), new PointF(4, 21) });
                        g.FillPolygon(b, new[] { new PointF(3, 23), new PointF(9, 29), new PointF(1, 31) });
                    }
                    using (var w = new Pen(Color.White, 2))
                        g.DrawLine(w, 19, 6, 26, 13);
                }
                return Icon.FromHandle(bmp.GetHicon());
            }
        }
    }
}
