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
    // Kindle とのやりとり（Windows 側）。タスクバーの通知領域にペンの印を出して常駐する。
    //  - 手書きノートへ: クリップボードにコピーされた画像を送り、書き込んだものをクリップボードに戻す
    //  - PC リモコンへ: 画面を見せ、マウスを動かし、書いた線を画面の上の透明な層に描く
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
                    MessageBox.Show("M5PcPen はもう動いています（画面右下の通知領域にあります）。", "M5PcPen");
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
        readonly ToolStripMenuItem _status = new ToolStripMenuItem("Kindle を待っています") { Enabled = false };
        readonly ToolStripMenuItem _show = new ToolStripMenuItem("線を見せる") { Checked = true, CheckOnClick = true };
        readonly ToolStripMenuItem _auto = new ToolStripMenuItem("切り抜き（クリップボードの画像）を自動で Kindle へ") { Checked = true, CheckOnClick = true };
        readonly ClipboardWatcher _watcher = new ClipboardWatcher();
        readonly List<Clip> _clips = new List<Clip>(); // 切り抜き（古い順。新しい方から 10 枚だけ覚えておく）
        readonly HashSet<string> _keys = new HashSet<string>(); // 許可した Kindle の鍵
        bool _asking, _leftDown;
        readonly ToolStripMenuItem _screens = new ToolStripMenuItem("書く画面");
        readonly string _confPath = Path.Combine(
            Environment.GetFolderPath(Environment.SpecialFolder.ApplicationData), "M5PcPen", "settings.txt");
        string _screenName;
        int _color;
        int _tick;
        bool _kindleHidden; // Kindle から「線を隠す」と言われている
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
            menu.Items.Add("Kindle の許可を全部取り消す", null, (s, e) => Forget());
            menu.Items.Add(new ToolStripSeparator());
            menu.Items.Add("終わる", null, (s, e) => Quit());
            menu.Opening += (s, e) => FillScreens();
            _tray.ContextMenuStrip = menu;
            _tray.Icon = MakeIcon(false);
            _tray.Text = "M5PcPen";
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
                MessageBox.Show("Kindle を待つ口（TCP " + Server.TcpPort + " 番）を開けませんでした。\n" + ex.Message, "M5PcPen");
            }
            _tray.ShowBalloonTip(4000, "M5PcPen", "Kindle の「PC リモコン」か「手書きノート」から、この PC につなげます。" +
                "初めてのときに Windows の「アクセスを許可」が出たら、許可してください。", ToolTipIcon.Info);
            _server.IsAllowed = k => { lock (_keys) return _keys.Contains(k); };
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

        void ApplyVisible() => _canvas.Visible = _show.Checked && !_kindleHidden;

        void ClearAll()
        {
            // 線は Kindle が持っているので、Kindle に消してもらう（Kindle で「戻す」もできる）。つながっていなければここで消す
            if (_server.HasScreen) _server.Send("C");
            else _canvas.Reset();
        }

        // --- Kindle からの行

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
                try { Apply(line.Key, line.Value); }
                catch (Exception ex) { System.Diagnostics.Debug.WriteLine("bad line: " + line.Value + " " + ex.Message); }
            }
            _canvas.Flush();
            if (++_tick % 250 == 0) _canvas.KeepOnTop(); // ほかの「いちばん手前」の窓に隠されないように、ときどき前に出す
        }

        // --- 切り抜き

        void Say(string text) => _tray.ShowBalloonTip(3000, "M5PcPen", text, ToolTipIcon.None);

        // クリップボードの画像を Kindle に知らせる。asked はメニューから頼まれたとき（同じ絵でももう一度送る）
        bool TakeClipboard(bool asked)
        {
            var img = ClipboardImage.Read(asked);
            if (img == null) return false;
            var c = new Clip(img);
            var last = _clips.LastOrDefault();
            if (!asked && last != null && last.Hash == c.Hash && (DateTime.UtcNow - last.Time).TotalSeconds < 5)
            {
                c.Dispose(); // 1 回の切り抜きで、何度も知らせが来ることがある
                return true;
            }
            _clips.Add(c);
            while (_clips.Count > 10) { _clips[0].Dispose(); _clips.RemoveAt(0); }
            int n = _server.SendNotes($"Q {c.Id} {img.Width} {img.Height}");
            if (asked && n == 0) Say("Kindle で「手書きノート」を開くと、この画像が出ます");
            return true;
        }

        // つなぐ前に切り抜いていたら出す。Kindle が一度開いたものと、古いものは出さない
        void OfferClip(Client to)
        {
            var c = _clips.LastOrDefault();
            if (c == null || c.Opened || (DateTime.UtcNow - c.Time).TotalMinutes > 5) return;
            to.Send($"Q {c.Id} {c.Img.Width} {c.Img.Height}");
        }

        // --- 許可

        void Ask(Client c)
        {
            if (_asking) { c.Send("A 0"); c.Close(); return; }
            _asking = true;
            try
            {
                DialogResult r;
                using (var top = new Form { TopMost = true, ShowInTaskbar = false, StartPosition = FormStartPosition.CenterScreen })
                {
                    var h = top.Handle; // 出さない窓を親にして、いちばん手前に出す
                    r = MessageBox.Show(top, "Kindle「" + c.Name + "」が、この PC につなごうとしています。許可しますか？\n\n" +
                        "許可すると、この Kindle から、画面を見る・マウスを動かす・クリップボードの画像を受け取って書き戻す、ができるようになります。\n" +
                        "自分の Kindle を今つないだのでなければ、「いいえ」を選んでください。", "M5PcPen", MessageBoxButtons.YesNo,
                        MessageBoxIcon.Question, MessageBoxDefaultButton.Button2);
                }
                if (r != DialogResult.Yes) { c.Send("A 0"); c.Close(); return; }
                lock (_keys) _keys.Add(c.Key);
                SaveConf();
                _server.Accept(c);
            }
            finally { _asking = false; }
        }

        void Forget()
        {
            lock (_keys) _keys.Clear();
            SaveConf();
            _server.DropAll();
            Say("許可を取り消しました。次につないだときに、また聞きます");
        }

        // --- 手書きノートからの行

        void ApplyNote(Client from, string[] a)
        {
            switch (a[0])
            {
                case "T": // T <番号> <幅> <高さ> <カラー>: 切り抜きの絵が欲しい
                {
                    var c = _clips.Find(x => x.Id == long.Parse(a[1]));
                    if (c == null) { from.Send($"L {a[1]} 0"); return; }
                    c.Opened = true;
                    from.SendClip(c.Id, Capture.Encode(c.Img, int.Parse(a[2]), int.Parse(a[3]), a.Length > 4 && a[4] == "1"));
                    break;
                }
                case "J": // J <番号> <rrggbb> <濃さ 0〜255> <1 塗り + 2 下が透ける>: 線を始める（番号は切り抜き）
                {
                    from.Work = _clips.Find(x => x.Id == long.Parse(a[1]));
                    int f = int.Parse(a[4]);
                    from.Work?.Items.Add(new ClipItem
                    {
                        Color = Color.FromArgb(int.Parse(a[3]), Color.FromArgb(Convert.ToInt32(a[2], 16))),
                        Fill = (f & 1) != 0, Multiply = (f & 2) != 0,
                    });
                    break;
                }
                case "P": // P <x> <y> <半径> ...（切り抜きのドットの 8 倍）
                    if (from.Work == null || from.Work.Items.Count == 0) break;
                    var it = from.Work.Items[from.Work.Items.Count - 1];
                    for (int i = 1; i + 2 < a.Length; i += 3)
                    {
                        it.Pts.Add(new PointF(int.Parse(a[i]) / 8f, int.Parse(a[i + 1]) / 8f));
                        it.R.Add(int.Parse(a[i + 2]) / 8f);
                    }
                    break;
                case "U": // U <番号>: 送った線を載せてクリップボードへ
                    CopyClip(from, a[1]);
                    break;
            }
        }

        void CopyClip(Client from, string id)
        {
            bool ok = false;
            from.Work = null;
            var c = _clips.Find(x => x.Id == long.Parse(id));
            if (c != null)
                try
                {
                    using (var bmp = c.Render())
                        ClipboardImage.Write(bmp);
                    ok = true;
                    Say("書き込んだ画像をクリップボードに入れました。貼り付けられます");
                }
                catch (Exception ex) { System.Diagnostics.Debug.WriteLine("clipboard: " + ex.Message); }
                finally { c.Items.Clear(); }
            from.Send($"L {id} {(ok ? 1 : 0)}");
        }

        // --- リモコンからの行

        // M <x> <y> <0 動かす|1 左を押す|2 左を離す|3 右クリック|4 ホイール> <目盛り>
        void MouseLine(string[] a)
        {
            var b = _canvas.Bounds;
            int x = b.X + (int)(F(a[1]) * (b.Width - 1)), y = b.Y + (int)(F(a[2]) * (b.Height - 1));
            bool sw = Native.Swapped;
            switch (a[3])
            {
                case "0": Native.Mouse(x, y); break;
                case "1": Native.Mouse(x, y, sw ? Native.RightDown : Native.LeftDown); _leftDown = true; break;
                case "2": Native.Mouse(x, y, sw ? Native.RightUp : Native.LeftUp); _leftDown = false; break;
                case "3":
                    Native.Mouse(x, y, sw ? Native.LeftDown : Native.RightDown);
                    Native.Mouse(x, y, sw ? Native.LeftUp : Native.RightUp);
                    break;
                case "4": Native.Mouse(x, y, Native.Wheel, Math.Max(-20, Math.Min(20, int.Parse(a[4]))) * 120); break;
            }
        }

        static float F(string s) => int.Parse(s, CultureInfo.InvariantCulture) / 10000f;

        void ShowPeers()
        {
            string p = _server.Peers;
            _status.Text = p == "" ? "Kindle を待っています" : p + " とつながっています";
            _tray.Icon = MakeIcon(p != "");
            _tray.Text = p == "" ? "M5PcPen" : ("M5PcPen: " + p).Substring(0, Math.Min(60, 9 + p.Length));
        }

        void Apply(Client from, string line)
        {
            var a = line.Split(' ');
            switch (a[0])
            {
                case "!ask": // 窓を出している間もタイマーは回すので、ここから抜けてから聞く
                    SynchronizationContext.Current.Post(o => Ask(from), null);
                    return;
                case "!connected":
                    ShowPeers();
                    if (from.Note) OfferClip(from);
                    return;
                case "!disconnected":
                    ShowPeers();
                    if (from.Note || _server.HasScreen) return;
                    _canvas.Cursor(0, 0, 0, 0);
                    if (_leftDown) { _leftDown = false; Native.Mouse(Cursor.Position.X, Cursor.Position.Y, Native.Swapped ? Native.RightUp : Native.LeftUp); }
                    return;
            }
            if (from.Note) { ApplyNote(from, a); return; }
            switch (a[0])
            {
                case "M":
                    MouseLine(a);
                    break;
                case "Z": // 全部消して、これから送り直す
                    _canvas.Reset();
                    break;
                case "B": // B <番号> <色> <太さ>
                    _color = int.Parse(a[2]);
                    _canvas.Begin(int.Parse(a[1]), _color, int.Parse(a[3]));
                    break;
                case "P": // P <x> <y> <筆圧> [<x> <y> <筆圧> ...]（0〜10000）
                    for (int i = 1; i + 2 < a.Length; i += 3)
                        _canvas.Add(F(a[i]), F(a[i + 1]), F(a[i + 2]));
                    break;
                case "E":
                    _canvas.End();
                    break;
                case "X": // X <番号>...: 隠す（消した・戻した）
                case "R": // R <番号>...: また見せる
                    var ids = a.Skip(1).Where(t => t.Length > 0).Select(int.Parse);
                    _canvas.SetHidden(ids, a[0] == "X");
                    break;
                case "O": // O <x> <y> <0 消す|1 ペン|2 消しゴム> <色>
                    _canvas.Cursor(F(a[1]), F(a[2]), int.Parse(a[3]), a.Length > 4 ? int.Parse(a[4]) : _color);
                    break;
                case "W": // W 0|1: ダウンロードフォルダに保存（0 線だけ・1 線と画面）
                    Save(a.Length > 1 && a[1] == "1");
                    break;
                case "V": // V 0|1: 線を隠す・見せる
                    _kindleHidden = a.Length > 1 && a[1] == "0";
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
                string name = "pcpen-" + DateTime.Now.ToString("yyyyMMdd-HHmmss") + (withScreen ? "" : "-lines") + ".png";
                using (var bmp = _canvas.Render(withScreen))
                    bmp.Save(Path.Combine(dir, name), System.Drawing.Imaging.ImageFormat.Png);
                _server.Send("K " + name);
                _tray.ShowBalloonTip(3000, "M5PcPen", "ダウンロードに保存しました: " + name, ToolTipIcon.None);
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
                    else if (l.StartsWith("key=")) _keys.Add(l.Substring(4));
            }
            catch (Exception) { }
        }

        void SaveConf()
        {
            try
            {
                Directory.CreateDirectory(Path.GetDirectoryName(_confPath));
                lock (_keys)
                    File.WriteAllLines(_confPath, new[] { "screen=" + _screenName, "auto=" + (_auto.Checked ? "1" : "0") }.Concat(_keys.Select(k => "key=" + k)));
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
