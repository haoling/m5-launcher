using System;
using System.Collections.Concurrent;
using System.IO;
using System.Net;
using System.Net.NetworkInformation;
using System.Net.Sockets;
using System.Text;
using System.Threading;

namespace M5PcPen
{
    // Scribe とのやりとり。
    //  - 1 秒ごとに UDP 47330 番へ「M5PCPEN 1 <TCP の番号> <画面の幅> <高さ> <PC の名前>」を同じネットワーク全体に流す（Scribe が PC を見つける）
    //  - TCP 47331 番で Scribe を待つ。受け取った行は Lines に入れ、画面側（UI のスレッド）が取り出す
    //  - つながったら「S <幅> <高さ> <PC の名前>」を送る（Scribe が書く枠の形を合わせる）
    // 行の中身は windows/pcpen/README.md の「やりとり」を参照
    internal sealed class Server : IDisposable
    {
        public const int BeaconPort = 47330;
        public const int TcpPort = 47331;

        public readonly ConcurrentQueue<string> Lines = new ConcurrentQueue<string>();
        public volatile string Peer; // つながっている Scribe の名前（無ければ null）
        public volatile int ScreenW = 1920, ScreenH = 1080;
        public string Name = Environment.MachineName;
        public volatile Capture Capture; // 画面を撮る係（書く画面が決まったら App が入れる）

        readonly TcpListener _listener = new TcpListener(IPAddress.Any, TcpPort);
        readonly object _lock = new object();
        TcpClient _client;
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

        // 画面の大きさが変わった（モニターを選び直した）ら Scribe に知らせる
        public void SendScreen()
        {
            Send($"S {ScreenW} {ScreenH} {Name}");
        }

        public void Send(string line) => SendRaw(Encoding.UTF8.GetBytes(line + "\n"), null);

        // 行（と、続けて送る中身）を送る。UI のスレッドと読むスレッドの両方から呼ぶので、混ざらないよう 1 つずつ
        void SendRaw(byte[] head, byte[] body)
        {
            TcpClient c;
            lock (_lock) c = _client;
            if (c == null) return;
            lock (_sendLock)
            {
                try
                {
                    var st = c.GetStream();
                    st.Write(head, 0, head.Length);
                    if (body != null) st.Write(body, 0, body.Length);
                }
                catch (Exception) { /* 切れていれば読む側が気づく */ }
            }
        }

        readonly object _sendLock = new object();

        // 切り抜きの絵（番号つき。画面の絵と見分けられるように）
        public void SendClip(long id, byte[] jpg) => SendRaw(Encoding.ASCII.GetBytes($"I {jpg.Length} {id}\n"), jpg);

        // G <幅> <高さ> <必ず> <カラー>: 画面を撮って、前に送ったときから変わっていれば（必ず が 1 なら必ず）「I <バイト数>」と JPEG を送る
        void SendFrame(string[] a)
        {
            var cap = Capture;
            if (cap == null || a.Length < 3) return;
            int w = int.Parse(a[1]), h = int.Parse(a[2]);
            bool force = a.Length > 3 && a[3] == "1";
            bool color = a.Length > 4 && a[4] == "1";
            byte[] jpg;
            try { jpg = cap.Grab(w, h, force, color); }
            catch (Exception ex) { System.Diagnostics.Debug.WriteLine("capture: " + ex.Message); return; }
            if (jpg == null) return;
            SendRaw(Encoding.ASCII.GetBytes("I " + jpg.Length + "\n"), jpg);
        }

        void AcceptLoop()
        {
            while (!_stop)
            {
                TcpClient c;
                try { c = _listener.AcceptTcpClient(); }
                catch (Exception) { if (_stop) return; Thread.Sleep(500); continue; }
                c.NoDelay = true;
                TcpClient old;
                lock (_lock) { old = _client; _client = c; }
                try { old?.Close(); } catch (Exception) { }
                var t = new Thread(() => ReadLoop(c)) { IsBackground = true, Name = "read" };
                t.Start();
            }
        }

        void ReadLoop(TcpClient c)
        {
            try
            {
                c.ReceiveTimeout = 15000; // Scribe は 3 秒ごとに「N」を送る。15 秒来なければ切れたとみなす
                SendScreen();
                using (var r = new StreamReader(c.GetStream(), Encoding.UTF8))
                {
                    string line;
                    while ((line = r.ReadLine()) != null)
                    {
                        if (line.StartsWith("H "))
                        {
                            Peer = line.Substring(2).Trim();
                            Lines.Enqueue("!connected");
                        }
                        else if (line.StartsWith("G "))
                            SendFrame(line.Split(' '));
                        else if (line.Length > 0 && line != "N")
                            Lines.Enqueue(line);
                    }
                }
            }
            catch (Exception) { }
            finally
            {
                bool mine;
                lock (_lock) { mine = _client == c; if (mine) _client = null; }
                try { c.Close(); } catch (Exception) { }
                if (mine)
                {
                    Peer = null;
                    Lines.Enqueue("!disconnected");
                }
            }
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

        public void Dispose()
        {
            _stop = true;
            try { _listener.Stop(); } catch (Exception) { }
            lock (_lock) { try { _client?.Close(); } catch (Exception) { } _client = null; }
        }
    }
}
