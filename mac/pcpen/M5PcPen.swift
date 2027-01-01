// PC に書く（Mac 側）。Kindle Scribe などのペンの動きを Wi-Fi で受け取り、画面の上の透明な層に描く。
// Windows 版（windows/pcpen）と同じやりとり（windows/pcpen/README.md の「やりとり」）。
//
//   swift M5PcPen.swift            # そのまま動かす（初回は Xcode のコマンドラインツールが要る: xcode-select --install）
//   swiftc -O M5PcPen.swift -o M5PcPen && ./M5PcPen   # 作ってから動かす（起動が速い）
//
// - メニューバーにペンの印が出る。書く画面の選択・線を全部消す・線を見せる/隠す・終わる
// - 層はマウスを素通りさせる。画面収録（スクリーンショット）には写らないようにしてある（Kindle に映す画面に線が入らないように）
// - Kindle で［映す］を使うには、ターミナル（か M5PcPen）に「画面収録」の許可が要る（システム設定 → プライバシーとセキュリティ）
// - 画面の一部をクリップボードにコピーする（Cmd+Ctrl+Shift+4）と、その絵が Kindle に出る。Kindle で書いて［コピー］を押すと、
//   線を載せた絵がクリップボードに入る。macOS が「ペーストを許可しますか」と聞いてきたら許可する
import AppKit
import Foundation
import Network

let beaconPort: UInt16 = 47330
let tcpPort: UInt16 = 47331

// MARK: - 線

final class Stroke {
    let id: Int
    let color: Int
    let width: Int
    var pts: [CGPoint] = []  // 0〜1 にならした座標（左上が 0）
    var pr: [CGFloat] = []
    var hidden = false
    init(id: Int, color: Int, width: Int) {
        self.id = id
        self.color = color
        self.width = width
    }
}

let colors: [NSColor] = [
    NSColor(srgbRed: 32 / 255, green: 32 / 255, blue: 32 / 255, alpha: 1),
    NSColor(srgbRed: 229 / 255, green: 57 / 255, blue: 53 / 255, alpha: 1),
    NSColor(srgbRed: 30 / 255, green: 99 / 255, blue: 214 / 255, alpha: 1),
    NSColor(srgbRed: 1, green: 214 / 255, blue: 0, alpha: 110 / 255),
]
let markerIndex = 3
let widths: [CGFloat] = [2.5, 5, 10]  // 1080 の高さの画面での太さ（Windows 版と同じ）
let markerWidth: CGFloat = 26

final class Ink {
    var order: [Stroke] = []
    var byId: [Int: Stroke] = [:]
    var drawing: Stroke?

    func reset() {
        order = []
        byId = [:]
        drawing = nil
    }

    func begin(_ id: Int, _ color: Int, _ width: Int) {
        let s = Stroke(id: id, color: max(0, min(colors.count - 1, color)), width: max(0, min(widths.count - 1, width)))
        if let old = byId[id] { order.removeAll { $0 === old } }
        byId[id] = s
        order.append(s)
        drawing = s
    }

    func add(_ x: CGFloat, _ y: CGFloat, _ p: CGFloat) {
        drawing?.pts.append(CGPoint(x: x, y: y))
        drawing?.pr.append(p)
    }

    func setHidden(_ ids: [Int], _ hidden: Bool) {
        for id in ids { byId[id]?.hidden = hidden }
    }

    // size（ドットでもポイントでもよい）の大きさの、左上が原点の座標で描く
    // 太さは画面の高さから決める。切り抜きでは Kindle が決めた倍率（lineScale）にする
    func draw(in ctx: CGContext, size: CGSize, lineScale: CGFloat? = nil) {
        let scale = lineScale ?? size.height / 1080
        ctx.setLineCap(.round)
        ctx.setLineJoin(.round)
        for s in order where !s.hidden {
            guard !s.pts.isEmpty else { continue }
            let pts = s.pts.map { CGPoint(x: $0.x * size.width, y: $0.y * size.height) }
            ctx.setStrokeColor(colors[s.color].cgColor)
            ctx.setFillColor(colors[s.color].cgColor)
            if s.color == markerIndex {
                let w = markerWidth * scale * (1 + 0.5 * CGFloat(s.width))
                ctx.setLineWidth(w)
                if pts.count == 1 {
                    ctx.fillEllipse(in: CGRect(x: pts[0].x - w / 2, y: pts[0].y - w / 2, width: w, height: w))
                } else {
                    ctx.beginPath()
                    ctx.addLines(between: pts)
                    ctx.strokePath()
                }
                continue
            }
            func wAt(_ i: Int) -> CGFloat {
                let p = i < s.pr.count ? s.pr[i] : 1
                return max(1, widths[s.width] * scale * (0.35 + 0.65 * p))
            }
            if pts.count == 1 {
                let w = wAt(0)
                ctx.fillEllipse(in: CGRect(x: pts[0].x - w / 2, y: pts[0].y - w / 2, width: w, height: w))
                continue
            }
            for i in 1..<pts.count {
                ctx.setLineWidth((wAt(i - 1) + wAt(i)) / 2)
                ctx.beginPath()
                ctx.move(to: pts[i - 1])
                ctx.addLine(to: pts[i])
                ctx.strokePath()
            }
        }
    }
}

// MARK: - 切り抜き（クリップボードの画像）

final class Clip {
    static var lastId = 0
    let id: Int
    let img: CGImage?  // 無ければ nil（アプリを起動し直した後に、Kindle だけが覚えている切り抜き）
    let ink = Ink()
    let time = Date()
    var opened = false
    var scale: CGFloat = 1

    init(_ img: CGImage) {
        // 起動し直しても番号が重ならないように、時刻から作る
        Clip.lastId = max(Clip.lastId + 1, Int(Date().timeIntervalSince1970) - 1_767_225_600)
        id = Clip.lastId
        self.img = img
    }

    init(missing id: Int) {
        self.id = id
        img = nil
    }

    // 元の大きさの絵に線を載せる（withImage が false なら線だけで、背景は透明）
    func render(withImage: Bool) -> CGImage? {
        guard let img = img else { return nil }
        let size = CGSize(width: img.width, height: img.height)
        guard let ctx = CGContext(data: nil, width: img.width, height: img.height, bitsPerComponent: 8, bytesPerRow: 0,
                                  space: CGColorSpace(name: CGColorSpace.sRGB)!,
                                  bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue) else { return nil }
        if withImage { ctx.draw(img, in: CGRect(origin: .zero, size: size)) }
        ctx.translateBy(x: 0, y: size.height)
        ctx.scaleBy(x: 1, y: -1)  // 左上を原点に
        ink.draw(in: ctx, size: size, lineScale: scale)
        return ctx.makeImage()
    }

    // w x h の JPEG（白黒か、カラー）
    func jpeg(w: Int, h: Int, color: Bool) -> Data? {
        guard let img = img else { return nil }
        let w = max(1, min(4096, w)), h = max(1, min(4096, h))
        let cs = color ? CGColorSpace(name: CGColorSpace.sRGB)! : CGColorSpaceCreateDeviceGray()
        let info = color ? CGImageAlphaInfo.noneSkipLast.rawValue : CGImageAlphaInfo.none.rawValue
        guard let ctx = CGContext(data: nil, width: w, height: h, bitsPerComponent: 8, bytesPerRow: 0, space: cs, bitmapInfo: info) else { return nil }
        let r = CGRect(x: 0, y: 0, width: w, height: h)
        ctx.setFillColor(gray: 1, alpha: 1)  // 透けている所は白
        ctx.fill(r)
        ctx.interpolationQuality = .high
        ctx.draw(img, in: r)
        guard let out = ctx.makeImage() else { return nil }
        return NSBitmapImageRep(cgImage: out).representation(using: .jpeg, properties: [.compressionFactor: 0.85])
    }
}

// MARK: - 透明な層

final class InkView: NSView {
    let ink: Ink
    var cursor: (CGPoint, Int, Int)?  // (0〜1 の位置, 1 ペン | 2 消しゴム, 色)

    init(ink: Ink) {
        self.ink = ink
        super.init(frame: .zero)
    }

    required init?(coder: NSCoder) { fatalError() }

    override var isFlipped: Bool { true }  // 左上を原点に

    override func draw(_ dirtyRect: NSRect) {
        guard let ctx = NSGraphicsContext.current?.cgContext else { return }
        ctx.clear(bounds)
        ink.draw(in: ctx, size: bounds.size)
        if let (p, mode, color) = cursor {
            let scale = bounds.height / 1080
            let r = max(10, (mode == 2 ? 30 : 11) * scale)
            let c = CGPoint(x: p.x * bounds.width, y: p.y * bounds.height)
            let rect = CGRect(x: c.x - r, y: c.y - r, width: 2 * r, height: 2 * r)
            ctx.setLineWidth(4)
            ctx.setStrokeColor(NSColor(white: 1, alpha: 0.8).cgColor)
            ctx.strokeEllipse(in: rect)
            let col = mode == 2 ? NSColor(white: 0.35, alpha: 0.9) : colors[max(0, min(colors.count - 1, color))].withAlphaComponent(0.9)
            ctx.setLineWidth(2)
            ctx.setStrokeColor(col.cgColor)
            ctx.strokeEllipse(in: rect)
            if mode == 1 {
                ctx.setFillColor(col.cgColor)
                ctx.fillEllipse(in: CGRect(x: c.x - 2.5, y: c.y - 2.5, width: 5, height: 5))
            }
        }
    }
}

final class Overlay {
    let window: NSWindow
    let view: InkView

    init(ink: Ink) {
        view = InkView(ink: ink)
        window = NSWindow(contentRect: .zero, styleMask: .borderless, backing: .buffered, defer: false)
        window.isOpaque = false
        window.backgroundColor = .clear
        window.hasShadow = false
        window.ignoresMouseEvents = true
        window.level = .screenSaver
        window.collectionBehavior = [.canJoinAllSpaces, .stationary, .fullScreenAuxiliary, .ignoresCycle]
        window.sharingType = .none  // スクリーンショット・画面収録に写さない
        window.contentView = view
    }

    func place(on screen: NSScreen) {
        window.setFrame(screen.frame, display: true)
        window.orderFrontRegardless()
    }
}

// MARK: - 画面を撮る

final class Capture {
    var last: [UInt8]?

    // screen の番号（screencapture -D は 1 から）で撮り、w x h の JPEG にする。変わっていなければ nil
    func grab(display: Int, w: Int, h: Int, force: Bool, color: Bool) -> Data? {
        let tmp = NSTemporaryDirectory() + "m5pcpen-shot.png"
        let p = Process()
        p.executableURL = URL(fileURLWithPath: "/usr/sbin/screencapture")
        p.arguments = ["-x", "-D", String(display), "-t", "png", tmp]  // -x: 音を出さない（マウスの矢印は -C を付けなければ写らない）
        do { try p.run() } catch { return nil }
        p.waitUntilExit()
        guard let src = NSImage(contentsOfFile: tmp)?.cgImage(forProposedRect: nil, context: nil, hints: nil) else { return nil }
        try? FileManager.default.removeItem(atPath: tmp)
        let thumb = Capture.thumb(src)
        if !force, let l = last, !Capture.changed(l, thumb) { return nil }
        last = thumb
        let w = max(16, min(4096, w)), h = max(16, min(4096, h))
        let cs = color ? CGColorSpace(name: CGColorSpace.sRGB)! : CGColorSpaceCreateDeviceGray()
        let info = color ? CGImageAlphaInfo.noneSkipLast.rawValue : CGImageAlphaInfo.none.rawValue
        guard let ctx = CGContext(data: nil, width: w, height: h, bitsPerComponent: 8, bytesPerRow: 0, space: cs, bitmapInfo: info) else { return nil }
        ctx.interpolationQuality = .high
        ctx.draw(src, in: CGRect(x: 0, y: 0, width: w, height: h))
        guard let out = ctx.makeImage() else { return nil }
        let rep = NSBitmapImageRep(cgImage: out)
        return rep.representation(using: .jpeg, properties: [.compressionFactor: 0.85])
    }

    static let tw = 64, th = 36

    static func thumb(_ img: CGImage) -> [UInt8] {
        var buf = [UInt8](repeating: 0, count: tw * th)
        buf.withUnsafeMutableBytes { raw in
            if let ctx = CGContext(data: raw.baseAddress, width: tw, height: th, bitsPerComponent: 8, bytesPerRow: tw,
                                   space: CGColorSpaceCreateDeviceGray(), bitmapInfo: CGImageAlphaInfo.none.rawValue) {
                ctx.interpolationQuality = .medium
                ctx.draw(img, in: CGRect(x: 0, y: 0, width: tw, height: th))
            }
        }
        return buf
    }

    // 升ごとに比べ、文字のカーソルの点滅くらいの小さな変化は無視する
    static func changed(_ a: [UInt8], _ b: [UInt8]) -> Bool {
        for i in 0..<min(a.count, b.count) where abs(Int(a[i]) - Int(b[i])) > 12 { return true }
        return false
    }
}

// MARK: - Kindle とのやりとり

final class Server {
    var onLine: ((String) -> Void)?  // メインのスレッドで呼ぶ
    var onConnect: ((String?) -> Void)?
    var screenW = 1920, screenH = 1080
    var name = Host.current().localizedName ?? "Mac"
    var grab: ((Int, Int, Bool, Bool) -> Data?)?  // 裏のスレッドで呼ぶ
    private var listener: NWListener?
    private var conn: NWConnection?
    private var buf = Data()
    private let q = DispatchQueue(label: "m5pcpen.net")
    private var beaconTimer: DispatchSourceTimer?
    private var beaconFd: Int32 = -1

    func start() throws {
        let l = try NWListener(using: .tcp, on: NWEndpoint.Port(rawValue: tcpPort)!)
        l.newConnectionHandler = { [weak self] c in self?.accept(c) }
        l.start(queue: q)
        listener = l
        startBeacon()
    }

    private func accept(_ c: NWConnection) {
        conn?.cancel()
        conn = c
        buf = Data()
        c.stateUpdateHandler = { [weak self] st in
            switch st {
            case .failed, .cancelled:
                if self?.conn === c {
                    self?.conn = nil
                    DispatchQueue.main.async { self?.onConnect?(nil) }
                }
            default: break
            }
        }
        c.start(queue: q)
        sendScreen()
        receive(c)
    }

    private func receive(_ c: NWConnection) {
        c.receive(minimumIncompleteLength: 1, maximumLength: 65536) { [weak self] data, _, done, err in
            guard let self = self, self.conn === c else { return }
            if let d = data, !d.isEmpty {
                self.buf.append(d)
                while let i = self.buf.firstIndex(of: 10) {
                    let lineData = self.buf.subdata(in: self.buf.startIndex..<i)
                    self.buf.removeSubrange(self.buf.startIndex...i)
                    guard let line = String(data: lineData, encoding: .utf8) else { continue }
                    self.handle(line)
                }
            }
            if done || err != nil {
                c.cancel()
                return
            }
            self.receive(c)
        }
    }

    private func handle(_ line: String) {
        if line.hasPrefix("H ") {
            let peer = String(line.dropFirst(2)).trimmingCharacters(in: .whitespaces)
            DispatchQueue.main.async { self.onConnect?(peer) }
        } else if line.hasPrefix("G ") {
            let a = line.split(separator: " ").map(String.init)
            guard a.count >= 3, let w = Int(a[1]), let h = Int(a[2]) else { return }
            let force = a.count > 3 && a[3] == "1"
            let color = a.count > 4 && a[4] == "1"
            if let jpg = grab?(w, h, force, color) {
                var d = Data("I \(jpg.count)\n".utf8)
                d.append(jpg)
                conn?.send(content: d, completion: .contentProcessed { _ in })
            }
        } else if !line.isEmpty && line != "N" {
            DispatchQueue.main.async { self.onLine?(line) }
        }
    }

    func send(_ line: String) {
        q.async { self.conn?.send(content: Data((line + "\n").utf8), completion: .contentProcessed { _ in }) }
    }

    // 切り抜きの絵（番号つき。画面の絵と見分けられるように）
    func sendClip(_ id: Int, _ jpg: Data) {
        var d = Data("I \(jpg.count) \(id)\n".utf8)
        d.append(jpg)
        q.async { self.conn?.send(content: d, completion: .contentProcessed { _ in }) }
    }

    var connected: Bool { conn != nil }

    func sendScreen() { send("S \(screenW) \(screenH) \(name)") }

    // 1 秒ごとに UDP 47330 へ名乗りを流す（255.255.255.255 と、各ネットワークのブロードキャスト番地）
    private func startBeacon() {
        beaconFd = socket(AF_INET, SOCK_DGRAM, 0)
        var on: Int32 = 1
        setsockopt(beaconFd, SOL_SOCKET, SO_BROADCAST, &on, socklen_t(MemoryLayout<Int32>.size))
        let t = DispatchSource.makeTimerSource(queue: q)
        t.schedule(deadline: .now(), repeating: 1)
        t.setEventHandler { [weak self] in self?.beacon() }
        t.resume()
        beaconTimer = t
    }

    private func beacon() {
        let msg = Array("M5PCPEN 1 \(tcpPort) \(screenW) \(screenH) \(name)".utf8)
        for a in Server.broadcastAddrs() {
            var sa = sockaddr_in()
            sa.sin_family = sa_family_t(AF_INET)
            sa.sin_port = beaconPort.bigEndian
            sa.sin_addr.s_addr = a
            _ = withUnsafePointer(to: &sa) {
                $0.withMemoryRebound(to: sockaddr.self, capacity: 1) {
                    sendto(beaconFd, msg, msg.count, 0, $0, socklen_t(MemoryLayout<sockaddr_in>.size))
                }
            }
        }
    }

    static func broadcastAddrs() -> [in_addr_t] {
        var out: [in_addr_t] = [0xFFFF_FFFF]  // 255.255.255.255
        var ifa: UnsafeMutablePointer<ifaddrs>?
        guard getifaddrs(&ifa) == 0 else { return out }
        defer { freeifaddrs(ifa) }
        var p = ifa
        while let cur = p {
            let i = cur.pointee
            if let a = i.ifa_addr, a.pointee.sa_family == sa_family_t(AF_INET), let m = i.ifa_netmask,
               (i.ifa_flags & UInt32(IFF_LOOPBACK)) == 0, (i.ifa_flags & UInt32(IFF_UP)) != 0 {
                let addr = a.withMemoryRebound(to: sockaddr_in.self, capacity: 1) { $0.pointee.sin_addr.s_addr }
                let mask = m.withMemoryRebound(to: sockaddr_in.self, capacity: 1) { $0.pointee.sin_addr.s_addr }
                let b = addr | ~mask
                if !out.contains(b) { out.append(b) }
            }
            p = i.ifa_next
        }
        return out
    }
}

// MARK: - アプリ

final class App: NSObject, NSApplicationDelegate {
    let ink = Ink()
    var overlay: Overlay!
    let server = Server()
    let capture = Capture()
    var status: NSStatusItem!
    var statusLine = NSMenuItem(title: "Kindle を待っています", action: nil, keyEquivalent: "")
    var showItem: NSMenuItem!
    var screensMenu = NSMenu()
    var screenIndex = UserDefaults.standard.integer(forKey: "screen")
    var userShown = true
    var kindleShown = true
    var color = 0
    var redrawPending = false
    // 切り抜き: nextClip は最後にコピーされたもの（Kindle がまだ開いていないこともある）、clip は Kindle が書いているもの（nil なら画面に書いている）
    var nextClip: Clip?
    var clip: Clip?
    var autoItem: NSMenuItem!
    var pbCount = NSPasteboard.general.changeCount  // ここまでは見た（起動する前のものは送らない）
    var pbTimer: Timer?

    var screen: NSScreen {
        let all = NSScreen.screens
        return screenIndex < all.count ? all[screenIndex] : (NSScreen.main ?? all[0])
    }

    func applicationDidFinishLaunching(_ n: Notification) {
        overlay = Overlay(ink: ink)
        status = NSStatusBar.system.statusItem(withLength: NSStatusItem.variableLength)
        status.button?.title = "✎"
        let menu = NSMenu()
        statusLine.isEnabled = false
        menu.addItem(statusLine)
        menu.addItem(.separator())
        showItem = NSMenuItem(title: "線を見せる", action: #selector(toggleShow), keyEquivalent: "")
        showItem.state = .on
        showItem.target = self
        menu.addItem(showItem)
        let clear = NSMenuItem(title: "線を全部消す", action: #selector(clearAll), keyEquivalent: "")
        clear.target = self
        menu.addItem(clear)
        let scr = NSMenuItem(title: "書く画面", action: nil, keyEquivalent: "")
        scr.submenu = screensMenu
        menu.addItem(scr)
        menu.addItem(.separator())
        let send = NSMenuItem(title: "クリップボードの画像を Kindle へ", action: #selector(sendClipboard), keyEquivalent: "")
        send.target = self
        menu.addItem(send)
        autoItem = NSMenuItem(title: "切り抜き（クリップボードの画像）を自動で Kindle へ", action: #selector(toggleAuto), keyEquivalent: "")
        autoItem.state = UserDefaults.standard.bool(forKey: "noAutoClip") ? .off : .on
        autoItem.target = self
        menu.addItem(autoItem)
        menu.addItem(.separator())
        let quit = NSMenuItem(title: "終わる", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
        menu.addItem(quit)
        menu.delegate = self
        status.menu = menu

        useScreen()
        NotificationCenter.default.addObserver(forName: NSApplication.didChangeScreenParametersNotification, object: nil,
                                               queue: .main) { [weak self] _ in self?.useScreen() }
        server.onLine = { [weak self] l in self?.apply(l) }
        server.onConnect = { [weak self] peer in
            self?.statusLine.title = peer.map { "\($0) とつながっています" } ?? "Kindle を待っています"
            self?.status.button?.title = peer == nil ? "✎" : "✎●"
            if peer != nil { self?.offerClip() }  // つながる前に切り抜いていたら出す
            if peer == nil { self?.overlay.view.cursor = nil; self?.redraw() }
        }
        server.grab = { [weak self] w, h, force, color in
            guard let self = self else { return nil }
            let display = DispatchQueue.main.sync { self.displayNumber() }
            return self.capture.grab(display: display, w: w, h: h, force: force, color: color)
        }
        // クリップボードが変わったことを知らせる仕組みは無いので、番号をときどき見る（中身は読まない）
        pbTimer = Timer.scheduledTimer(withTimeInterval: 0.4, repeats: true) { [weak self] _ in self?.checkClipboard() }
        do { try server.start() } catch {
            let a = NSAlert()
            a.messageText = "Kindle を待つ口（TCP \(tcpPort) 番）を開けませんでした: \(error)"
            a.runModal()
        }
        print("PC に書く: Kindle で「PC に書く」を開くと、この Mac（\(server.name)）が出ます。終わるときは Ctrl+C か、メニューバーの ✎ から")
    }

    // screencapture -D の番号（1 から、NSScreen.screens の順）
    func displayNumber() -> Int { min(screenIndex, NSScreen.screens.count - 1) + 1 }

    func useScreen() {
        overlay.place(on: screen)
        let px = screen.convertRectToBacking(screen.frame)
        server.screenW = Int(px.width)
        server.screenH = Int(px.height)
        server.sendScreen()
        capture.last = nil
        redraw()
    }

    func redraw() {
        // 点がたくさん来ても、描き直しは 1 回にまとめる
        if redrawPending { return }
        redrawPending = true
        DispatchQueue.main.async {
            self.redrawPending = false
            self.overlay.view.needsDisplay = true
        }
    }

    func applyVisible() {
        if userShown && kindleShown { overlay.window.orderFrontRegardless() } else { overlay.window.orderOut(nil) }
    }

    @objc func toggleShow() {
        userShown.toggle()
        showItem.state = userShown ? .on : .off
        applyVisible()
    }

    @objc func clearAll() {
        // 線は Kindle が持っているので、Kindle に消してもらう（Kindle で戻せる）
        if server.connected { server.send("C") } else { ink.reset(); redraw() }
    }

    @objc func pickScreen(_ item: NSMenuItem) {
        screenIndex = item.tag
        UserDefaults.standard.set(screenIndex, forKey: "screen")
        useScreen()
    }

    // --- 切り抜き

    @objc func toggleAuto() {
        let on = autoItem.state != .on
        autoItem.state = on ? .on : .off
        UserDefaults.standard.set(!on, forKey: "noAutoClip")
    }

    func checkClipboard() {
        let pb = NSPasteboard.general
        if pb.changeCount == pbCount { return }
        pbCount = pb.changeCount
        guard autoItem.state == .on, let types = pb.types else { return }
        // 字もあるもの（Excel や Word のコピーは絵も一緒に入る）と、ファイルのコピー（絵はファイルの印）は送らない
        if types.contains(.string) || types.contains(.fileURL) { return }
        if types.contains(.png) || types.contains(.tiff) { takeClipboard() }
    }

    @objc func sendClipboard() { if !takeClipboard() { NSSound.beep() } }

    @discardableResult
    func takeClipboard() -> Bool {
        let pb = NSPasteboard.general
        guard let data = pb.data(forType: .png) ?? pb.data(forType: .tiff),
              let img = NSBitmapImageRep(data: data)?.cgImage else { return false }
        nextClip = Clip(img)
        offerClip()
        return true
    }

    func offerClip() {
        // Kindle が一度開いたものと、古いものは、つなぎ直しても出さない
        guard let c = nextClip, let img = c.img, !c.opened, Date().timeIntervalSince(c.time) < 300 else { return }
        server.send("Q \(c.id) \(img.width) \(img.height)")
    }

    // これから来る線の相手を選ぶ（0 なら画面）
    func target(_ id: Int, _ scale: CGFloat) {
        if id == 0 { clip = nil; return }
        if clip?.id != id { clip = nextClip?.id == id ? nextClip : Clip(missing: id) }
        clip?.scale = scale
        clip?.opened = true
        overlay.view.cursor = nil
    }

    func copyClip(_ id: Int) {
        var ok = false
        if let c = clip, c.id == id, let out = c.render(withImage: true),
           let png = NSBitmapImageRep(cgImage: out).representation(using: .png, properties: [:]) {
            let pb = NSPasteboard.general
            pb.clearContents()
            ok = pb.setData(png, forType: .png)
            pbCount = pb.changeCount  // 自分で入れた絵を、また Kindle へ送らない
        }
        server.send("L \(id) \(ok ? 1 : 0)")
    }

    func f(_ s: Substring) -> CGFloat { CGFloat(Int(s) ?? 0) / 10000 }

    func apply(_ line: String) {
        let a = line.split(separator: " ")
        guard let cmd = a.first else { return }
        let ink = clip?.ink ?? self.ink
        switch cmd {
        case "D": target(a.count > 1 ? Int(a[1]) ?? 0 : 0, a.count > 2 ? CGFloat(Int(a[2]) ?? 1000) / 1000 : 1)
        case "T":
            guard a.count >= 4, let c = clip, c.id == Int(a[1]) else { return }
            if let jpg = c.jpeg(w: Int(a[2]) ?? 0, h: Int(a[3]) ?? 0, color: a.count > 4 && a[4] == "1") {
                server.sendClip(c.id, jpg)
            } else {
                server.send("L \(c.id) 0")
            }
        case "U": copyClip(a.count > 1 ? Int(a[1]) ?? 0 : 0)
        case "Z": ink.reset()
        case "B":
            guard a.count >= 4 else { return }
            color = Int(a[2]) ?? 0
            ink.begin(Int(a[1]) ?? 0, color, Int(a[3]) ?? 0)
        case "P":
            var i = 1
            while i + 2 < a.count {
                ink.add(f(a[i]), f(a[i + 1]), f(a[i + 2]))
                i += 3
            }
        case "E": ink.drawing = nil
        case "X", "R": ink.setHidden(a.dropFirst().compactMap { Int($0) }, cmd == "X")
        case "O":
            guard a.count >= 4 else { return }
            let mode = Int(a[3]) ?? 0
            overlay.view.cursor = mode > 0 ? (CGPoint(x: f(a[1]), y: f(a[2])), mode, a.count > 4 ? Int(a[4]) ?? color : color) : nil
        case "V":
            kindleShown = a.count < 2 || a[1] != "0"
            applyVisible()
        case "W": save(withScreen: a.count > 1 && a[1] == "1")
        default: return
        }
        redraw()
    }

    // ダウンロードフォルダに PNG で保存（線だけなら背景は透明）
    func save(withScreen: Bool) {
        if let c = clip {
            if let img = c.render(withImage: withScreen) {
                write(img, "pcpen-clip-", withScreen)
            } else {
                server.send("K （失敗: 元の切り抜きがありません）")
            }
            return
        }
        let px = screen.convertRectToBacking(screen.frame)
        let w = Int(px.width), h = Int(px.height)
        let display = displayNumber()
        DispatchQueue.global().async {
            var bg: CGImage?
            if withScreen {
                let tmp = NSTemporaryDirectory() + "m5pcpen-save.png"
                let p = Process()
                p.executableURL = URL(fileURLWithPath: "/usr/sbin/screencapture")
                p.arguments = ["-x", "-D", String(display), "-t", "png", tmp]
                try? p.run()
                p.waitUntilExit()
                bg = NSImage(contentsOfFile: tmp)?.cgImage(forProposedRect: nil, context: nil, hints: nil)
                try? FileManager.default.removeItem(atPath: tmp)
            }
            DispatchQueue.main.async {
                guard let ctx = CGContext(data: nil, width: w, height: h, bitsPerComponent: 8, bytesPerRow: 0,
                                          space: CGColorSpace(name: CGColorSpace.sRGB)!,
                                          bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue) else { return }
                if let bg = bg { ctx.draw(bg, in: CGRect(x: 0, y: 0, width: w, height: h)) }
                ctx.translateBy(x: 0, y: CGFloat(h))
                ctx.scaleBy(x: 1, y: -1)  // 左上を原点に
                self.ink.draw(in: ctx, size: CGSize(width: w, height: h))
                if let img = ctx.makeImage() { self.write(img, "pcpen-", withScreen) }
            }
        }
    }

    func write(_ img: CGImage, _ head: String, _ withImage: Bool) {
        guard let png = NSBitmapImageRep(cgImage: img).representation(using: .png, properties: [:]) else { return }
        let fmt = DateFormatter()
        fmt.dateFormat = "yyyyMMdd-HHmmss"
        let name = "\(head)\(fmt.string(from: Date()))\(withImage ? "" : "-lines").png"
        let dir = FileManager.default.urls(for: .downloadsDirectory, in: .userDomainMask).first!
        do {
            try png.write(to: dir.appendingPathComponent(name))
            server.send("K \(name)")
        } catch {
            server.send("K （失敗: \(error.localizedDescription)）")
        }
    }
}

extension App: NSMenuDelegate {
    func menuWillOpen(_ menu: NSMenu) {
        screensMenu.removeAllItems()
        for (i, s) in NSScreen.screens.enumerated() {
            let px = s.convertRectToBacking(s.frame)
            let item = NSMenuItem(title: "画面 \(i + 1)（\(Int(px.width))×\(Int(px.height))）", action: #selector(pickScreen(_:)),
                                  keyEquivalent: "")
            item.tag = i
            item.target = self
            item.state = i == screenIndex ? .on : .off
            screensMenu.addItem(item)
        }
    }
}

let app = NSApplication.shared
let delegate = App()
app.delegate = delegate
app.setActivationPolicy(.accessory)  // Dock に出さない
signal(SIGINT) { _ in exit(0) }
app.run()
