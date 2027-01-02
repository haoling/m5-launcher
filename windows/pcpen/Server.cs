using System;
using System.Collections.Concurrent;
using System.Collections.Generic;
using System.Linq;
using System.IO;
using System.Net;
using System.Net.NetworkInformation;
using System.Net.Sockets;
using System.Text;
using System.Threading;

namespace M5PcPen
{
    // つながっている Kindle 1 台
    internal sealed class Client
    {
        public readonly TcpClient Tcp;
        public readonly object SendLock = new object();
        public string Name = "Kindle", Key = "";
        public bool Note;             // 役: 手書きノート（切り抜きのやりとり）なら true、リモコンなら false
        public volatile bool Allowed; // この PC の人が許可した Kindle
        public Clip Work;             // 手書きノートから送られている途中の線（画面側だけが使う）
        public Client(TcpClient c) { Tcp = c; }

        public void Send(string line) => SendRaw(Encoding.UTF8.GetBytes(line + "\n"), null);

        // 行（と、続けて送る中身）を送る。UI のスレッドと読むスレッドの両方から呼ぶので、混ざらないよう 1 つずつ
        public void SendRaw(byte[] head, byte[] body)
        {
            lock (SendLock)
            {
                try
                {
                    var st = Tcp.GetStream();
                    st.Write(head, 0, head.Length);
                    if (body != null) st.Write(body, 0, body.Length);
                }
                catch (Exception) { /* 切れていれば読む側が気づく */ }
            }
        }

        // 切り抜きの絵（番号つき。画面の絵と見分けられるように）
        public void SendClip(long id, byte[] jpg) => SendRaw(Encoding.ASCII.GetBytes($"I {jpg.Length} {id}\n"), jpg);

        public void Close() { try { Tcp.Close(); } catch (Exception) { } }
    }

    // Kindle とのやりとり。
    //  - 1 秒ごとに UDP 47330 番へ「M5PCPEN 1 <TCP の番号> <画面の幅> <高さ> <PC の名前>」を同じネットワーク全体に流す（Kindle が PC を見つける）
    //  - TCP 47331 番で Kindle を待つ。受け取った行は Lines に入れ、画面側（UI のスレッド）が取り出す
    //  - Kindle は鍵と役を名乗る。この PC の人が許可した鍵でなければ、ほかの行は受け取らない（画面を見る・マウスを動かせるので）
    //  - リモコン（役 screen）は 1 台だけで、後から来た方に替わる。手書きノート（役 note）は何台でもよい
    // 行の中身は windows/pcpen/README.md の「やりとり」を参照
    internal sealed class Server : IDisposable
    {
        public const int BeaconPort = 47330;
        public const int TcpPort = 47331;

        public readonly ConcurrentQueue<KeyValuePair<Client, string>> Lines = new ConcurrentQueue<KeyValuePair<Client, string>>();
        public Func<string, bool> IsAllowed = k => false; // 許可した鍵か（読むスレッドから呼ぶ）
        public volatile int ScreenW = 1920, ScreenH = 1080;
        public string Name = Environment.MachineName;
        public volatile Capture Capture; // 画面を撮る係（書く画面が決まったら App が入れる）

        readonly TcpListener _listener = new TcpListener(IPAddress.Any, TcpPort);
        readonly object _lock = new object();
        readonly List<Client> _clients = new List<Client>();
        volatile Client _screen; // リモコンの相手
        volatile bool _stop;
        Thread _beacon, _accept;

        public void Start()
        {
            _listener.Start();
            _accept = new Thread(AcceptLoop) { IsBackground = true, Name = "accept" };
            _accept.Start();
            _beacon = new Thread(BeaconLoop) { IsBackground = true, Name = "beacon" };
            _beacon.Start();
        }

        // 画面の大きさが変わった（モニターを選び直した）ら Kindle に知らせる
        public void SendScreen() => Send($"S {ScreenW} {ScreenH} {Name}");

        // リモコンの相手に送る
        public void Send(string line) => _screen?.Send(line);

        // 手書きノートを開いている Kindle 全部に送る
        public int SendNotes(string line)
        {
            Client[] all;
            lock (_lock) all = _clients.Where(c => c.Note && c.Allowed).ToArray();
            foreach (var c in all) c.Send(line);
            return all.Length;
        }

        public bool HasScreen => _screen != null;

        public string Peers
        {
            get
            {
                lock (_lock) return string.Join("・", _clients.Where(c => c.Allowed).Select(c => c.Name).Distinct());
            }
        }

        // 許可した（画面側から。許可してあった鍵なら、読むスレッドから）
        public void Accept(Client c)
        {
            Client old = null;
            lock (_lock)
            {
                if (!_clients.Contains(c)) return; // 聞いている間に切れた（次につなぐときは聞かない）
                c.Allowed = true;
                if (!c.Note) { old = _screen; _screen = c; }
            }
            if (!c.Note)
            {
                if (old != null && old != c) { old.Send("A 2"); old.Close(); }
            }
            c.Send("A 1");
            if (!c.Note) SendScreen();
            Lines.Enqueue(new KeyValuePair<Client, string>(c, "!connected"));
        }

        // G <幅> <高さ> <必ず> <カラー> [<画質>]: 画面を撮って、前に送ったときから変わっていれば（必ず が 1 なら必ず）「I <バイト数>」と JPEG を送る。
        // 画質（1〜100）が付いていれば速さ優先: 軽い撮り方をして、変わっていなければ「F」と答える（Kindle がすぐ次を聞けるように）
        void SendFrame(Client c, string[] a)
        {
            var cap = Capture;
            if (cap == null || a.Length < 3) return;
            int w = int.Parse(a[1]), h = int.Parse(a[2]);
            bool force = a.Length > 3 && a[3] == "1";
            bool color = a.Length > 4 && a[4] == "1";
            int quality;
            if (a.Length <= 5 || !int.TryParse(a[5], out quality)) quality = 0;
            byte[] jpg = null;
            try { jpg = quality > 0 ? cap.GrabFast(w, h, force, color, quality) : cap.Grab(w, h, force, color); }
            catch (Exception ex) { System.Diagnostics.Debug.WriteLine("capture: " + ex.Message); }
            if (jpg == null)
            {
                if (quality > 0) c.Send("F");
                return;
            }
            c.SendRaw(Encoding.ASCII.GetBytes("I " + jpg.Length + "\n"), jpg);
        }

        void AcceptLoop()
        {
            while (!_stop)
            {
                TcpClient c;
                try { c = _listener.AcceptTcpClient(); }
                catch (Exception) { if (_stop) return; Thread.Sleep(500); continue; }
                c.NoDelay = true;
                var cl = new Client(c);
                lock (_lock) _clients.Add(cl);
                var t = new Thread(() => ReadLoop(cl)) { IsBackground = true, Name = "read" };
                t.Start();
            }
        }

        void ReadLoop(Client c)
        {
            try
            {
                c.Tcp.ReceiveTimeout = 15000; // Kindle は 3 秒ごとに「N」を送る。15 秒来なければ切れたとみなす
                using (var r = new StreamReader(c.Tcp.GetStream(), Encoding.UTF8))
                {
                    string line;
                    while ((line = r.ReadLine()) != null)
                    {
                        if (line.StartsWith("H "))
                            c.Name = Clean(line.Substring(2));
                        else if (line.StartsWith("A "))
                        {
                            var a = line.Split(' ');
                            if (a.Length < 3 || a[1].Length < 16 || c.Key != "") continue;
                            c.Key = a[1];
                            c.Note = a[2] == "note";
                            if (IsAllowed(c.Key)) Accept(c);
                            else Lines.Enqueue(new KeyValuePair<Client, string>(c, "!ask"));
                        }
                        else if (!c.Allowed)
                            continue; // 許可されるまでは何も受け取らない
                        else if (line.StartsWith("G "))
                        {
                            if (c == _screen) SendFrame(c, line.Split(' '));
                        }
                        else if (line.Length > 0 && line != "N")
                            Lines.Enqueue(new KeyValuePair<Client, string>(c, line));
                    }
                }
            }
            catch (Exception) { }
            finally
            {
                lock (_lock)
                {
                    _clients.Remove(c);
                    if (_screen == c) _screen = null;
                }
                c.Close();
                if (c.Allowed) Lines.Enqueue(new KeyValuePair<Client, string>(c, "!disconnected"));
            }
        }

        // 名前は許可を聞く画面に出るので、長いものや改行を入れない
        static string Clean(string s)
        {
            s = new string(s.Where(ch => !char.IsControl(ch)).ToArray()).Trim();
            return s.Length > 40 ? s.Substring(0, 40) : s.Length == 0 ? "Kindle" : s;
        }

        void BeaconLoop()
        {
            using (var u = new UdpClient())
            {
                u.EnableBroadcast = true;
                while (!_stop)
                {
                    var msg = Encoding.UTF8.GetBytes($"M5PCPEN 1 {TcpPort} {ScreenW} {ScreenH} {Name}");
                    foreach (var addr in BroadcastAddresses())
                    {
                        try { u.Send(msg, msg.Length, new IPEndPoint(addr, BeaconPort)); }
                        catch (Exception) { }
                    }
                    Thread.Sleep(1000);
                }
            }
        }

        // 255.255.255.255 と、つながっている各ネットワークの「その中全部」の番地（Wi-Fi と有線が両方あっても届くように）
        static System.Collections.Generic.List<IPAddress> BroadcastAddresses()
        {
            var list = new System.Collections.Generic.List<IPAddress> { IPAddress.Broadcast };
            try
            {
                foreach (var ni in NetworkInterface.GetAllNetworkInterfaces())
                {
                    if (ni.OperationalStatus != OperationalStatus.Up || ni.NetworkInterfaceType == NetworkInterfaceType.Loopback)
                        continue;
                    foreach (var ua in ni.GetIPProperties().UnicastAddresses)
                    {
                        if (ua.Address.AddressFamily != AddressFamily.InterNetwork || ua.IPv4Mask == null) continue;
                        var a = ua.Address.GetAddressBytes();
                        var m = ua.IPv4Mask.GetAddressBytes();
                        var b = new byte[4];
                        for (int i = 0; i < 4; i++) b[i] = (byte)(a[i] | ~m[i]);
                        var ba = new IPAddress(b);
                        if (!list.Contains(ba)) list.Add(ba);
                    }
                }
            }
            catch (Exception) { }
            return list;
        }

        public void DropAll()
        {
            lock (_lock) foreach (var c in _clients) { c.Allowed = false; c.Close(); }
        }

        public void Dispose()
        {
            _stop = true;
            try { _listener.Stop(); } catch (Exception) { }
            lock (_lock) foreach (var c in _clients) c.Close();
        }
    }
}
