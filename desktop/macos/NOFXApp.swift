import Cocoa
import CFNetwork
import Darwin
import WebKit

final class AppDelegate: NSObject, NSApplicationDelegate, NSWindowDelegate, WKNavigationDelegate, WKUIDelegate {
    private var window: NSWindow!
    private var webView: WKWebView!
    private var statusMenuItem: NSMenuItem!
    private var stopBackendMenuItem: NSMenuItem!
    private var restartBackendMenuItem: NSMenuItem!

    private var workspaceDir: URL!
    private var preferredDesktopPort: Int = 18080
    private var managedPort: Int?
    private var currentWebURL: URL?

    private var backendProcess: Process?
    private var managedBackendPID: Int32?
    private var allowTerminate = false
    private var isStartingBackend = false
    private var launchGeneration: Int = 0
    private var healthTimer: Timer?

    private var desktopPIDURL: URL { workspaceDir.appendingPathComponent("data/nofx_desktop.pid") }
    private var desktopPortURL: URL { workspaceDir.appendingPathComponent("data/nofx_desktop.port") }
    private var desktopLogURL: URL { workspaceDir.appendingPathComponent("data/nofx_desktop.log") }

    func applicationDidFinishLaunching(_ notification: Notification) {
        workspaceDir = resolveWorkspaceDir()
        if let dir = workspaceDir {
            preferredDesktopPort = readPreferredDesktopPort(from: dir)
        } else {
            showFatalAlert(
                title: "未找到 Qora 工作目录",
                message: "请将 Qora.app 放在项目根目录，或设置环境变量 QORA_HOME / NOFX_HOME 指向项目路径。"
            )
            NSApp.terminate(nil)
            return
        }

        setupMenuBar()
        setupWindowAndWebView()
        bootIndependentBackend()
    }

    func applicationShouldHandleReopen(_ sender: NSApplication, hasVisibleWindows flag: Bool) -> Bool {
        if !flag {
            window.makeKeyAndOrderFront(nil)
        }
        return true
    }

    func applicationShouldTerminate(_ sender: NSApplication) -> NSApplication.TerminateReply {
        if allowTerminate || !isManagedBackendAlive() {
            return .terminateNow
        }

        let pid = activeManagedPID() ?? 0
        let alert = NSAlert()
        alert.messageText = "正在退出 Qora 客户端"
        alert.informativeText = "当前客户端独立后台服务运行中（PID \(pid)）。\n\n如果还有实盘/模拟盘策略运行，建议保持后台运行或确认后再停止。"
        alert.alertStyle = .informational
        alert.addButton(withTitle: "停止后台并退出")
        alert.addButton(withTitle: "保持后台运行，仅关闭客户端")
        alert.addButton(withTitle: "取消")

        let resp = alert.runModal()
        switch resp {
        case .alertFirstButtonReturn:
            allowTerminate = true
            stopManagedBackendAndTerminate()
            return .terminateLater
        case .alertSecondButtonReturn:
            detachManagedBackend()
            allowTerminate = true
            return .terminateNow
        default:
            return .terminateCancel
        }
    }

    func windowShouldClose(_ sender: NSWindow) -> Bool {
        // Keep trading service alive when user clicks the red close button; reopen via Dock icon.
        window.orderOut(nil)
        return false
    }

    // MARK: - Window & WebView Setup

    private func setupWindowAndWebView() {
        let config = WKWebViewConfiguration()
        config.websiteDataStore = .default()
        config.preferences.setValue(true, forKey: "developerExtrasEnabled")

        let initialFrame = NSRect(x: 0, y: 0, width: 1440, height: 920)
        window = NSWindow(
            contentRect: initialFrame,
            styleMask: [.titled, .closable, .miniaturizable, .resizable],
            backing: .buffered,
            defer: false
        )
        window.title = "Qora — AI 量化交易台"
        window.minSize = NSSize(width: 1024, height: 680)
        window.backgroundColor = NSColor(calibratedRed: 0.043, green: 0.055, blue: 0.067, alpha: 1.0)
        window.setFrameAutosaveName("QoraMainWindow")
        if window.frame.size.width < 1024 {
            window.setContentSize(NSSize(width: 1440, height: 920))
            window.center()
        }
        window.delegate = self

        webView = WKWebView(frame: window.contentView!.bounds, configuration: config)
        webView.autoresizingMask = [.width, .height]
        webView.navigationDelegate = self
        webView.uiDelegate = self
        webView.setValue(false, forKey: "drawsBackground")

        window.contentView?.addSubview(webView)
        renderLoadingPage(status: "正在启动 Qora 客户端独立后台服务…")
        window.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
    }

    private func renderLoadingPage(
        status: String,
        errorHint: String? = nil,
        actions: [(title: String, action: String, secondary: Bool)] = []
    ) {
        let escapedStatus = htmlEscape(status)
        let extra: String
        if let errorHint {
            let btns = actions.map { item in
                let cls = item.secondary ? " class='sec'" : ""
                return "<button\(cls) onclick=\"window.location.href='\(item.action)'\">\(htmlEscape(item.title))</button>"
            }.joined(separator: "\n")
            extra = """
            <p class='err'>\(htmlEscape(errorHint))</p>
            <div class='actions'>\(btns)</div>
            """
        } else {
            extra = "<div class='spinner'></div>"
        }

        let html = """
        <!doctype html>
        <html lang="zh-CN">
        <head>
        <meta charset="utf-8">
        <style>
          body { margin: 0; background: #0b0e11; color: #eaecef; font-family: -apple-system, BlinkMacSystemFont, sans-serif;
                 display: flex; align-items: center; justify-content: center; height: 100vh; user-select: none; }
          .card { text-align: center; max-width: 560px; padding: 32px; }
          h1 { font-size: 28px; margin: 0 0 10px; letter-spacing: 0.06em; color: #f0b90b; }
          p { font-size: 14px; color: #9aa4b2; line-height: 1.6; }
          .err { color: #ff8a98; background: rgba(246,70,93,0.14); padding: 12px 16px; border-radius: 10px; text-align: left; white-space: pre-line; }
          .spinner { width: 28px; height: 28px; margin: 20px auto 0; border: 3px solid rgba(255,255,255,0.12);
                     border-top-color: #f0b90b; border-radius: 50%; animation: spin 0.8s linear infinite; }
          .actions { display: flex; gap: 10px; justify-content: center; margin-top: 14px; flex-wrap: wrap; }
          button { padding: 9px 18px; border-radius: 8px; border: 0; background: #f0b90b;
                   color: #0b0e11; font-weight: 600; cursor: pointer; font-size: 13px; }
          button.sec { background: #1e2329; color: #eaecef; border: 1px solid #2b3139; }
          @keyframes spin { to { transform: rotate(360deg); } }
        </style>
        </head>
        <body>
          <div class="card">
            <h1>Qora</h1>
            <p>\(escapedStatus)</p>
            \(extra)
          </div>
        </body>
        </html>
        """
        webView.loadHTMLString(html, baseURL: nil)
    }

    // MARK: - Menu Bar

    private func setupMenuBar() {
        let mainMenu = NSMenu()
        NSApp.mainMenu = mainMenu

        // App menu
        let appMenuItem = NSMenuItem()
        mainMenu.addItem(appMenuItem)
        let appMenu = NSMenu()
        appMenuItem.submenu = appMenu
        appMenu.addItem(withTitle: "关于 Qora", action: #selector(NSApplication.orderFrontStandardAboutPanel(_:)), keyEquivalent: "")
        appMenu.addItem(NSMenuItem.separator())
        appMenu.addItem(withTitle: "隐藏 Qora", action: #selector(NSApplication.hide(_:)), keyEquivalent: "h")
        appMenu.addItem(NSMenuItem.separator())
        appMenu.addItem(withTitle: "退出 Qora", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")

        // Edit menu (essential for Cmd+C / Cmd+V / Cmd+A inside WKWebView)
        let editMenuItem = NSMenuItem()
        mainMenu.addItem(editMenuItem)
        let editMenu = NSMenu(title: "编辑")
        editMenuItem.submenu = editMenu
        editMenu.addItem(withTitle: "撤销", action: Selector(("undo:")), keyEquivalent: "z")
        editMenu.addItem(withTitle: "重做", action: Selector(("redo:")), keyEquivalent: "Z")
        editMenu.addItem(NSMenuItem.separator())
        editMenu.addItem(withTitle: "剪切", action: #selector(NSText.cut(_:)), keyEquivalent: "x")
        editMenu.addItem(withTitle: "拷贝", action: #selector(NSText.copy(_:)), keyEquivalent: "c")
        editMenu.addItem(withTitle: "粘贴", action: #selector(NSText.paste(_:)), keyEquivalent: "v")
        editMenu.addItem(withTitle: "全选", action: #selector(NSText.selectAll(_:)), keyEquivalent: "a")

        // Service menu
        let serviceMenuItem = NSMenuItem()
        mainMenu.addItem(serviceMenuItem)
        let serviceMenu = NSMenu(title: "服务")
        serviceMenuItem.submenu = serviceMenu

        statusMenuItem = NSMenuItem(title: "后台状态: 检查中…", action: nil, keyEquivalent: "")
        statusMenuItem.isEnabled = false
        serviceMenu.addItem(statusMenuItem)
        serviceMenu.addItem(NSMenuItem.separator())

        let reloadItem = NSMenuItem(title: "刷新界面", action: #selector(reloadWebView), keyEquivalent: "r")
        serviceMenu.addItem(reloadItem)

        let homeItem = NSMenuItem(title: "回到首页", action: #selector(goHome), keyEquivalent: "H")
        homeItem.keyEquivalentModifierMask = [.command, .shift]
        serviceMenu.addItem(homeItem)

        let browserItem = NSMenuItem(title: "在浏览器中打开", action: #selector(openInBrowser), keyEquivalent: "B")
        browserItem.keyEquivalentModifierMask = [.command, .shift]
        serviceMenu.addItem(browserItem)

        serviceMenu.addItem(withTitle: "打开数据与日志目录", action: #selector(openDataFolder), keyEquivalent: "")
        serviceMenu.addItem(NSMenuItem.separator())

        restartBackendMenuItem = NSMenuItem(title: "重启独立后台服务", action: #selector(restartBackend), keyEquivalent: "")
        serviceMenu.addItem(restartBackendMenuItem)

        stopBackendMenuItem = NSMenuItem(title: "停止独立后台服务", action: #selector(stopManagedBackendMenuAction), keyEquivalent: "")
        serviceMenu.addItem(stopBackendMenuItem)

        // Window menu
        let windowMenuItem = NSMenuItem()
        mainMenu.addItem(windowMenuItem)
        let windowMenu = NSMenu(title: "窗口")
        windowMenuItem.submenu = windowMenu
        windowMenu.addItem(withTitle: "关闭窗口（保持后台）", action: #selector(NSWindow.performClose(_:)), keyEquivalent: "w")
        windowMenu.addItem(withTitle: "最小化", action: #selector(NSWindow.performMiniaturize(_:)), keyEquivalent: "m")
        windowMenu.addItem(withTitle: "缩放", action: #selector(NSWindow.performZoom(_:)), keyEquivalent: "")
        NSApp.windowsMenu = windowMenu
    }

    private func updateMenuState() {
        if isStartingBackend {
            let portInfo = managedPort.map { "127.0.0.1:\($0)" } ?? "分配端口中"
            statusMenuItem.title = "后台状态: 正在启动独立后台 (\(portInfo))…"
            stopBackendMenuItem.isEnabled = isManagedBackendAlive()
            restartBackendMenuItem.isEnabled = false
        } else if isManagedBackendAlive(), let pid = activeManagedPID(), let port = managedPort {
            statusMenuItem.title = "后台状态: 独立后台运行中 (PID \(pid) · 127.0.0.1:\(port))"
            stopBackendMenuItem.isEnabled = true
            restartBackendMenuItem.isEnabled = true
        } else {
            statusMenuItem.title = "后台状态: 未运行"
            stopBackendMenuItem.isEnabled = false
            restartBackendMenuItem.isEnabled = true
        }
    }

    @objc private func reloadWebView() {
        guard let url = currentWebURL else { return }
        if webView.url == nil || webView.url?.scheme == "about" {
            webView.load(URLRequest(url: url))
        } else {
            webView.reload()
        }
    }

    @objc private func goHome() {
        guard let url = currentWebURL else { return }
        webView.load(URLRequest(url: url))
    }

    @objc private func openInBrowser() {
        guard let url = currentWebURL else { return }
        NSWorkspace.shared.open(url)
    }

    @objc private func openDataFolder() {
        let dataDir = workspaceDir.appendingPathComponent("data")
        NSWorkspace.shared.open(dataDir)
    }

    @objc private func stopManagedBackendMenuAction() {
        healthTimer?.invalidate()
        launchGeneration += 1
        isStartingBackend = false
        terminateManagedBackend { [weak self] in
            guard let self else { return }
            self.updateMenuState()
            self.renderLoadingPage(
                status: "独立后台服务已停止",
                errorHint: "你可以点击下方重新启动客户端独立后台服务。",
                actions: [
                    ("启动独立后台", "nofx-action://restart-managed", false)
                ]
            )
        }
    }

    @objc private func restartBackend() {
        healthTimer?.invalidate()
        launchGeneration += 1
        isStartingBackend = true
        updateMenuState()
        renderLoadingPage(status: "正在重启客户端独立后台服务…")
        terminateManagedBackend { [weak self] in
            guard let self else { return }
            self.isStartingBackend = false
            self.startManagedBackend()
        }
    }

    // MARK: - Independent Backend Lifecycle

    /// Boots the desktop-managed backend without ever attaching to CLI processes on 8080/3000.
    /// If the user previously closed the app with "keep backend running", it reconnects only to
    /// the desktop app's own PID/port recorded in data/nofx_desktop.pid + data/nofx_desktop.port.
    private func bootIndependentBackend() {
        if let saved = readDesktopState(),
           isNofxProcessAlive(pid: saved.pid),
           let healthURL = URL(string: "http://127.0.0.1:\(saved.port)/api/health") {
            checkURLStatus(healthURL) { [weak self] code in
                guard let self else { return }
                if code == 200 {
                    self.managedBackendPID = saved.pid
                    self.managedPort = saved.port
                    self.currentWebURL = URL(string: "http://127.0.0.1:\(saved.port)")!
                    self.updateMenuState()
                    self.webView.load(URLRequest(url: self.currentWebURL!))
                } else {
                    self.removeDesktopStateFiles()
                    self.checkExternalConflictAndStart()
                }
            }
            return
        }

        removeDesktopStateFiles()
        checkExternalConflictAndStart()
    }

    private func checkExternalConflictAndStart() {
        let externalPIDs = findExternalNofxPIDs(excluding: activeManagedPID())
        if !externalPIDs.isEmpty {
            let pidList = externalPIDs.map(String.init).joined(separator: ", ")
            updateMenuState()
            renderLoadingPage(
                status: "检测到命令行中已有后台进程正在运行",
                errorHint: "当前系统中有独立于客户端的后台进程正在运行（PID: \(pidList)）。\n客户端不会复用命令行后台；为避免同一数据库与实盘策略重复下单，请先停止命令行后台后再独立启动。",
                actions: [
                    ("停止命令行后台并独立启动", "nofx-action://stop-cli-and-start", false),
                    ("重新检测", "nofx-action://retry-boot", true)
                ]
            )
            return
        }

        startManagedBackend()
    }

    private func stopExternalNofxAndStart() {
        renderLoadingPage(status: "正在停止命令行后台进程并启动客户端独立后台…")
        DispatchQueue.global().async {
            let pids = self.findExternalNofxPIDs(excluding: self.activeManagedPID())
            for pid in pids {
                kill(pid, SIGTERM)
            }
            let deadline = Date().addingTimeInterval(8.0)
            while Date() < deadline {
                if self.findExternalNofxPIDs(excluding: self.activeManagedPID()).isEmpty {
                    break
                }
                Thread.sleep(forTimeInterval: 0.2)
            }
            let remaining = self.findExternalNofxPIDs(excluding: self.activeManagedPID())
            for pid in remaining {
                kill(pid, SIGKILL)
            }
            if !remaining.isEmpty {
                Thread.sleep(forTimeInterval: 0.5)
            }
            // Clear stale CLI pid file if it pointed to one of the stopped processes
            let cliPIDURL = self.workspaceDir.appendingPathComponent("data/nofx.pid")
            if let pidText = try? String(contentsOf: cliPIDURL, encoding: .utf8).trimmingCharacters(in: .whitespacesAndNewlines),
               let cliPID = Int32(pidText),
               !self.isNofxProcessAlive(pid: cliPID) {
                try? FileManager.default.removeItem(at: cliPIDURL)
            }

            DispatchQueue.main.async {
                self.startManagedBackend()
            }
        }
    }

    private func startManagedBackend() {
        if isStartingBackend {
            return
        }

        let binURL = workspaceDir.appendingPathComponent("nofx")
        guard FileManager.default.isExecutableFile(atPath: binURL.path) else {
            updateMenuState()
            renderLoadingPage(
                status: "未找到可执行的后台程序",
                errorHint: "缺少 \(binURL.path)，请先在项目目录执行 make desktop 或 go build -o nofx .",
                actions: [("重试启动", "nofx-action://restart-managed", false)]
            )
            return
        }

        let distIndex = workspaceDir.appendingPathComponent("web/dist/index.html")
        guard FileManager.default.fileExists(atPath: distIndex.path) else {
            updateMenuState()
            renderLoadingPage(
                status: "未找到前端构建产物 web/dist",
                errorHint: "请先在项目目录执行 cd web && npm run build",
                actions: [("重试启动", "nofx-action://restart-managed", false)]
            )
            return
        }

        guard let port = pickFreeLocalPort(preferred: preferredDesktopPort) else {
            updateMenuState()
            renderLoadingPage(
                status: "未找到可用的本地端口",
                errorHint: "端口 \(preferredDesktopPort)...\(preferredDesktopPort + 100) 均被占用。",
                actions: [("重试启动", "nofx-action://restart-managed", false)]
            )
            return
        }

        let dataDir = workspaceDir.appendingPathComponent("data")
        try? FileManager.default.createDirectory(at: dataDir, withIntermediateDirectories: true)
        if !FileManager.default.fileExists(atPath: desktopLogURL.path) {
            FileManager.default.createFile(atPath: desktopLogURL.path, contents: nil)
        }

        launchGeneration += 1
        let gen = launchGeneration
        isStartingBackend = true
        managedPort = port
        currentWebURL = URL(string: "http://127.0.0.1:\(port)")!
        updateMenuState()

        let proc = Process()
        proc.executableURL = binURL
        proc.currentDirectoryURL = workspaceDir
        proc.environment = buildChildEnvironment(port: port)

        if let logHandle = try? FileHandle(forWritingTo: desktopLogURL) {
            _ = try? logHandle.seekToEnd()
            proc.standardOutput = logHandle
            proc.standardError = logHandle
        }

        proc.terminationHandler = { [weak self] p in
            guard let self else { return }
            DispatchQueue.main.async {
                guard self.launchGeneration == gen else { return }
                self.healthTimer?.invalidate()
                self.isStartingBackend = false
                if self.backendProcess === p {
                    self.backendProcess = nil
                }
                if self.managedBackendPID == p.processIdentifier {
                    self.managedBackendPID = nil
                }
                self.removeDesktopStateFiles()
                self.updateMenuState()
                if !self.allowTerminate && p.terminationStatus != 0 {
                    self.renderLoadingPage(
                        status: "独立后台进程意外退出（退出码 \(p.terminationStatus)）",
                        errorHint: "请查看日志 \(self.desktopLogURL.path)",
                        actions: [("重新启动后台", "nofx-action://restart-managed", false)]
                    )
                }
            }
        }

        do {
            try proc.run()
            backendProcess = proc
            managedBackendPID = proc.processIdentifier
            writeDesktopStateFiles(pid: proc.processIdentifier, port: port)
            updateMenuState()
            renderLoadingPage(status: "正在启动客户端独立后台服务 (127.0.0.1:\(port))…")
            waitForHealthAndLoad(port: port, generation: gen, attemptsRemaining: 240)
        } catch {
            isStartingBackend = false
            managedPort = nil
            managedBackendPID = nil
            removeDesktopStateFiles()
            updateMenuState()
            renderLoadingPage(
                status: "启动后台失败",
                errorHint: error.localizedDescription,
                actions: [("重新启动后台", "nofx-action://restart-managed", false)]
            )
        }
    }

    private func waitForHealthAndLoad(port: Int, generation: Int, attemptsRemaining: Int) {
        healthTimer?.invalidate()
        guard generation == launchGeneration else { return }

        guard let healthURL = URL(string: "http://127.0.0.1:\(port)/api/health") else { return }
        healthTimer = Timer.scheduledTimer(withTimeInterval: 0.25, repeats: false) { [weak self] _ in
            guard let self, self.launchGeneration == generation else { return }
            self.checkURLStatus(healthURL) { status in
                guard self.launchGeneration == generation else { return }
                if status == 200 {
                    self.isStartingBackend = false
                    self.currentWebURL = URL(string: "http://127.0.0.1:\(port)")!
                    self.updateMenuState()
                    self.webView.load(URLRequest(url: self.currentWebURL!))
                } else if attemptsRemaining > 0 && self.isManagedBackendAlive() {
                    self.waitForHealthAndLoad(port: port, generation: generation, attemptsRemaining: attemptsRemaining - 1)
                } else {
                    self.isStartingBackend = false
                    self.terminateManagedBackend {
                        self.updateMenuState()
                        self.renderLoadingPage(
                            status: "独立后台服务启动超时",
                            errorHint: "请检查日志 \(self.desktopLogURL.path)",
                            actions: [("重新启动后台", "nofx-action://restart-managed", false)]
                        )
                    }
                }
            }
        }
    }

    private func stopManagedBackendAndTerminate() {
        healthTimer?.invalidate()
        launchGeneration += 1
        terminateManagedBackend {
            NSApp.reply(toApplicationShouldTerminate: true)
        }
    }

    private func detachManagedBackend() {
        backendProcess = nil
        managedBackendPID = nil
    }

    private func terminateManagedBackend(completion: @escaping () -> Void) {
        let proc = backendProcess
        let pid = proc?.processIdentifier ?? managedBackendPID
        backendProcess = nil
        managedBackendPID = nil

        guard let pid, pid > 0 else {
            removeDesktopStateFiles()
            completion()
            return
        }

        if let proc, proc.isRunning {
            proc.terminate()
        } else if isProcessAlive(pid: pid) {
            kill(pid, SIGTERM)
        }

        DispatchQueue.global().async {
            let deadline = Date().addingTimeInterval(8.0)
            while Date() < deadline {
                if let proc {
                    if !proc.isRunning { break }
                } else if !self.isProcessAlive(pid: pid) {
                    break
                }
                Thread.sleep(forTimeInterval: 0.15)
            }
            if let proc, proc.isRunning {
                kill(pid, SIGKILL)
            } else if self.isProcessAlive(pid: pid) {
                kill(pid, SIGKILL)
            }
            DispatchQueue.main.async {
                self.removeDesktopStateFiles()
                completion()
            }
        }
    }

    private func activeManagedPID() -> Int32? {
        if let proc = backendProcess, proc.isRunning {
            return proc.processIdentifier
        }
        if let pid = managedBackendPID, isNofxProcessAlive(pid: pid) {
            return pid
        }
        return nil
    }

    private func isManagedBackendAlive() -> Bool {
        activeManagedPID() != nil
    }

    private func checkURLStatus(_ url: URL, completion: @escaping (Int) -> Void) {
        var req = URLRequest(url: url)
        req.timeoutInterval = 1.0
        req.cachePolicy = .reloadIgnoringLocalAndRemoteCacheData

        URLSession.shared.dataTask(with: req) { _, resp, _ in
            let code = (resp as? HTTPURLResponse)?.statusCode ?? 0
            DispatchQueue.main.async { completion(code) }
        }.resume()
    }

    // MARK: - WKNavigationDelegate & WKUIDelegate

    func webView(_ webView: WKWebView, decidePolicyFor navigationAction: WKNavigationAction, decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        guard let url = navigationAction.request.url else {
            decisionHandler(.allow)
            return
        }
        if url.scheme == "nofx-action" {
            decisionHandler(.cancel)
            switch url.host {
            case "restart-managed":
                restartBackend()
            case "stop-cli-and-start":
                stopExternalNofxAndStart()
            case "retry-boot":
                bootIndependentBackend()
            default:
                break
            }
            return
        }
        if url.scheme == "about" || isLocalServerURL(url) {
            decisionHandler(.allow)
            return
        }
        if url.scheme == "http" || url.scheme == "https" {
            NSWorkspace.shared.open(url)
            decisionHandler(.cancel)
            return
        }
        decisionHandler(.allow)
    }

    func webView(_ webView: WKWebView, createWebViewWith configuration: WKWebViewConfiguration, for navigationAction: WKNavigationAction, windowFeatures: WKWindowFeatures) -> WKWebView? {
        if let url = navigationAction.request.url {
            if isLocalServerURL(url) {
                webView.load(navigationAction.request)
            } else {
                NSWorkspace.shared.open(url)
            }
        }
        return nil
    }

    func webView(_ webView: WKWebView, runJavaScriptAlertPanelWithMessage message: String, initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping () -> Void) {
        let alert = NSAlert()
        alert.messageText = "Qora"
        alert.informativeText = message
        alert.addButton(withTitle: "好")
        alert.runModal()
        completionHandler()
    }

    func webView(_ webView: WKWebView, runJavaScriptConfirmPanelWithMessage message: String, initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping (Bool) -> Void) {
        let alert = NSAlert()
        alert.messageText = "Qora"
        alert.informativeText = message
        alert.addButton(withTitle: "确定")
        alert.addButton(withTitle: "取消")
        completionHandler(alert.runModal() == .alertFirstButtonReturn)
    }

    private func isLocalServerURL(_ url: URL) -> Bool {
        guard let host = url.host?.lowercased(), let activePort = managedPort else { return false }
        let port = url.port ?? (url.scheme == "https" ? 443 : 80)
        return (host == "127.0.0.1" || host == "localhost") && port == activePort
    }

    // MARK: - Process & Port Helpers

    private func isProcessAlive(pid: Int32) -> Bool {
        guard pid > 0 else { return false }
        if kill(pid, 0) == 0 {
            return true
        }
        return errno == EPERM
    }

    private func isNofxProcessAlive(pid: Int32) -> Bool {
        guard isProcessAlive(pid: pid) else { return false }
        let proc = Process()
        proc.executableURL = URL(fileURLWithPath: "/bin/ps")
        proc.arguments = ["-p", "\(pid)", "-o", "comm="]
        let pipe = Pipe()
        proc.standardOutput = pipe
        proc.standardError = Pipe()
        do {
            try proc.run()
            proc.waitUntilExit()
            guard proc.terminationStatus == 0 else { return false }
            let data = pipe.fileHandleForReading.readDataToEndOfFile()
            let comm = String(data: data, encoding: .utf8)?.trimmingCharacters(in: .whitespacesAndNewlines) ?? ""
            return comm == "nofx" || comm.hasSuffix("/nofx")
        } catch {
            return false
        }
    }

    private func findExternalNofxPIDs(excluding ownPID: Int32?) -> [Int32] {
        let proc = Process()
        proc.executableURL = URL(fileURLWithPath: "/usr/bin/pgrep")
        proc.arguments = ["-x", "nofx"]
        let pipe = Pipe()
        proc.standardOutput = pipe
        proc.standardError = Pipe()
        do {
            try proc.run()
            proc.waitUntilExit()
            guard proc.terminationStatus == 0 else { return [] }
            let data = pipe.fileHandleForReading.readDataToEndOfFile()
            let output = String(data: data, encoding: .utf8) ?? ""
            return output
                .split(whereSeparator: \.isNewline)
                .compactMap { Int32($0.trimmingCharacters(in: .whitespaces)) }
                .filter { $0 > 0 && $0 != ownPID }
        } catch {
            return []
        }
    }

    private func pickFreeLocalPort(preferred: Int) -> Int? {
        for candidate in preferred...(preferred + 100) {
            if isTCPPortFree(port: candidate) {
                return candidate
            }
        }
        return nil
    }

    private func isTCPPortFree(port: Int) -> Bool {
        guard port > 0 && port <= 65535 else { return false }
        let fd = Darwin.socket(AF_INET, SOCK_STREAM, 0)
        if fd < 0 { return false }
        defer { Darwin.close(fd) }

        var addr = sockaddr_in()
        addr.sin_len = UInt8(MemoryLayout<sockaddr_in>.size)
        addr.sin_family = sa_family_t(AF_INET)
        addr.sin_port = in_port_t(port).bigEndian
        addr.sin_addr = in_addr(s_addr: inet_addr("127.0.0.1"))

        let result = withUnsafePointer(to: &addr) {
            $0.withMemoryRebound(to: sockaddr.self, capacity: 1) {
                Darwin.bind(fd, $0, socklen_t(MemoryLayout<sockaddr_in>.size))
            }
        }
        return result == 0
    }

    // MARK: - Workspace & Environment Helpers

    private func resolveWorkspaceDir() -> URL? {
        let fm = FileManager.default
        var candidates: [URL] = []

        if let envHome = ProcessInfo.processInfo.environment["QORA_HOME"], !envHome.isEmpty {
            candidates.append(URL(fileURLWithPath: envHome))
        }
        if let envHome = ProcessInfo.processInfo.environment["NOFX_HOME"], !envHome.isEmpty {
            candidates.append(URL(fileURLWithPath: envHome))
        }
        if let plistDir = Bundle.main.object(forInfoDictionaryKey: "NOFXWorkspaceDir") as? String, !plistDir.isEmpty {
            candidates.append(URL(fileURLWithPath: plistDir))
        }
        candidates.append(Bundle.main.bundleURL.deletingLastPathComponent())

        for dir in candidates {
            let bin = dir.appendingPathComponent("nofx").path
            let goMod = dir.appendingPathComponent("go.mod").path
            if fm.isExecutableFile(atPath: bin) || fm.fileExists(atPath: goMod) {
                return dir
            }
        }
        return nil
    }

    private func readPreferredDesktopPort(from dir: URL) -> Int {
        if let envPort = ProcessInfo.processInfo.environment["NOFX_DESKTOP_PORT"],
           let p = Int(envPort), p > 0, p <= 65535 {
            return p
        }
        let envURL = dir.appendingPathComponent(".env")
        if let text = try? String(contentsOf: envURL, encoding: .utf8) {
            for rawLine in text.components(separatedBy: .newlines) {
                let line = rawLine.trimmingCharacters(in: .whitespaces)
                if line.isEmpty || line.hasPrefix("#") { continue }
                guard let eq = line.firstIndex(of: "=") else { continue }
                let key = String(line[..<eq]).trimmingCharacters(in: .whitespaces)
                let val = String(line[line.index(after: eq)...])
                    .trimmingCharacters(in: .whitespaces)
                    .trimmingCharacters(in: CharacterSet(charactersIn: "\"'"))
                if key == "NOFX_DESKTOP_PORT", let p = Int(val), p > 0, p <= 65535 {
                    return p
                }
            }
        }
        return 18080
    }

    private func buildChildEnvironment(port: Int) -> [String: String] {
        var env = ProcessInfo.processInfo.environment
        env["API_SERVER_HOST"] = "127.0.0.1"
        env["API_SERVER_PORT"] = "\(port)"
        env["NOFX_BACKEND_PORT"] = "\(port)"
        env["NOFX_DESKTOP_MANAGED"] = "1"

        let extraPaths = ["/opt/homebrew/bin", "/usr/local/bin", "/usr/bin", "/bin", "/usr/sbin", "/sbin"]
        let currentPath = env["PATH"] ?? ""
        var parts = currentPath.split(separator: ":").map(String.init)
        for p in extraPaths where !parts.contains(p) {
            parts.append(p)
        }
        env["PATH"] = parts.joined(separator: ":")

        // Inherit macOS system proxy when launched from Finder without shell proxy vars.
        if env["HTTP_PROXY"] == nil && env["http_proxy"] == nil &&
            env["HTTPS_PROXY"] == nil && env["https_proxy"] == nil,
           let settings = CFNetworkCopySystemProxySettings()?.takeRetainedValue() as? [String: Any] {
            if let enabled = settings[kCFNetworkProxiesHTTPEnable as String] as? Int, enabled == 1,
               let host = settings[kCFNetworkProxiesHTTPProxy as String] as? String,
               let port = settings[kCFNetworkProxiesHTTPPort as String] as? Int {
                let proxy = "http://\(host):\(port)"
                env["HTTP_PROXY"] = proxy
                env["http_proxy"] = proxy
            }
            if let enabled = settings[kCFNetworkProxiesHTTPSEnable as String] as? Int, enabled == 1,
               let host = settings[kCFNetworkProxiesHTTPSProxy as String] as? String,
               let port = settings[kCFNetworkProxiesHTTPSPort as String] as? Int {
                let proxy = "http://\(host):\(port)"
                env["HTTPS_PROXY"] = proxy
                env["https_proxy"] = proxy
            }
            if let enabled = settings[kCFNetworkProxiesSOCKSEnable as String] as? Int, enabled == 1,
               let host = settings[kCFNetworkProxiesSOCKSProxy as String] as? String,
               let port = settings[kCFNetworkProxiesSOCKSPort as String] as? Int {
                let proxy = "socks5://\(host):\(port)"
                env["ALL_PROXY"] = proxy
                env["all_proxy"] = proxy
            }
        }
        return env
    }

    private func writeDesktopStateFiles(pid: Int32, port: Int) {
        try? "\(pid)\n".write(to: desktopPIDURL, atomically: true, encoding: .utf8)
        try? "\(port)\n".write(to: desktopPortURL, atomically: true, encoding: .utf8)
    }

    private func readDesktopState() -> (pid: Int32, port: Int)? {
        guard let pidText = try? String(contentsOf: desktopPIDURL, encoding: .utf8).trimmingCharacters(in: .whitespacesAndNewlines),
              let portText = try? String(contentsOf: desktopPortURL, encoding: .utf8).trimmingCharacters(in: .whitespacesAndNewlines),
              let pid = Int32(pidText), pid > 0,
              let port = Int(portText), port > 0, port <= 65535 else {
            return nil
        }
        return (pid, port)
    }

    private func removeDesktopStateFiles() {
        try? FileManager.default.removeItem(at: desktopPIDURL)
        try? FileManager.default.removeItem(at: desktopPortURL)
    }

    private func showFatalAlert(title: String, message: String) {
        let alert = NSAlert()
        alert.messageText = title
        alert.informativeText = message
        alert.alertStyle = .critical
        alert.runModal()
    }

    private func htmlEscape(_ s: String) -> String {
        s.replacingOccurrences(of: "&", with: "&amp;")
            .replacingOccurrences(of: "<", with: "&lt;")
            .replacingOccurrences(of: ">", with: "&gt;")
            .replacingOccurrences(of: "\"", with: "&quot;")
    }
}

let app = NSApplication.shared
app.setActivationPolicy(.regular)
let delegate = AppDelegate()
app.delegate = delegate
app.run()
