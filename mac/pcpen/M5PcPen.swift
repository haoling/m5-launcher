// Kindle とのやりとり（Mac 側）。
//  - 手書きノートへ: クリップボードにコピーされた画像を送り、書き込んだものをクリップボードに戻す
//  - PC リモコンへ: 画面を見せ、マウスを動かし、書いた線を画面の上の透明な層に描く
// Windows 版（windows/pcpen）と同じやりとり（windows/pcpen/README.md の「やりとり」）。
//
//   swift M5PcPen.swift            # そのまま動かす（初回は Xcode のコマンドラインツールが要る: xcode-select --install）
//   swiftc -O M5PcPen.swift -o M5PcPen && ./M5PcPen   # 作ってから動かす（起動が速い）
//
// - メニューバーにペンの印が出る。書く画面の選択・線を全部消す・線を見せる/隠す・終わる
// - 層はマウスを素通りさせる。画面収録（スクリーンショット）には写らないようにしてある（Kindle に映す画面に線が入らないように）
// - 初めてつなぐ Kindle は、許可するかを聞く（画面を見る・マウスを動かせるようになるので）
// - Kindle に画面を映すには「画面収録」、Kindle からクリックするには「アクセシビリティ」の許可が、ターミナル（か M5PcPen）に要る
//   （システム設定 → プライバシーとセキュリティ）
// - 画面の一部をクリップボードにコピーする（Cmd+Ctrl+Shift+4）と、その絵が Kindle に出る。Kindle で書いて［コピー］を押すと、
//   線を載せた絵がクリップボードに入る。macOS が「ペーストを許可しますか」と聞いてきたら許可する
// - 同じ Wi-Fi につなげない Kindle とは、切り抜きだけ Bluetooth でやりとりできる（メニューの「Bluetooth でもつなぐ」）。中身は暗号にする
import AppKit
import CoreBluetooth
import CryptoKit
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
    func draw(in ctx: CGContext, size: CGSize) {
        let scale = size.height / 1080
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

// 手書きノートが［コピー］で送ってくる線。切り抜きのドット（左上が 0）で持つ
struct ClipItem {
    let color: CGColor  // 透けない色
    let alpha: CGFloat
    let fill: Bool, multiply: Bool  // 塗りつぶし・下の字が見えるように重ねる（蛍光ペン）
    var pts: [CGPoint] = []
    var r: [CGFloat] = []  // 半径

    func draw(in ctx: CGContext) {
        ctx.saveGState()
        ctx.setAlpha(alpha)
        if multiply { ctx.setBlendMode(.multiply) }
        ctx.beginTransparencyLayer(auxiliaryInfo: nil)  // 重なった所が濃くならないよう、まとめてから重ねる
        ctx.setFillColor(color)
        ctx.setStrokeColor(color)
        ctx.setLineCap(.round)
        if fill, pts.count > 2 {
            ctx.addLines(between: pts)
            ctx.closePath()
            ctx.fillPath()
        }
        for i in pts.indices {
            let w = max(0.25, r[i])
            ctx.fillEllipse(in: CGRect(x: pts[i].x - w, y: pts[i].y - w, width: 2 * w, height: 2 * w))
            if i == 0 { continue }
            ctx.setLineWidth(max(0.5, r[i - 1] + r[i]))
            ctx.move(to: pts[i - 1])
            ctx.addLine(to: pts[i])
            ctx.strokePath()
        }
        ctx.endTransparencyLayer()
        ctx.restoreGState()
    }
}

final class Clip {
    static var lastId = 0
    let id: Int
    let img: CGImage
    let time = Date()
    var opened = false
    var items: [ClipItem] = []  // 受け取っている途中の線（Kindle が持っていて、［コピー］のたびに全部送ってくる）

    init(_ img: CGImage) {
        // 起動し直しても番号が重ならないように、時刻から作る
        Clip.lastId = max(Clip.lastId + 1, Int(Date().timeIntervalSince1970) - 1_767_225_600)
        id = Clip.lastId
        self.img = img
    }

    // 元の大きさの絵に線を載せる
    func render() -> CGImage? {
        let size = CGSize(width: img.width, height: img.height)
        guard let ctx = CGContext(data: nil, width: img.width, height: img.height, bitsPerComponent: 8, bytesPerRow: 0,
                                  space: CGColorSpace(name: CGColorSpace.sRGB)!,
                                  bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue) else { return nil }
        ctx.draw(img, in: CGRect(origin: .zero, size: size))
        ctx.translateBy(x: 0, y: size.height)
        ctx.scaleBy(x: 1, y: -1)  // 左上を原点に
        for it in items { it.draw(in: ctx) }
        return ctx.makeImage()
    }

    // w x h の JPEG（白黒か、カラー）
    func jpeg(w: Int, h: Int, color: Bool, quality: CGFloat = 0.85) -> Data? {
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
        return NSBitmapImageRep(cgImage: out).representation(using: .jpeg, properties: [.compressionFactor: quality])
    }

    // Bluetooth 用に、軽くした JPEG（元の絵より大きくはしない。Kindle が引き伸ばす）
    func smallJpeg(w: Int, h: Int, color: Bool) -> Data? {
        var k: CGFloat = min(1, min(CGFloat(img.width) / CGFloat(max(1, w)), CGFloat(img.height) / CGFloat(max(1, h))))
        var out: Data?
        for (down, quality) in [(1, 0.7), (1, 0.5), (0.8, 0.5), (0.75, 0.45), (0.75, 0.4)] as [(CGFloat, CGFloat)] {
            k *= down
            out = jpeg(w: Int(CGFloat(w) * k), h: Int(CGFloat(h) * k), color: color, quality: quality)
            if let o = out, o.count < 110_000 { break }
        }
        return out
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

    // screen の番号（screencapture -D は 1 から）で撮り、w x h の JPEG にする。変わっていなければ nil。
    // quality（1〜100）があれば速さ優先: 撮るときの書き出しと縮め方も軽くする（大きい画面の PNG は、作るのも読むのも遅い）
    func grab(display: Int, w: Int, h: Int, force: Bool, color: Bool, quality: Int? = nil) -> Data? {
        let kind = quality == nil ? "png" : "jpg"
        let tmp = NSTemporaryDirectory() + "m5pcpen-shot." + kind
        let p = Process()
        p.executableURL = URL(fileURLWithPath: "/usr/sbin/screencapture")
        p.arguments = ["-x", "-D", String(display), "-t", kind, tmp]  // -x: 音を出さない（マウスの矢印は -C を付けなければ写らない）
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
        ctx.interpolationQuality = quality == nil ? .high : .medium
        ctx.draw(src, in: CGRect(x: 0, y: 0, width: w, height: h))
        guard let out = ctx.makeImage() else { return nil }
        let rep = NSBitmapImageRep(cgImage: out)
        return rep.representation(using: .jpeg, properties: [.compressionFactor: Double(quality ?? 85) / 100])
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

// つながっている Kindle 1 台（Wi-Fi でも Bluetooth でも）
final class Client {
    private let write: (Data, (() -> Void)?) -> Void  // 送る。送り終えたら後の方を呼ぶ
    let cancel: () -> Void  // 切る
    let bt: Bool  // Bluetooth（文字を打って確かめた相手。遅いので、絵は軽くする）
    var buf = Data()
    var name = "Kindle", key = ""
    var note = false  // 役: 手書きノート（切り抜きのやりとり）なら true、リモコンなら false
    var allowed = false  // この Mac の人が許可した Kindle
    var last = Date()  // 最後に何か届いた時刻
    var work: Clip?  // 手書きノートから送られている途中の線（メインのスレッドだけが使う）

    init(bt: Bool, write: @escaping (Data, (() -> Void)?) -> Void, cancel: @escaping () -> Void) {
        self.bt = bt
        self.write = write
        self.cancel = cancel
    }

    convenience init(_ c: NWConnection) {
        self.init(bt: false, write: { d, done in c.send(content: d, completion: .contentProcessed { _ in done?() }) }, cancel: { c.cancel() })
    }

    func send(_ line: String) { write(Data((line + "\n").utf8), nil) }

    // 絵を送る。番号は切り抜きのとき（画面の絵と見分けられるように）
    func sendImage(_ jpg: Data, id: Int? = nil) {
        var d = Data((id.map { "I \(jpg.count) \($0)\n" } ?? "I \(jpg.count)\n").utf8)
        d.append(jpg)
        write(d, nil)
    }

    // 断って切る（行が届いてから切る）
    func refuse(_ line: String) { write(Data((line + "\n").utf8), cancel) }
}

// Kindle は鍵と役を名乗る。許可した鍵でなければ、ほかの行は受け取らない（画面を見る・マウスを動かせるので）。
// リモコン（役 screen）は 1 台だけで、後から来た方に替わる。手書きノート（役 note）は何台でもよい
final class Server {
    var onLine: ((Client, String) -> Void)?  // ここから 4 つはメインのスレッドで呼ぶ
    var onChange: (() -> Void)?  // つながった・切れた
    var onReady: ((Client) -> Void)?  // 使えるようになった
    var onAsk: ((Client) -> Void)?  // 初めての鍵
    var keys: Set<String> = Set(UserDefaults.standard.stringArray(forKey: "keys") ?? [])  // q の中だけで使う
    var screenW = 1920, screenH = 1080
    var name = Host.current().localizedName ?? "Mac"
    var grab: ((Int, Int, Bool, Bool, Int?) -> Data?)?  // 裏のスレッドで呼ぶ
    private var listener: NWListener?
    private var clients: [Client] = []
    private var screen: Client?
    let q = DispatchQueue(label: "m5pcpen.net")
    private var beaconTimer: DispatchSourceTimer?
    private var beaconFd: Int32 = -1
    private var tick = 0

    func start() throws {
        let l = try NWListener(using: .tcp, on: NWEndpoint.Port(rawValue: tcpPort)!)
        l.newConnectionHandler = { [weak self] c in self?.accept(c) }
        l.start(queue: q)
        listener = l
        startBeacon()
    }

    private func accept(_ nc: NWConnection) {
        let c = Client(nc)
        clients.append(c)
        nc.stateUpdateHandler = { [weak self, weak nc] st in
            switch st {
            case .failed, .cancelled:
                nc?.stateUpdateHandler = nil  // c と互いを持ち続けないように
                self?.gone(c)
            default: break
            }
        }
        nc.start(queue: q)
        receive(c, nc)
    }

    // Bluetooth でつながった（q の中で呼ぶ）
    func add(_ c: Client) { clients.append(c) }

    func gone(_ c: Client) {
        clients.removeAll { $0 === c }
        if screen === c { screen = nil }
        changed()
    }

    private func receive(_ c: Client, _ nc: NWConnection) {
        nc.receive(minimumIncompleteLength: 1, maximumLength: 65536) { [weak self] data, _, done, err in
            guard let self = self else { return }
            if let d = data, !d.isEmpty { self.input(c, d) }
            if done || err != nil {
                nc.cancel()
                return
            }
            self.receive(c, nc)
        }
    }

    // 届いた中身を行に分ける（q の中で呼ぶ）
    func input(_ c: Client, _ d: Data) {
        c.last = Date()
        c.buf.append(d)
        while let i = c.buf.firstIndex(of: 10) {
            let lineData = c.buf.subdata(in: c.buf.startIndex..<i)
            c.buf.removeSubrange(c.buf.startIndex...i)
            guard let line = String(data: lineData, encoding: .utf8) else { continue }
            handle(c, line)
        }
    }

    private func handle(_ c: Client, _ line: String) {
        if line.hasPrefix("H ") {
            // 名前は許可を聞く画面に出るので、長いものや改行を入れない
            c.name = String(line.dropFirst(2).filter { !$0.isNewline }.prefix(40))
        } else if line.hasPrefix("A ") {
            let a = line.split(separator: " ")
            guard a.count >= 3, a[1].count >= 16, c.key.isEmpty else { return }
            c.key = String(a[1])
            c.note = a[2] == "note"
            if c.bt {  // 文字を打って確かめた相手。切り抜きだけ
                if c.note { ready(c) } else { c.refuse("A 0") }
            } else if keys.contains(c.key) { ready(c) } else { DispatchQueue.main.async { self.onAsk?(c) } }
        } else if !c.allowed {
            return  // 許可されるまでは何も受け取らない
        } else if line.hasPrefix("G ") {
            let a = line.split(separator: " ").map(String.init)
            guard c === screen, a.count >= 3, let w = Int(a[1]), let h = Int(a[2]) else { return }
            let force = a.count > 3 && a[3] == "1"
            let color = a.count > 4 && a[4] == "1"
            let quality = a.count > 5 ? Int(a[5]).map { max(1, min(100, $0)) } : nil
            if let jpg = grab?(w, h, force, color, quality) {
                c.sendImage(jpg)
            } else if quality != nil {
                c.send("F")  // 速さ優先のときは、変わっていないことも答える（Kindle がすぐ次を聞けるように）
            }
        } else if !line.isEmpty && line != "N" {
            DispatchQueue.main.async { self.onLine?(c, line) }
        }
    }

    private func ready(_ c: Client) {
        guard clients.contains(where: { $0 === c }) else { return }  // 聞いている間に切れた（次につなぐときは聞かない）
        c.allowed = true
        if !c.note {
            if let old = screen, old !== c { old.refuse("A 2") }
            screen = c
        }
        c.send(c.bt ? "A 1 \(name)" : "A 1")
        if !c.note { c.send("S \(screenW) \(screenH) \(name)") }
        changed()
        DispatchQueue.main.async { self.onReady?(c) }
    }

    // 許可を聞いた答え
    func answer(_ c: Client, _ ok: Bool) {
        q.async {
            if !ok { c.refuse("A 0"); return }
            self.keys.insert(c.key)
            UserDefaults.standard.set(Array(self.keys), forKey: "keys")
            self.ready(c)
        }
    }

    func forget() {
        q.async {
            self.keys = []
            UserDefaults.standard.removeObject(forKey: "keys")
            for c in self.clients { c.allowed = false; c.cancel() }
        }
    }

    // リモコンの相手に送る
    func send(_ line: String) { q.async { self.screen?.send(line) } }

    // 手書きノートを開いている Kindle 全部に送る
    func sendNotes(_ line: String) { q.async { for c in self.clients where c.note && c.allowed { c.send(line) } } }

    // いまの様子（メインのスレッドで使う写し。q を待つと、画面を撮っている間に互いを待って止まる）
    private(set) var hasScreen = false
    private(set) var peers: [String] = []

    private func changed() {
        let s = screen != nil, p = clients.filter { $0.allowed }.map { $0.name }
        DispatchQueue.main.async {
            self.hasScreen = s
            self.peers = p
            self.onChange?()
        }
    }

    func sendScreen() { send("S \(screenW) \(screenH) \(name)") }

    // 1 秒ごとに UDP 47330 へ名乗りを流す（255.255.255.255 と、各ネットワークのブロードキャスト番地）
    private func startBeacon() {
        beaconFd = socket(AF_INET, SOCK_DGRAM, 0)
        var on: Int32 = 1
        setsockopt(beaconFd, SOL_SOCKET, SO_BROADCAST, &on, socklen_t(MemoryLayout<Int32>.size))
        let t = DispatchSource.makeTimerSource(queue: q)
        t.schedule(deadline: .now(), repeating: 1)
        t.setEventHandler { [weak self] in
            guard let self = self else { return }
            self.beacon()
            // Kindle は 3 秒ごとに何か送る。15 秒来なければ切れたとみなす
            for c in self.clients where Date().timeIntervalSince(c.last) > (c.bt ? 30 : 15) { c.cancel() }
            self.tick += 1
            if self.tick % 5 == 0 { for c in self.clients where c.bt && c.allowed { c.send("N") } }  // Kindle が、切れたことに気づけるように
        }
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

// MARK: - Bluetooth

// 手書きノートとの切り抜きのやりとりを、BLE でする（同じ Wi-Fi につなげないとき）。Kindle 側は kindle/runtime/pcble.py。
//  - Kindle が名乗り（目印 advUUID）、こちらからつなぐ。流れる行は Wi-Fi の役 note と同じ
//  - 鍵は、Kindle に出た 16 文字（80 ビット）から作る。つなぐたびに両方の乱数を混ぜ、全部を暗号にして印を付ける
enum BTCrypto {
    static let letters = Set("0123456789ABCDEFGHJKMNPQRSTVWXYZ")

    // 打った文字をそろえる（小文字・全角・空白・- を許し、使わない字は似た字に）。16 文字でなければ nil
    static func normalize(_ s: String) -> String? {
        let half = s.applyingTransform(.fullwidthToHalfwidth, reverse: false) ?? s
        var out = ""
        for ch in half.uppercased() {
            let c: Character = ch == "O" ? "0" : (ch == "I" || ch == "L") ? "1" : ch
            if letters.contains(c) { out.append(c) }
        }
        return out.count == 16 ? out : nil
    }

    static func sha(_ parts: Data...) -> Data {
        var h = SHA256()
        for p in parts { h.update(data: p) }
        return Data(h.finalize())
    }

    static func mac(_ key: Data, _ parts: Data...) -> Data {
        var h = HMAC<SHA256>(key: SymmetricKey(data: key))
        for p in parts { h.update(data: p) }
        return Data(h.finalize())
    }

    static func psk(_ code: String) -> Data { sha(Data("M5 PC Pen ".utf8), Data(code.utf8)) }
    static func id(_ psk: Data) -> Data { Data(sha(Data("M5B1 id".utf8), psk).prefix(4)) }
    static func be32(_ n: UInt32) -> Data { Data([UInt8(n >> 24), UInt8(n >> 16 & 255), UInt8(n >> 8 & 255), UInt8(n & 255)]) }
}

// 片方向の暗号。1 区切り = 長さ 2 バイト・暗号文・印 16 バイト。番号を 1 ずつ進めるので、入れ替えや送り直しも通らない
struct BTBox {
    let enc: Data, mac: Data
    var seq: UInt32 = 0

    init(_ ks: Data, _ way: String) {
        enc = BTCrypto.mac(ks, Data("\(way) enc".utf8))
        mac = BTCrypto.mac(ks, Data("\(way) mac".utf8))
    }

    private func xor(_ d: Data) -> Data {
        var out = [UInt8](d)
        var i = 0
        var block: UInt32 = 0
        while i < out.count {
            let key = [UInt8](BTCrypto.sha(enc, BTCrypto.be32(seq), BTCrypto.be32(block)))
            for j in 0..<min(32, out.count - i) { out[i + j] ^= key[j] }
            i += 32
            block += 1
        }
        return Data(out)
    }

    private func tag(_ head: Data, _ ct: Data) -> Data { Data(BTCrypto.mac(mac, BTCrypto.be32(seq), head, ct).prefix(16)) }

    mutating func seal(_ d: Data) -> Data {
        let ct = xor(d)
        let head = Data([UInt8(ct.count >> 8), UInt8(ct.count & 255)])
        let t = tag(head, ct)
        seq += 1
        return head + ct + t
    }

    // 合わなければ nil
    mutating func open(_ head: Data, _ ct: Data, _ t: Data) -> Data? {
        let want = tag(head, ct)
        guard want.count == t.count else { return nil }
        var bad: UInt8 = 0
        for (a, b) in zip(want, t) { bad |= a ^ b }
        guard bad == 0 else { return nil }
        let d = xor(ct)
        seq += 1
        return d
    }
}

final class Bluetooth: NSObject, CBCentralManagerDelegate, CBPeripheralDelegate {
    static let advUUID = CBUUID(string: "4D355043-5065-6E31-8000-00805F9B34FB")
    static let service = CBUUID(string: "6E400001-B5A3-F393-E0A9-E50E24DCCA9E")
    static let rxUUID = CBUUID(string: "6E400002-B5A3-F393-E0A9-E50E24DCCA9E")  // Mac → Kindle
    static let txUUID = CBUUID(string: "6E400003-B5A3-F393-E0A9-E50E24DCCA9E")  // Kindle → Mac

    var onCode: ((String, Data) -> Void)?  // 知らない Kindle（名前・文字の番号）。文字を聞いて answer で返す。メインのスレッドで呼ぶ
    var onState: ((String) -> Void)?  // メニューに出す様子。メインのスレッドで呼ぶ
    private let server: Server
    // ここから下は server.q の中だけで使う
    private var central: CBCentralManager?
    private var codes: [String] = UserDefaults.standard.stringArray(forKey: "btCodes") ?? []  // 打った文字
    private var ignored: Set<UUID> = []  // 文字を打たなかった Kindle（メニューで入れ直すまで、つながない）
    private var per: CBPeripheral?
    private var rx: CBCharacteristic?
    private var since = Date()  // つなぎ始めた時刻
    private var inBuf = Data(), outBuf = Data()
    private var afterSend: (() -> Void)?
    private var wrote = false
    private var hello: Data?  // Kindle の名乗り（番号 4 バイト・乱数 16 バイト）
    private var sealBox: BTBox?, openBox: BTBox?
    private var client: Client?
    private var timer: DispatchSourceTimer?

    init(server: Server) { self.server = server }

    private func tell(_ s: String) { DispatchQueue.main.async { self.onState?(s) } }

    func start() {
        server.q.async {
            guard self.central == nil else { return }
            self.ignored = []
            self.central = CBCentralManager(delegate: self, queue: self.server.q)
            let t = DispatchSource.makeTimerSource(queue: self.server.q)
            t.schedule(deadline: .now() + 5, repeating: 5)
            t.setEventHandler { [weak self] in
                // つなぎかけのまま進まなければ、やめて探し直す
                guard let self = self, let p = self.per, self.hello == nil, Date().timeIntervalSince(self.since) > 20 else { return }
                self.central?.cancelPeripheralConnection(p)
                self.ended()
            }
            t.resume()
            self.timer = t
        }
    }

    func stop() {
        server.q.async {
            self.timer?.cancel()
            self.timer = nil
            self.central?.stopScan()
            self.hangup()
            self.reset()
            self.central = nil
        }
    }

    func forget() {
        server.q.async {
            self.codes = []
            UserDefaults.standard.removeObject(forKey: "btCodes")
            self.hangup()
        }
    }

    private func hangup() { if let p = per { central?.cancelPeripheralConnection(p) } }

    private func scan() {
        guard let c = central, c.state == .poweredOn, per == nil else { return }
        c.stopScan()  // 一度見つけたものも、また知らせてもらう
        c.scanForPeripherals(withServices: [Bluetooth.advUUID], options: nil)
        tell("Kindle を探しています")
    }

    private func reset() {
        let c = client
        client = nil
        per?.delegate = nil
        per = nil
        rx = nil
        hello = nil
        sealBox = nil
        openBox = nil
        afterSend = nil
        wrote = false
        inBuf = Data()
        outBuf = Data()
        if let c = c { server.gone(c) }
    }

    // 切れた。少し待って、また探す
    private func ended() {
        reset()
        server.q.asyncAfter(deadline: .now() + 1) { [weak self] in self?.scan() }
    }

    func centralManagerDidUpdateState(_ c: CBCentralManager) {
        if c.state == .poweredOn { scan(); return }
        reset()
        switch c.state {
        case .unauthorized: tell("許可がありません（プライバシーとセキュリティ → Bluetooth）")
        case .poweredOff: tell("Mac の Bluetooth がオフです")
        case .unsupported: tell("この Mac では使えません")
        default: break
        }
    }

    func centralManager(_ c: CBCentralManager, didDiscover p: CBPeripheral, advertisementData: [String: Any], rssi RSSI: NSNumber) {
        guard per == nil, !ignored.contains(p.identifier) else { return }
        per = p
        p.delegate = self
        since = Date()
        c.stopScan()
        c.connect(p, options: nil)
    }

    func centralManager(_ c: CBCentralManager, didConnect p: CBPeripheral) { p.discoverServices([Bluetooth.service]) }

    func centralManager(_ c: CBCentralManager, didFailToConnect p: CBPeripheral, error: Error?) { if p === per { ended() } }

    func centralManager(_ c: CBCentralManager, didDisconnectPeripheral p: CBPeripheral, error: Error?) { if p === per { ended() } }

    func peripheral(_ p: CBPeripheral, didDiscoverServices error: Error?) {
        guard let s = p.services?.first(where: { $0.uuid == Bluetooth.service }) else { hangup(); return }
        p.discoverCharacteristics([Bluetooth.rxUUID, Bluetooth.txUUID], for: s)
    }

    func peripheral(_ p: CBPeripheral, didDiscoverCharacteristicsFor s: CBService, error: Error?) {
        rx = s.characteristics?.first { $0.uuid == Bluetooth.rxUUID }
        guard rx != nil, let tx = s.characteristics?.first(where: { $0.uuid == Bluetooth.txUUID }) else { hangup(); return }
        p.setNotifyValue(true, for: tx)
    }

    func peripheral(_ p: CBPeripheral, didUpdateValueFor ch: CBCharacteristic, error: Error?) {
        guard p === per, let d = ch.value else { return }
        inBuf.append(d)
        if hello == nil {
            guard inBuf.count >= 24 else { return }
            guard inBuf.prefix(4) == Data("M5B1".utf8) else { hangup(); return }
            let h = Data(inBuf.dropFirst(4).prefix(20))
            hello = h
            inBuf = Data(inBuf.dropFirst(24))
            if !handshake() {
                let name = p.name ?? "Kindle"
                DispatchQueue.main.async { self.onCode?(name, Data(h.prefix(4))) }
            }
        }
        while let c = client, inBuf.count >= 2 {
            let head = Data(inBuf.prefix(2))
            let n = Int(head[0]) << 8 | Int(head[1])
            guard inBuf.count >= 2 + n + 16 else { return }
            let ct = Data(inBuf.dropFirst(2).prefix(n)), tag = Data(inBuf.dropFirst(2 + n).prefix(16))
            inBuf = Data(inBuf.dropFirst(2 + n + 16))
            guard let plain = openBox?.open(head, ct, tag) else { hangup(); return }
            server.input(c, plain)
        }
    }

    // 知っている文字の Kindle なら、鍵を作って始める
    private func handshake() -> Bool {
        guard let h = hello, let p = per else { return false }
        guard let psk = codes.map({ BTCrypto.psk($0) }).first(where: { BTCrypto.id($0) == Data(h.prefix(4)) }) else { return false }
        let nonce = Data((0..<16).map { _ in UInt8.random(in: 0...255) })  // 既定の乱数は、暗号に使えるもの
        let ks = BTCrypto.mac(psk, Data("M5B1".utf8), Data(h.dropFirst(4)), nonce)
        openBox = BTBox(ks, "K")
        sealBox = BTBox(ks, "P")
        outBuf.append(nonce)
        // 遅れて呼ばれたときに、次につないだ相手へ送ったり切ったりしないよう、同じ相手かを見る
        var me: () -> Bool = { false }
        let c = Client(bt: true,
                       write: { [weak self] d, done in self?.server.q.async { if me() { self?.write(d, done) } } },
                       cancel: { [weak self] in self?.server.q.async { if me() { self?.hangup() } } })
        me = { [weak self, weak c, weak p] in c != nil && self?.client === c && self?.per === p }
        client = c
        server.add(c)
        tell("つながっています")
        pump()
        return true
    }

    // 打った文字の答え（合っているのは確かめてある）。nil ならやめた
    func answer(_ code: String?) {
        server.q.async {
            if let c = code {
                if !self.codes.contains(c) { self.codes.append(c) }
                UserDefaults.standard.set(self.codes, forKey: "btCodes")
            }
            guard let p = self.per, self.hello != nil, self.client == nil else { return }  // 打っている間に切れた（次は自動でつながる）
            if code == nil {
                self.ignored.insert(p.identifier)
                self.hangup()
            } else if !self.handshake() {
                self.hangup()
            }
        }
    }

    private func write(_ d: Data, _ done: (() -> Void)?) {
        guard var box = sealBox else { return }
        var i = d.startIndex
        while i < d.endIndex {
            let e = min(d.endIndex, i + 2000)
            outBuf.append(box.seal(Data(d[i..<e])))
            i = e
        }
        sealBox = box
        if done != nil { afterSend = done }
        pump()
    }

    // 送れるだけ送る。いっぱいになったら、送れるようになった知らせ（peripheralIsReady）で続ける
    private func pump() {
        guard let p = per, let rx = rx else { return }
        let n = max(20, p.maximumWriteValueLength(for: .withoutResponse))
        var i = outBuf.startIndex
        while i < outBuf.endIndex, p.canSendWriteWithoutResponse || !wrote {  // 一度書くまでは、送れないと答えることがある
            wrote = true
            let e = min(outBuf.endIndex, i + n)
            p.writeValue(Data(outBuf[i..<e]), for: rx, type: .withoutResponse)
            i = e
        }
        outBuf = Data(outBuf[i...])
        if outBuf.isEmpty, let f = afterSend {
            afterSend = nil
            server.q.asyncAfter(deadline: .now() + 0.5, execute: f)
        }
    }

    func peripheralIsReady(toSendWriteWithoutResponse p: CBPeripheral) { if p === per { pump() } }
}

// MARK: - アプリ

final class App: NSObject, NSApplicationDelegate {
    let ink = Ink()
    var overlay: Overlay!
    let server = Server()
    lazy var bt = Bluetooth(server: server)
    var btItem: NSMenuItem!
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
    var clips: [Clip] = []  // 切り抜き（古い順。新しい方から 10 枚だけ覚えておく）
    var autoItem: NSMenuItem!
    var pbCount = NSPasteboard.general.changeCount  // ここまでは見た（起動する前のものは送らない）
    var pbTimer: Timer?
    var asking = false
    var leftDown: CGPoint?  // 左のボタンを押している所
    var lastClick: (Date, CGPoint, Int64) = (.distantPast, .zero, 0)  // 続けて押したら、ダブルクリックにする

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
        btItem = NSMenuItem(title: App.btTitle, action: #selector(toggleBluetooth), keyEquivalent: "")
        btItem.target = self
        menu.addItem(btItem)
        menu.addItem(.separator())
        let forget = NSMenuItem(title: "Kindle の許可を全部取り消す", action: #selector(forgetAll), keyEquivalent: "")
        forget.target = self
        menu.addItem(forget)
        menu.addItem(.separator())
        let quit = NSMenuItem(title: "終わる", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
        menu.addItem(quit)
        menu.delegate = self
        status.menu = menu

        useScreen()
        NotificationCenter.default.addObserver(forName: NSApplication.didChangeScreenParametersNotification, object: nil,
                                               queue: .main) { [weak self] _ in self?.useScreen() }
        server.onLine = { [weak self] c, l in
            if c.note { self?.applyNote(c, l) } else { self?.apply(l) }
        }
        // 窓を出している間もほかの行を受け取れるように、メインの列（DispatchQueue.main）の外で出す
        server.onAsk = { [weak self] c in _ = Timer.scheduledTimer(withTimeInterval: 0, repeats: false) { _ in self?.ask(c) } }
        server.onReady = { [weak self] c in if c.note { self?.offerClip(c) } }  // つながる前に切り抜いていたら出す
        server.onChange = { [weak self] in
            guard let self = self else { return }
            let p = self.server.peers
            self.statusLine.title = p.isEmpty ? "Kindle を待っています" : p.joined(separator: "・") + " とつながっています"
            self.status.button?.title = p.isEmpty ? "✎" : "✎●"
            if !self.server.hasScreen {
                self.overlay.view.cursor = nil
                if let at = self.leftDown { self.post(.leftMouseUp, at) }  // 押したまま切れた
                self.leftDown = nil
                self.redraw()
            }
        }
        server.grab = { [weak self] w, h, force, color, quality in
            guard let self = self else { return nil }
            let display = DispatchQueue.main.sync { self.displayNumber() }
            return self.capture.grab(display: display, w: w, h: h, force: force, color: color, quality: quality)
        }
        bt.onState = { [weak self] s in
            guard let self = self, self.btItem.state == .on else { return }
            self.btItem.title = App.btTitle + " — " + s
        }
        bt.onCode = { [weak self] name, id in
            _ = Timer.scheduledTimer(withTimeInterval: 0, repeats: false) { _ in self?.askCode(name, id) }
        }
        // 前に使い始めた所で落ちていたら（許可の説明が無い動かし方だと、macOS に落とされる）、自分からは使わない
        if UserDefaults.standard.bool(forKey: "bt") {
            if UserDefaults.standard.bool(forKey: "btTrying") { UserDefaults.standard.set(false, forKey: "btTrying") } else { startBluetooth() }
        }
        // クリップボードが変わったことを知らせる仕組みは無いので、番号をときどき見る（中身は読まない）
        pbTimer = Timer.scheduledTimer(withTimeInterval: 0.4, repeats: true) { [weak self] _ in self?.checkClipboard() }
        do { try server.start() } catch {
            let a = NSAlert()
            a.messageText = "Kindle を待つ口（TCP \(tcpPort) 番）を開けませんでした: \(error)"
            a.runModal()
        }
        print("Kindle の「PC リモコン」か「手書きノート」から、この Mac（\(server.name)）につなげます。終わるときは Ctrl+C か、メニューバーの ✎ から")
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
        if server.hasScreen { server.send("C") } else { ink.reset(); redraw() }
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
        let c = Clip(img)
        clips = Array((clips + [c]).suffix(10))
        server.sendNotes("Q \(c.id) \(img.width) \(img.height)")
        return true
    }

    func offerClip(_ to: Client) {
        // Kindle が一度開いたものと、古いものは、つなぎ直しても出さない
        guard let c = clips.last, !c.opened, Date().timeIntervalSince(c.time) < 300 else { return }
        to.send("Q \(c.id) \(c.img.width) \(c.img.height)")
    }

    // 手書きノートからの行
    func applyNote(_ from: Client, _ line: String) {
        let a = line.split(separator: " ")
        guard a.count > 1, let n = Int(a[1]) else { return }
        switch a[0] {
        case "T":  // T <番号> <幅> <高さ> <カラー>: 切り抜きの絵が欲しい
            if a.count >= 4, let c = clips.first(where: { $0.id == n }),
               let jpg = from.bt ? c.smallJpeg(w: Int(a[2]) ?? 0, h: Int(a[3]) ?? 0, color: a.count > 4 && a[4] == "1")
                   : c.jpeg(w: Int(a[2]) ?? 0, h: Int(a[3]) ?? 0, color: a.count > 4 && a[4] == "1") {
                c.opened = true
                from.sendImage(jpg, id: n)
            } else {
                from.send("L \(n) 0")
            }
        case "J":  // J <番号> <rrggbb> <濃さ 0〜255> <1 塗り + 2 下が透ける>: 線を始める（番号は切り抜き）
            guard a.count >= 5, let rgb = Int(a[2], radix: 16), let al = Int(a[3]), let fl = Int(a[4]) else { return }
            from.work = clips.first { $0.id == n }
            from.work?.items.append(ClipItem(
                color: CGColor(srgbRed: CGFloat(rgb >> 16 & 255) / 255, green: CGFloat(rgb >> 8 & 255) / 255,
                               blue: CGFloat(rgb & 255) / 255, alpha: 1),
                alpha: CGFloat(al) / 255, fill: fl & 1 != 0, multiply: fl & 2 != 0))
        case "P":  // P <x> <y> <半径> ...（切り抜きのドットの 8 倍）
            guard let c = from.work, !c.items.isEmpty else { return }
            let v = a.dropFirst().map { CGFloat(Int($0) ?? 0) / 8 }
            for i in stride(from: 0, to: v.count - 2, by: 3) {
                c.items[c.items.count - 1].pts.append(CGPoint(x: v[i], y: v[i + 1]))
                c.items[c.items.count - 1].r.append(v[i + 2])
            }
        case "U": copyClip(from, n)  // U <番号>: 送った線を載せてクリップボードへ
        default: return
        }
    }

    func copyClip(_ from: Client, _ id: Int) {
        var ok = false
        from.work = nil
        if let c = clips.first(where: { $0.id == id }) {
            if let out = c.render(), let png = NSBitmapImageRep(cgImage: out).representation(using: .png, properties: [:]) {
                let pb = NSPasteboard.general
                pb.clearContents()
                ok = pb.setData(png, forType: .png)
                pbCount = pb.changeCount  // 自分で入れた絵を、また Kindle へ送らない
            }
            c.items = []
        }
        from.send("L \(id) \(ok ? 1 : 0)")
    }

    // --- Bluetooth

    static let btTitle = "Bluetooth でもつなぐ（手書きノートの切り抜きだけ）"

    func startBluetooth() {
        btItem.state = .on
        UserDefaults.standard.set(true, forKey: "bt")
        UserDefaults.standard.set(true, forKey: "btTrying")
        UserDefaults.standard.synchronize()
        bt.start()
        // 落とされるなら、すぐ。許可を聞く窓に答えるまで待つことはあるので、様子の知らせは待たない
        DispatchQueue.main.asyncAfter(deadline: .now() + 3) { UserDefaults.standard.set(false, forKey: "btTrying") }
    }

    @objc func toggleBluetooth() {
        if btItem.state != .on { startBluetooth(); return }
        btItem.state = .off
        btItem.title = App.btTitle
        UserDefaults.standard.set(false, forKey: "bt")
        bt.stop()
    }

    func askCode(_ name: String, _ id: Data) {
        if asking { bt.answer(nil); return }
        asking = true
        defer { asking = false }
        let al = NSAlert()
        al.messageText = "Kindle に出ている文字を打ってください"
        al.informativeText = "Bluetooth で「\(name)」が見つかりました。Kindle の手書きノートで ≡ →「PC とつなぐ」→「Bluetooth でつなぐ」を押すと出る 16 文字です。"
            + "一度打てば、次からは自動でつながります。自分の Kindle でなければ「やめる」を選んでください。"
        let box = NSTextField(frame: NSRect(x: 0, y: 0, width: 260, height: 24))
        box.placeholderString = "XXXX-XXXX-XXXX-XXXX"
        al.accessoryView = box
        al.addButton(withTitle: "つなぐ")
        al.addButton(withTitle: "やめる")
        al.window.initialFirstResponder = box
        while true {
            NSApp.activate(ignoringOtherApps: true)
            if al.runModal() != .alertFirstButtonReturn { bt.answer(nil); return }
            if let c = BTCrypto.normalize(box.stringValue), BTCrypto.id(BTCrypto.psk(c)) == id { bt.answer(c); return }
            al.messageText = "文字が合いません。もう一度確かめてください"
        }
    }

    // --- 許可

    func ask(_ c: Client) {
        if asking { server.answer(c, false); return }
        asking = true
        defer { asking = false }
        let al = NSAlert()
        al.messageText = "Kindle「\(c.name)」が、この Mac につなごうとしています。許可しますか？"
        al.informativeText = "許可すると、この Kindle から、画面を見る・マウスを動かす・クリップボードの画像を受け取って書き戻す、ができるようになります。"
            + "自分の Kindle を今つないだのでなければ、「許可しない」を選んでください。"
        al.addButton(withTitle: "許可しない")
        al.addButton(withTitle: "許可する")
        NSApp.activate(ignoringOtherApps: true)
        server.answer(c, al.runModal() == .alertSecondButtonReturn)
    }

    @objc func forgetAll() {
        server.forget()
        bt.forget()
    }

    // --- マウス

    func post(_ type: CGEventType, _ at: CGPoint, _ button: CGMouseButton = .left, clicks: Int64 = 1) {
        let e = CGEvent(mouseEventSource: nil, mouseType: type, mouseCursorPosition: at, mouseButton: button)
        e?.setIntegerValueField(.mouseEventClickState, value: clicks)
        e?.post(tap: .cghidEventTap)
    }

    // M <x> <y> <0 動かす|1 左を押す|2 左を離す|3 右クリック|4 ホイール> <目盛り>
    func mouse(_ a: [Substring]) {
        guard a.count >= 4 else { return }
        if !AXIsProcessTrusted() {
            // 許可がまだ: 押したときだけ、システムの案内を出す
            if a[3] == "1" {
                _ = AXIsProcessTrustedWithOptions([kAXTrustedCheckOptionPrompt.takeUnretainedValue() as String: true] as CFDictionary)
                server.send("K （Mac の「アクセシビリティ」の許可がまだです）")
            }
            return
        }
        // マウスの座標は、メインの画面の左上が原点
        let fr = screen.frame, top = NSScreen.screens[0].frame.maxY
        let p = CGPoint(x: fr.minX + f(a[1]) * (fr.width - 1), y: top - fr.maxY + f(a[2]) * (fr.height - 1))
        switch a[3] {
        case "0":
            if leftDown != nil { leftDown = p }
            post(leftDown == nil ? .mouseMoved : .leftMouseDragged, p)
        case "1":
            let same = Date().timeIntervalSince(lastClick.0) < NSEvent.doubleClickInterval && hypot(p.x - lastClick.1.x, p.y - lastClick.1.y) < 4
            lastClick = (Date(), p, same ? lastClick.2 + 1 : 1)
            leftDown = p
            post(.leftMouseDown, p, clicks: lastClick.2)
        case "2":
            leftDown = nil
            post(.leftMouseUp, p, clicks: lastClick.2)
        case "3":
            post(.rightMouseDown, p, .right)
            post(.rightMouseUp, p, .right)
        case "4":
            post(.mouseMoved, p)
            let n = Int32(max(-20, min(20, a.count > 4 ? Int(a[4]) ?? 0 : 0))) * 3
            CGEvent(scrollWheelEvent2Source: nil, units: .line, wheelCount: 1, wheel1: n, wheel2: 0, wheel3: 0)?.post(tap: .cghidEventTap)
        default: break
        }
    }

    func f(_ s: Substring) -> CGFloat { CGFloat(Int(s) ?? 0) / 10000 }

    func apply(_ line: String) {
        let a = line.split(separator: " ")
        guard let cmd = a.first else { return }
        switch cmd {
        case "M": mouse(a); return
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

// 試験（CI の box_test.py）: 暗号が Kindle 側（pcble.py）と同じになるか。引数は 文字・Kindle の乱数・Mac の乱数（16 進）・中身
if CommandLine.arguments.count == 6, CommandLine.arguments[1] == "--bt-test" {
    func bytes(_ s: String) -> Data {
        let c = Array(s)
        return Data(stride(from: 0, to: c.count, by: 2).map { UInt8(String(c[$0...($0 + 1)]), radix: 16)! })
    }
    func hex(_ d: Data) -> String { d.map { String(format: "%02x", $0) }.joined() }
    let a = CommandLine.arguments
    let psk = BTCrypto.psk(BTCrypto.normalize(a[2])!)
    let ks = BTCrypto.mac(psk, Data("M5B1".utf8), bytes(a[3]), bytes(a[4]))
    var one = BTBox(ks, "P"), two = BTBox(ks, "P")
    print(hex(BTCrypto.id(psk)))
    for _ in 0..<2 {
        let f = one.seal(Data(a[5].utf8))
        print(hex(f))
        guard two.open(Data(f.prefix(2)), Data(f.dropFirst(2).dropLast(16)), Data(f.suffix(16))) == Data(a[5].utf8) else { exit(1) }
    }
    exit(0)
}

let app = NSApplication.shared
let delegate = App()
app.delegate = delegate
app.setActivationPolicy(.accessory)  // Dock に出さない
signal(SIGINT) { _ in exit(0) }
app.run()
