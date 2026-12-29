using System;
using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.Net;
using System.Net.Http;
using System.Net.Security;
using System.Security.Cryptography;
using System.Security.Cryptography.X509Certificates;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using Microsoft.Win32;

internal static partial class DiceFrameLauncher
{
    private const string DefaultPort = "18000";
    private const int ReadyTimeoutSeconds = 60;
    private const int ProbationDefaultSeconds = 90;
    private const int ProbationMinSeconds = 10;
    private const int ProbationMaxSeconds = 600;
    private const int ProbationFailureGraceSeconds = 20;
    // WER per-app 配置按 exe 名匹配；bundled interpreter 也叫 python.exe，
    // 因此只在 DiceFrame 生命周期内临时写入，退出时必须恢复用户原值。
    private const string LocalDumpsPythonKey =
        @"Software\Microsoft\Windows\Windows Error Reporting\LocalDumps\python.exe";
    private const int MaxCrashDumps = 3;
    // 异常退出后等待 WER 写 dump 的窗口（秒）：过短会丢掉本来能拿到的 dump。
    private const int CrashDumpWaitSeconds = 8;
    // 启动器提升用的同目录临时文件前缀，与 launcher_promotion.py 一致。
    private const string LauncherTempPrefix = ".DiceFrame.exe.";
    private static Process serverProcess;
    private static bool shuttingDown;
    // 异常退出取证：记录当前 server 的启动信息；主动停止（更新/关机）不报 crash。
    private static DateTime serverStartedAtUtc = DateTime.MinValue;
    private static int serverPid;
    private static bool suppressCrashReport;
    // 临时 WER 配置快照：finally 与 ProcessExit 都可能触发恢复，只恢复一次。
    private static CrashDumpRegistrySnapshot crashDumpSnapshot;
    // 本机 DiceFrame endpoint 解析结果：数据目录 + 端口 → scheme 与自签指纹。
    private static string launcherDataDir = "";
    private static string launcherPort = DefaultPort;
    // 证书校验一律按 data/certs/self-signed/fingerprint.txt 的当前内容判定，
    // 只对 Launcher → 本机 DiceFrame 生效；绝不做全局校验关闭。
    private static HttpClient localHttpClient;

    [STAThread]
    private static int Main(string[] args)
    {
        try
        {
            Console.Title = "DiceFrame";
        }
        catch (IOException)
        {
            // 没有控制台（被其它程序以无窗口方式拉起）时设置标题会抛异常。
        }
        foreach (string arg in args)
        {
            if (string.Equals(arg, "--browser", StringComparison.OrdinalIgnoreCase))
            {
                preferBrowser = true;
            }
        }
        pendingOpenInvite = ParsePendingInviteArg(args);
        RegisterCustomUriScheme();

        string installRoot = AppDomain.CurrentDomain.BaseDirectory.TrimEnd(
            Path.DirectorySeparatorChar,
            Path.AltDirectorySeparatorChar
        );
        string dataDir = Path.Combine(installRoot, "data");
        string logsDir = Path.Combine(installRoot, "logs");
        string updaterDir = Path.Combine(dataDir, "_updater");
        string restartSignal = Path.Combine(updaterDir, "restart_signal.json");
        string currentPointer = Path.Combine(updaterDir, "current.json");

        Directory.CreateDirectory(dataDir);
        Directory.CreateDirectory(logsDir);
        Directory.CreateDirectory(updaterDir);
        TryDelete(Path.Combine(installRoot, "DiceFrame.exe.old"));
        // 启动器提升被强行中断（断电、结束进程）时可能留下的同目录临时文件。
        try
        {
            foreach (string leftover in Directory.GetFiles(installRoot, LauncherTempPrefix + "*.tmp"))
            {
                TryDelete(leftover);
            }
        }
        catch
        {
        }

        string port = ResolvePort(Path.Combine(dataDir, "config.json"));
        launcherDataDir = dataDir;
        launcherLogsDir = logsDir;
        launcherPort = port;
        InitLocalHttpClient();
        // 接管端口上已有的后端前要靠这把密钥做实例握手（见 BackendLink.cs）。
        EnsureInstanceKey(dataDir);
        string url = ResolveServerEndpoint().Url;
        string activeDir = ResolveActiveDirectory(installRoot, currentPointer);
        // 必须在 MigrateLegacyPortablePayload 之前：否则覆盖进根目录的新版本会被当成旧布局删掉。
        bool adoptedOverwrite = AdoptOverwrittenPayload(
            installRoot,
            updaterDir,
            currentPointer,
            restartSignal,
            activeDir
        );
        MigrateLegacyPortablePayload(
            installRoot,
            currentPointer,
            restartSignal,
            activeDir
        );

        Console.WriteLine("========================================");
        Console.WriteLine("  DiceFrame Portable");
        Console.WriteLine("  " + url);
        Console.WriteLine("========================================");
        Console.WriteLine();

        AppDomain.CurrentDomain.ProcessExit += delegate
        {
            // 进程退出兜底：即使走不到 Main 的 finally，也尽量恢复用户 WER 配置。
            StopServer();
            TryRestoreCrashDumpCapture();
        };
        Console.CancelKeyPress += delegate(object sender, ConsoleCancelEventArgs eventArgs)
        {
            eventArgs.Cancel = true;
            shuttingDown = true;
            StopServer();
            // 不调用 Environment.Exit：那会跳过 Main 的 finally，导致临时
            // WER 配置残留；这里让主循环自然结束并由 finally 恢复。
        };

        try
        {
#if LAUNCHER_TESTING
            // 生命周期集成测试的构建（tests/test_launcher_lifecycle.py）：不改用户注册表。
            crashDumpSnapshot = null;
#else
            // 崩溃取证失败绝不能阻止 DiceFrame 启动（内部只打印提示）。
            crashDumpSnapshot = EnableCrashDumpCapture(logsDir);
#endif
            return RunPortable(
                installRoot,
                dataDir,
                logsDir,
                updaterDir,
                restartSignal,
                currentPointer,
                url,
                activeDir,
                adoptedOverwrite
            );
        }
        finally
        {
            // 正常关闭、python crash、更新重启、启动失败都必须恢复用户原配置。
            TryRestoreCrashDumpCapture();
        }
    }

    private static void TryRestoreCrashDumpCapture()
    {
        CrashDumpRegistrySnapshot snapshot = Interlocked.Exchange(
            ref crashDumpSnapshot,
            null
        );
        RestoreCrashDumpCapture(snapshot);
    }

    private static int RunPortable(
        string installRoot,
        string dataDir,
        string logsDir,
        string updaterDir,
        string restartSignal,
        string currentPointer,
        string url,
        string activeDir,
        bool switchToAdoptedPayload
    )
    {
        bool browserOpened = false;
        if (!preferBrowser)
        {
            // 先把应用窗口开起来显示「正在启动」，服务就绪后再加载页面；窗口一开就与控制台
            // 脱离，控制台窗口随之关闭。覆盖升级时用候选版本带的 WebView2 程序集。
            string uiPayloadDir = switchToAdoptedPayload
                ? AdoptedCandidateDirectory(restartSignal)
                : activeDir;
            if (StartAppWindow(uiPayloadDir))
            {
                DetachConsole(logsDir);
            }
        }
        // 端口上可能已经有服务：上次切换 HTTPS 时服务端 execv 换了 PID、用户重复双击、
        // 或上一个启动器被强制结束时留下的孤儿后端。只有经实例握手证明属于本安装的后端
        // 才接管；另一份安装、旧版本、别的程序占着端口时按端口冲突报告——不 spawn 一个
        // 必然 10048 的后端，也不打开对方的页面、不把本安装的访问密码注入过去。
        ServerIdentity running;
        if (PortHeldByUnverifiedServer(url, out running))
        {
            return Fail(PortConflictMessage());
        }
        if (running != null)
        {
            BindVerifiedProcess(running, ServerOwnership.Attached);
            url = running.Url;
            Console.WriteLine(
                "DiceFrame is already running at " + url + " (pid "
                    + running.Pid.ToString(CultureInfo.InvariantCulture) + ")；本次启动接管该实例。"
            );
        }

        if (switchToAdoptedPayload)
        {
            // 覆盖升级：新版本已搬进 versions/，直接按更新流程切过去（失败回滚到覆盖前的
            // 版本），不先把旧版本启动起来再切。候选通过健康检查就打开界面，观察期照常进行。
            // 接管了本安装的旧实例时，HandleUpdate 会先请它优雅退出。
            activeDir = HandleUpdate(
                installRoot,
                dataDir,
                updaterDir,
                currentPointer,
                restartSignal,
                activeDir,
                url,
                delegate(ServerIdentity candidate, string candidateDir)
                {
                    OpenUi(candidate, candidateDir);
                    browserOpened = true;
                }
            );
            url = currentIdentity != null ? currentIdentity.Url : ResolveServerEndpoint().Url;
        }
        if (shuttingDown)
        {
            // 启动过程中关掉了应用窗口。
            return 0;
        }

        if (serverOwnership == ServerOwnership.None)
        {
            try
            {
                BindStartedServer(StartServer(installRoot, activeDir, dataDir));
            }
            catch (Exception ex)
            {
                return Fail("DiceFrame failed to start: " + ex.Message);
            }
            ServerIdentity ready = WaitForOwnedServer(
                serverProcess,
                url,
                TimeSpan.FromSeconds(ReadyTimeoutSeconds)
            );
            if (ready != null)
            {
                BindIdentity(ready);
                url = ready.Url;
            }
            else if (shuttingDown)
            {
                return 0;
            }
            else if (ServerHasExited())
            {
                // 启动阶段就退出：可能是自重启（例如启动时应用了新的连接配置），也可能是
                // python.exe native crash——后者不是用户主动关闭，也不属于更新切换，要留取证。
                bool announced;
                if (!FollowServerRestart(url, out announced))
                {
                    return ReportServerExit(logsDir, activeDir, announced);
                }
                url = currentIdentity.Url;
            }
            else
            {
                Console.WriteLine("DiceFrame is still starting. Open this address manually:");
                Console.WriteLine(url);
                Console.WriteLine();
            }
        }

        if (currentIdentity != null && !browserOpened)
        {
            OpenUi(currentIdentity, activeDir);
            browserOpened = true;
        }
        if (currentIdentity != null)
        {
            Console.WriteLine(
                serverOwnership == ServerOwnership.Owned
                    ? "DiceFrame is running. Close this window to stop it."
                    : "Closing this window leaves the attached DiceFrame running."
            );
            Console.WriteLine();
        }

        DateTime nextReadyCheck = DateTime.MinValue;
        while (!shuttingDown)
        {
            if (File.Exists(restartSignal))
            {
                activeDir = HandleUpdate(
                    installRoot,
                    dataDir,
                    updaterDir,
                    currentPointer,
                    restartSignal,
                    activeDir,
                    url
                );
                if (currentIdentity != null)
                {
                    url = currentIdentity.Url;
                }
            }

            if (serverOwnership == ServerOwnership.None)
            {
                // 更新失败且回滚也没能启动服务。
                return Fail("DiceFrame is not running: the update and its rollback both failed.");
            }

            if (ServerHasExited())
            {
                // 运行中的自重启（切换/关闭 HTTPS、重签证书、设置里的「重启」）与启动阶段
                // 同一套判定：宣告过重启的接上接班进程，界面不关；其它退出照原样处理。
                bool announced;
                if (FollowServerRestart(url, out announced))
                {
                    url = currentIdentity.Url;
                    continue;
                }
                return ReportServerExit(logsDir, activeDir, announced);
            }

            if (currentIdentity == null && DateTime.UtcNow >= nextReadyCheck)
            {
                // 启动超过就绪等待时间仍在启动：就绪后补开界面，而不是一直停在启动画面。
                ServerIdentity ready = ProbeOwnedServer(serverProcess, url);
                if (ready != null)
                {
                    BindIdentity(ready);
                    url = ready.Url;
                    if (!browserOpened)
                    {
                        OpenUi(ready, activeDir);
                        browserOpened = true;
                    }
                }
                nextReadyCheck = DateTime.UtcNow.AddSeconds(2);
            }
            Thread.Sleep(500);
        }
        return 0;
    }

    private static string HandleUpdate(
        string installRoot,
        string dataDir,
        string updaterDir,
        string currentPointer,
        string restartSignal,
        string previousDir,
        string url,
        Action<ServerIdentity, string> candidateReady = null
    )
    {
        // 注意：这里不能提前 suppress——更新信号读取或候选校验失败时会 early
        // return，旧 server 继续正常运行，若提前置位会让后续真实 crash 不再取证。
        // 只有真正准备切换（StopServer 之前）才临时抑制。
        string signal;
        try
        {
            signal = File.ReadAllText(restartSignal, Encoding.UTF8);
        }
        catch (Exception ex)
        {
            WriteUpdateState(
                updaterDir,
                "failed",
                "",
                "无法读取更新重启信号：" + ex.Message
            );
            TryDelete(restartSignal);
            return previousDir;
        }

        string version = JsonString(signal, "expected_version");
        string candidateDir = JsonString(signal, "candidate_dir");
        string launcherPath = JsonString(signal, "launcher_path");
        string operation = JsonString(signal, "operation");
        if (!string.Equals(operation, "rollback", StringComparison.OrdinalIgnoreCase))
        {
            operation = "update";
        }
        int probationSeconds = JsonInt(signal, "probation_seconds", ProbationDefaultSeconds);
        probationSeconds = Math.Max(
            ProbationMinSeconds,
            Math.Min(probationSeconds, ProbationMaxSeconds)
        );

        string validationError = ValidateCandidate(
            installRoot,
            candidateDir,
            launcherPath,
            version
        );
        if (validationError != null)
        {
            WriteUpdateState(updaterDir, "failed", version, validationError, operation);
            TryDelete(restartSignal);
            return previousDir;
        }

        Console.WriteLine("Applying DiceFrame " + version + "...");
        // 走到这里才真正开始主动切换：停止旧后端与候选/回滚进程的退出由更新
        // 状态记录，不写 last-crash.json；候选 StartServer 会重新打开取证。
        suppressCrashReport = true;
        bool oldServerRunning;
        string stopError = StopServerForSwitch(out oldServerRunning);
        if (stopError != null && oldServerRunning)
        {
            // 旧后端还在服务：绝不启动候选去和它抢端口。保持现状，请用户手动退出后重试。
            suppressCrashReport = false;
            WriteUpdateState(
                updaterDir,
                "failed",
                version,
                "无法停止正在运行的 DiceFrame（" + stopError + "），本次更新没有应用。"
                    + "请关闭所有 DiceFrame 窗口和后台进程后重新执行更新。",
                operation
            );
            TryDelete(restartSignal);
            Console.WriteLine("Update not applied: " + stopError);
            return previousDir;
        }

        Process candidateProcess = null;
        ServerIdentity candidateIdentity = null;
        string failure = "";
        if (stopError != null)
        {
            // 旧后端已经停了，但端口被别的程序占着：候选必然起不来，直接走回滚。
            failure = "旧版本已停止但" + stopError;
        }
        else
        {
            try
            {
                candidateProcess = StartServer(installRoot, candidateDir, dataDir);
                BindStartedServer(candidateProcess);
                // 数据目录是共享的：候选版本启动后重新解析 scheme（HTTP/HTTPS）。
                url = ResolveServerEndpoint().Url;
                candidateIdentity = WaitForVersion(
                    candidateProcess,
                    url,
                    version,
                    TimeSpan.FromSeconds(ReadyTimeoutSeconds)
                );
                if (candidateIdentity == null)
                {
                    failure = candidateProcess.HasExited
                        ? "候选版本在健康检查前退出"
                        : "候选版本健康检查超时或版本不匹配";
                }
                else
                {
                    BindIdentity(candidateIdentity);
                    url = candidateIdentity.Url;
                    if (candidateReady != null)
                    {
                        candidateReady(candidateIdentity, candidateDir);
                    }
                    if (!PassesProbation(
                        candidateProcess,
                        url,
                        version,
                        probationSeconds
                    ))
                    {
                        failure = "候选版本在观察期内退出或失去响应";
                    }
                }
            }
            catch (Exception ex)
            {
                failure = "候选版本启动失败：" + ex.Message;
            }
        }

        if (string.IsNullOrEmpty(failure))
        {
            string relativeDir = RelativeVersionDirectory(installRoot, candidateDir);
            string versionsDir = Path.Combine(installRoot, "versions");
            string previousRelativeDir = IsUnder(previousDir, versionsDir)
                ? RelativeVersionDirectory(installRoot, previousDir)
                : "";
            AtomicWriteText(
                currentPointer,
                "{\n"
                    + "  \"schema\": 1,\n"
                    + "  \"version\": \"" + JsonEscape(version) + "\",\n"
                    + "  \"relative_dir\": \"" + JsonEscape(relativeDir) + "\",\n"
                    + "  \"previous_relative_dir\": \""
                    + JsonEscape(previousRelativeDir)
                    + "\"\n"
                    + "}\n"
            );
            PromoteLauncher(installRoot, launcherPath);
            PruneOldVersions(installRoot, candidateDir, previousDir);
            WriteUpdateState(updaterDir, "done", version, "", operation);
            TryDelete(restartSignal);
            Console.WriteLine("Update to " + version + " succeeded.");
            return candidateDir;
        }

        Console.WriteLine("Update failed; rolling back: " + failure);
        StopProcess(candidateProcess);
        ClearServerBinding();
        try
        {
            if (!WaitForPortRelease(TimeSpan.FromSeconds(PortReleaseTimeoutSeconds)))
            {
                throw new IOException("端口 " + launcherPort + " 仍被占用");
            }
            BindStartedServer(StartServer(installRoot, previousDir, dataDir));
            url = ResolveServerEndpoint().Url;
            ServerIdentity restored = WaitForOwnedServer(
                serverProcess,
                url,
                TimeSpan.FromSeconds(ReadyTimeoutSeconds)
            );
            if (restored == null)
            {
                WriteUpdateState(
                    updaterDir,
                    "failed",
                    version,
                    failure + "；回滚版本也未能恢复服务",
                    operation
                );
            }
            else
            {
                BindIdentity(restored);
                WriteUpdateState(updaterDir, "rolled-back", version, failure, operation);
                Console.WriteLine("Rollback succeeded.");
            }
        }
        catch (Exception ex)
        {
            ClearServerBinding();
            WriteUpdateState(
                updaterDir,
                "failed",
                version,
                failure + "；回滚启动失败：" + ex.Message,
                operation
            );
        }
        TryDelete(restartSignal);
        return previousDir;
    }

    private static Process StartServer(
        string installRoot,
        string activeDir,
        string dataDir
    )
    {
        string python = Path.Combine(activeDir, "python", "python.exe");
        string serverScript = Path.Combine(activeDir, "app", "web_server.py");
        if (!File.Exists(python))
        {
            throw new FileNotFoundException("Cannot find bundled Python", python);
        }
        if (!File.Exists(serverScript))
        {
            throw new FileNotFoundException("Cannot find DiceFrame server", serverScript);
        }

        // 必须在首次访问 ProcessStartInfo.EnvironmentVariables 之前完成：
        // 原始环境块里的大小写重复键会让 .NET Framework 在这里直接抛异常。
        NormalizeProcessEnvironment();
        ProcessStartInfo info = new ProcessStartInfo();
        info.FileName = python;
        info.Arguments = Quote(serverScript);
        info.WorkingDirectory = installRoot;
        info.UseShellExecute = false;
        // 启动器已与控制台脱离（应用窗口模式）时，python.exe 不能再自己弹一个控制台窗口；
        // 它的日志照常写进 logs/。
        info.CreateNoWindow = consoleDetached;
        info.EnvironmentVariables["TRPG_DATA_DIR"] = dataDir;
        info.EnvironmentVariables["TRPG_INSTALL_ROOT"] = installRoot;
        info.EnvironmentVariables["TRPG_ACTIVE_VERSION_DIR"] = activeDir;
        Process started = Process.Start(info);
        // 异常退出取证的基准：本次 server 的启动时间与 pid。
        serverStartedAtUtc = DateTime.UtcNow;
        serverPid = started == null ? 0 : started.Id;
        suppressCrashReport = false;
        return started;
    }

    private static string ResolveActiveDirectory(
        string installRoot,
        string currentPointer
    )
    {
        try
        {
            if (File.Exists(currentPointer))
            {
                string json = File.ReadAllText(currentPointer, Encoding.UTF8);
                string current = ResolveVersionDirectory(
                    installRoot,
                    JsonString(json, "relative_dir")
                );
                if (!string.IsNullOrEmpty(current))
                {
                    return current;
                }

                string previous = ResolveVersionDirectory(
                    installRoot,
                    JsonString(json, "previous_relative_dir")
                );
                if (!string.IsNullOrEmpty(previous))
                {
                    Console.WriteLine(
                        "Current version is unavailable; using the previous version."
                    );
                    return previous;
                }
            }
        }
        catch
        {
        }
        return installRoot;
    }

    private static string ResolveVersionDirectory(
        string installRoot,
        string relativeDir
    )
    {
        try
        {
            if (string.IsNullOrEmpty(relativeDir) || Path.IsPathRooted(relativeDir))
            {
                return null;
            }
            string candidate = Path.GetFullPath(Path.Combine(installRoot, relativeDir));
            if (
                IsUnder(candidate, Path.Combine(installRoot, "versions"))
                && HasPortablePayload(candidate)
            )
            {
                return candidate;
            }
        }
        catch
        {
        }
        return null;
    }

    private static bool HasPortablePayload(string directory)
    {
        return File.Exists(Path.Combine(directory, "python", "python.exe"))
            && File.Exists(Path.Combine(directory, "app", "web_server.py"));
    }

    private static void MigrateLegacyPortablePayload(
        string installRoot,
        string currentPointer,
        string restartSignal,
        string activeDir
    )
    {
        try
        {
            if (
                !HasPortablePayload(installRoot)
                || !File.Exists(currentPointer)
                || File.Exists(restartSignal)
            )
            {
                return;
            }

            string pointerJson = File.ReadAllText(currentPointer, Encoding.UTF8);
            string currentRelative = JsonString(pointerJson, "relative_dir");
            string current = ResolveVersionDirectory(installRoot, currentRelative);
            if (
                string.IsNullOrEmpty(current)
                || !string.Equals(
                    Path.GetFullPath(activeDir),
                    Path.GetFullPath(current),
                    StringComparison.OrdinalIgnoreCase
                )
            )
            {
                return;
            }

            string previousRelative = JsonString(
                pointerJson,
                "previous_relative_dir"
            );
            string previous = ResolveVersionDirectory(
                installRoot,
                previousRelative
            );
            if (!string.IsNullOrEmpty(previous))
            {
                if (string.Equals(
                    previous,
                    current,
                    StringComparison.OrdinalIgnoreCase
                ))
                {
                    return;
                }
                DeleteLegacyPayload(Path.Combine(installRoot, "app"));
                DeleteLegacyPayload(Path.Combine(installRoot, "python"));
                return;
            }
            if (!string.IsNullOrEmpty(previousRelative))
            {
                return;
            }

            string updaterState = Path.Combine(
                Path.GetDirectoryName(currentPointer),
                "state.json"
            );
            if (!File.Exists(updaterState))
            {
                return;
            }
            string stateJson = File.ReadAllText(updaterState, Encoding.UTF8);
            string version = JsonString(pointerJson, "version");
            if (
                !string.Equals(
                    JsonString(stateJson, "state"),
                    "done",
                    StringComparison.OrdinalIgnoreCase
                )
                || string.IsNullOrEmpty(version)
                || !string.Equals(
                    JsonString(stateJson, "version"),
                    version,
                    StringComparison.OrdinalIgnoreCase
                )
            )
            {
                return;
            }

            string versionsDir = Path.Combine(installRoot, "versions");
            string inferredPrevious = null;
            foreach (string directory in Directory.GetDirectories(versionsDir))
            {
                string candidate = Path.GetFullPath(directory);
                if (
                    string.Equals(
                        candidate,
                        current,
                        StringComparison.OrdinalIgnoreCase
                    )
                    || !HasPortablePayload(candidate)
                )
                {
                    continue;
                }
                if (!string.IsNullOrEmpty(inferredPrevious))
                {
                    return;
                }
                inferredPrevious = candidate;
            }
            if (string.IsNullOrEmpty(inferredPrevious))
            {
                return;
            }

            AtomicWriteText(
                currentPointer,
                "{\n"
                    + "  \"schema\": 1,\n"
                    + "  \"version\": \"" + JsonEscape(version) + "\",\n"
                    + "  \"relative_dir\": \""
                    + JsonEscape(currentRelative)
                    + "\",\n"
                    + "  \"previous_relative_dir\": \""
                    + JsonEscape(
                        RelativeVersionDirectory(
                            installRoot,
                            inferredPrevious
                        )
                    )
                    + "\"\n"
                    + "}\n"
            );
            DeleteLegacyPayload(Path.Combine(installRoot, "app"));
            DeleteLegacyPayload(Path.Combine(installRoot, "python"));
            Console.WriteLine(
                "Migrated the legacy portable layout to two version slots."
            );
        }
        catch (Exception ex)
        {
            Console.WriteLine(
                "Could not migrate the legacy portable layout: " + ex.Message
            );
        }
    }

    private static string ValidateCandidate(
        string installRoot,
        string candidateDir,
        string launcherPath,
        string version
    )
    {
        if (string.IsNullOrEmpty(version))
        {
            return "重启信号缺少目标版本";
        }
        if (
            string.IsNullOrEmpty(candidateDir)
            || !IsUnder(candidateDir, Path.Combine(installRoot, "versions"))
        )
        {
            return "候选版本目录无效";
        }
        if (
            !File.Exists(Path.Combine(candidateDir, "python", "python.exe"))
            || !File.Exists(Path.Combine(candidateDir, "app", "web_server.py"))
        )
        {
            return "候选版本文件不完整";
        }
        if (
            string.IsNullOrEmpty(launcherPath)
            || !IsUnder(launcherPath, Path.Combine(installRoot, "data", "_updater"))
            || !File.Exists(launcherPath)
        )
        {
            return "候选启动器无效";
        }
        return null;
    }

    private static bool PassesProbation(
        Process process,
        string url,
        string version,
        int seconds
    )
    {
        DateTime deadline = DateTime.UtcNow.AddSeconds(seconds);
        DateTime nextHealthCheck = DateTime.MinValue;
        DateTime failureStarted = DateTime.MinValue;
        TimeSpan failureGrace = TimeSpan.FromSeconds(ProbationFailureGraceSeconds);
        while (DateTime.UtcNow < deadline)
        {
            if (process == null || process.HasExited)
            {
                return false;
            }
            if (DateTime.UtcNow >= nextHealthCheck)
            {
                if (IsHealthyVersion(url, version, process))
                {
                    failureStarted = DateTime.MinValue;
                }
                else
                {
                    if (failureStarted == DateTime.MinValue)
                    {
                        failureStarted = DateTime.UtcNow;
                    }
                    else if (DateTime.UtcNow - failureStarted >= failureGrace)
                    {
                        return false;
                    }
                }
                nextHealthCheck = DateTime.UtcNow.AddSeconds(2);
            }
            Thread.Sleep(500);
        }
        return true;
    }

    private static ServerIdentity WaitForVersion(
        Process process,
        string url,
        string expectedVersion,
        TimeSpan timeout
    )
    {
        DateTime deadline = DateTime.UtcNow.Add(timeout);
        while (DateTime.UtcNow < deadline)
        {
            if (process == null || process.HasExited)
            {
                return null;
            }
            ServerIdentity ready = ProbeOwnedServer(process, url);
            if (ready != null && ready.Version == expectedVersion)
            {
                return ready;
            }
            Thread.Sleep(500);
        }
        return null;
    }

    // 健康检查必须落在本启动器启动的这个候选进程上：同一端口上若是别的实例在应答，
    // 版本号碰巧一致也不能当成候选健康。
    private static bool IsHealthyVersion(string baseUrl, string expectedVersion, Process process)
    {
        ServerIdentity health = ProbeHealth(baseUrl);
        return health != null
            && process != null
            && health.Pid == process.Id
            && health.Version == expectedVersion;
    }

    private static string HttpGet(string url)
    {
        using (
            HttpResponseMessage response = localHttpClient
                .GetAsync(url)
                .GetAwaiter()
                .GetResult()
        )
        using (
            StreamReader reader = new StreamReader(
                response.Content.ReadAsStreamAsync().GetAwaiter().GetResult(),
                Encoding.UTF8
            )
        )
        {
            string body = reader.ReadToEnd();
            if ((int)response.StatusCode < 200 || (int)response.StatusCode >= 300)
            {
                throw new WebException("HTTP " + (int)response.StatusCode);
            }
            return body;
        }
    }

    // ---- 本机 endpoint 与证书验证 ----

    private sealed class ServerEndpoint
    {
        public string Url;
        public string Fingerprint;
    }

    /// <summary>
    /// 统一解析本机 DiceFrame endpoint：HTTP 保持旧行为；本地 HTTPS 按指纹文件固定。
    /// 启动就绪、更新健康检查、打开界面都以这里为首选地址，不各自拼接 scheme。
    /// </summary>
    private static ServerEndpoint ResolveServerEndpoint()
    {
        string fingerprint = ReadRecordedFingerprint();
        // 指纹文件缺失（例如服务端回退 HTTP、或配置尚未写入）时保持 http：
        // 宁可健康检查失败，也不做未验证的 HTTPS 信任。
        string url =
            fingerprint.Length > 0
                ? "https://127.0.0.1:" + launcherPort
                : "http://127.0.0.1:" + launcherPort;
        return new ServerEndpoint { Url = url, Fingerprint = fingerprint };
    }

    private static void InitLocalHttpClient()
    {
        // csc 直接生成的 exe 没有目标框架 app.config；在本机 .NET Framework 上
        // ServicePointManager 仍可能默认只有 Ssl3/Tls，而后端最低接受 TLS 1.2。
        // 必须在首次本机 HTTPS 请求前显式启用 TLS 1.2，否则证书回调还没执行，
        // 握手就已经被服务端关闭，窗口会一直停在 Starting。
        ServicePointManager.SecurityProtocol = SecurityProtocolType.Tls12;
        WebRequestHandler handler = new WebRequestHandler();
        // 只影响本机 DiceFrame 请求的 handler；更新、GitHub 等其它流量不走它。
        handler.ServerCertificateValidationCallback = delegate(
            object sender,
            X509Certificate certificate,
            X509Chain chain,
            SslPolicyErrors errors
        )
        {
            return ValidateLocalCertificate(certificate, errors);
        };
        handler.CachePolicy = new System.Net.Cache.RequestCachePolicy(
            System.Net.Cache.RequestCacheLevel.NoCacheNoStore
        );
        localHttpClient = new HttpClient(handler);
        localHttpClient.Timeout = TimeSpan.FromSeconds(2);
    }

    // 读取本地记录的自签指纹。每次按当前磁盘记录判定，而不是缓存启动时的结果：
    // 用户可以在运行中开启/重签 HTTPS，服务端 os.execv 原地重启后启动器并不会重新
    // 解析 endpoint；若沿用启动时的空指纹，应用窗口会被证书错误挡住。
    // 仍然只信任本地记录（fail-closed）：读不到、或模式不是 self_signed，一律返回空。
    private static string ReadRecordedFingerprint()
    {
        try
        {
            string configPath = Path.Combine(launcherDataDir, "config.json");
            if (!File.Exists(configPath))
            {
                return "";
            }
            if (!Regex.IsMatch(File.ReadAllText(configPath), "\"tls_mode\"\\s*:\\s*\"self_signed\""))
            {
                return "";
            }
            string fingerprintPath = Path.Combine(
                launcherDataDir,
                "certs",
                "self-signed",
                "fingerprint.txt"
            );
            if (!File.Exists(fingerprintPath))
            {
                return "";
            }
            return File.ReadAllText(fingerprintPath).Trim();
        }
        catch
        {
            return "";
        }
    }

    private static bool ValidateLocalCertificate(
        X509Certificate certificate,
        SslPolicyErrors errors
    )
    {
        if (errors == SslPolicyErrors.None)
        {
            // 系统信任链验证通过（未来的 Let's Encrypt 证书走这里）。
            return true;
        }
        if (certificate == null)
        {
            return false;
        }
        // 自签证书：只有指纹与本地记录完全一致时才信任。
        string expected = ReadRecordedFingerprint();
        if (expected.Length == 0)
        {
            return false;
        }
        string normalized = expected.Replace(":", "").Replace("-", "").ToUpperInvariant();
        byte[] raw;
        try
        {
            raw = certificate.GetRawCertData();
        }
        catch
        {
            return false;
        }
        return Sha256Hex(raw) == normalized;
    }

    private static string Sha256Hex(byte[] data)
    {
        using (SHA256 sha = SHA256.Create())
        {
            byte[] hash = sha.ComputeHash(data);
            StringBuilder builder = new StringBuilder(hash.Length * 2);
            foreach (byte value in hash)
            {
                builder.Append(value.ToString("X2"));
            }
            return builder.ToString();
        }
    }

    private static void PromoteLauncher(string installRoot, string stagedLauncher)
    {
        // 与 launcher_promotion.py 同一顺序：先把新 exe 完整复制到同目录临时文件并核对哈希
        // （慢、可能失败，但不碰原 exe），之后只剩两次同卷 rename。任何一步失败都按原 exe
        // 的哈希核对现场、必要时用备份恢复，绝不把 DiceFrame.exe 留成残缺文件。
        string launcher = Path.Combine(installRoot, "DiceFrame.exe");
        string oldLauncher = launcher + ".old";
        string temporary = Path.Combine(
            installRoot,
            LauncherTempPrefix + Process.GetCurrentProcess().Id.ToString(CultureInfo.InvariantCulture) + ".tmp"
        );
        string originalHash = null;
        try
        {
            string stagedHash = FileSha256(stagedLauncher);
            if (File.Exists(launcher))
            {
                originalHash = FileSha256(launcher);
                if (originalHash == stagedHash)
                {
                    // 候选后端启动时已经提前提升过（launcher_promotion.py）。
                    TryDelete(stagedLauncher);
                    return;
                }
            }
            TryDelete(temporary);
            File.Copy(stagedLauncher, temporary, false);
            if (FileSha256(temporary) != stagedHash)
            {
                throw new IOException("copied launcher does not match the staged file");
            }
            TryDelete(oldLauncher);
            if (File.Exists(launcher))
            {
                File.Move(launcher, oldLauncher);
            }
            File.Move(temporary, launcher);
            TryDelete(stagedLauncher);
        }
        catch (Exception ex)
        {
            Console.WriteLine("Launcher replacement deferred: " + ex.Message);
            RestoreLauncher(launcher, oldLauncher, originalHash);
            TryDelete(temporary);
        }
    }

    private static void RestoreLauncher(string launcher, string oldLauncher, string originalHash)
    {
        try
        {
            if (originalHash == null)
            {
                return;
            }
            if (File.Exists(launcher) && FileSha256(launcher) == originalHash)
            {
                return;
            }
            if (!File.Exists(oldLauncher) || FileSha256(oldLauncher) != originalHash)
            {
                Console.WriteLine("Launcher replacement failed and no intact backup is left.");
                return;
            }
            if (File.Exists(launcher))
            {
                File.Delete(launcher);
            }
            File.Move(oldLauncher, launcher);
        }
        catch (Exception ex)
        {
            Console.WriteLine("Could not restore the previous launcher: " + ex.Message);
        }
    }

    private static string FileSha256(string path)
    {
        using (SHA256 sha = SHA256.Create())
        using (FileStream stream = File.OpenRead(path))
        {
            byte[] hash = sha.ComputeHash(stream);
            StringBuilder builder = new StringBuilder(hash.Length * 2);
            foreach (byte value in hash)
            {
                builder.Append(value.ToString("X2"));
            }
            return builder.ToString();
        }
    }

    private static void WriteUpdateState(
        string updaterDir,
        string state,
        string version,
        string error,
        string operation = "update"
    )
    {
        string json = "{\n"
            + "  \"state\": \"" + JsonEscape(state) + "\",\n"
            + "  \"version\": \"" + JsonEscape(version) + "\",\n"
            + "  \"operation\": \"" + JsonEscape(operation) + "\",\n"
            + "  \"error\": \"" + JsonEscape(error) + "\",\n"
            + "  \"restart_needed\": false,\n"
            + "  \"completed_at\": "
            + DateTimeOffset.UtcNow.ToUnixTimeSeconds().ToString(
                CultureInfo.InvariantCulture
            )
            + "\n}\n";
        AtomicWriteText(Path.Combine(updaterDir, "state.json"), json);
    }

    private static void AtomicWriteText(string path, string content)
    {
        string temp = path + ".tmp";
        string backup = path + ".bak";
        Directory.CreateDirectory(Path.GetDirectoryName(path));
        File.WriteAllText(temp, content, new UTF8Encoding(false));
        if (File.Exists(path))
        {
            TryDelete(backup);
            File.Replace(temp, path, backup, true);
            TryDelete(backup);
        }
        else
        {
            File.Move(temp, path);
        }
    }

    private static string JsonString(string json, string key)
    {
        Match match = Regex.Match(
            json ?? "",
            "\"" + Regex.Escape(key) + "\"\\s*:\\s*\"((?:\\\\.|[^\"])*)\""
        );
        return match.Success ? JsonUnescape(match.Groups[1].Value) : "";
    }

    private static int JsonInt(string json, string key, int fallback)
    {
        Match match = Regex.Match(
            json ?? "",
            "\"" + Regex.Escape(key) + "\"\\s*:\\s*(-?\\d+)"
        );
        int value;
        return match.Success && int.TryParse(match.Groups[1].Value, out value)
            ? value
            : fallback;
    }

    private static string JsonUnescape(string value)
    {
        StringBuilder output = new StringBuilder();
        for (int index = 0; index < value.Length; index++)
        {
            char current = value[index];
            if (current != '\\' || index + 1 >= value.Length)
            {
                output.Append(current);
                continue;
            }
            char escaped = value[++index];
            if (escaped == '"' || escaped == '\\' || escaped == '/')
            {
                output.Append(escaped);
            }
            else if (escaped == 'b')
            {
                output.Append('\b');
            }
            else if (escaped == 'f')
            {
                output.Append('\f');
            }
            else if (escaped == 'n')
            {
                output.Append('\n');
            }
            else if (escaped == 'r')
            {
                output.Append('\r');
            }
            else if (escaped == 't')
            {
                output.Append('\t');
            }
            else if (escaped == 'u' && index + 4 < value.Length)
            {
                string hex = value.Substring(index + 1, 4);
                int code;
                if (int.TryParse(
                    hex,
                    NumberStyles.HexNumber,
                    CultureInfo.InvariantCulture,
                    out code
                ))
                {
                    output.Append((char)code);
                    index += 4;
                }
            }
            else
            {
                output.Append(escaped);
            }
        }
        return output.ToString();
    }

    private static string JsonEscape(string value)
    {
        if (value == null)
        {
            return "";
        }
        StringBuilder output = new StringBuilder();
        foreach (char current in value)
        {
            switch (current)
            {
                case '"':
                    output.Append("\\\"");
                    break;
                case '\\':
                    output.Append("\\\\");
                    break;
                case '\n':
                    output.Append("\\n");
                    break;
                case '\r':
                    output.Append("\\r");
                    break;
                case '\t':
                    output.Append("\\t");
                    break;
                default:
                    if (current < 32)
                    {
                        output.Append("\\u");
                        output.Append(((int)current).ToString("x4"));
                    }
                    else
                    {
                        output.Append(current);
                    }
                    break;
            }
        }
        return output.ToString();
    }

    private static bool IsUnder(string path, string parent)
    {
        try
        {
            string fullPath = Path.GetFullPath(path).TrimEnd(
                Path.DirectorySeparatorChar,
                Path.AltDirectorySeparatorChar
            );
            string fullParent = Path.GetFullPath(parent).TrimEnd(
                Path.DirectorySeparatorChar,
                Path.AltDirectorySeparatorChar
            );
            return fullPath.StartsWith(
                fullParent + Path.DirectorySeparatorChar,
                StringComparison.OrdinalIgnoreCase
            );
        }
        catch
        {
            return false;
        }
    }

    private static void PruneOldVersions(
        string installRoot,
        string currentDir,
        string previousDir
    )
    {
        string versionsDir = Path.Combine(installRoot, "versions");
        try
        {
            if (!Directory.Exists(versionsDir))
            {
                return;
            }

            string current = Path.GetFullPath(currentDir);
            string previous = Path.GetFullPath(previousDir);
            foreach (string directory in Directory.GetDirectories(versionsDir))
            {
                string candidate = Path.GetFullPath(directory);
                bool keepCurrent = string.Equals(
                    candidate,
                    current,
                    StringComparison.OrdinalIgnoreCase
                );
                bool keepPrevious = IsUnder(previous, versionsDir)
                    && string.Equals(
                        candidate,
                        previous,
                        StringComparison.OrdinalIgnoreCase
                    );
                if (!keepCurrent && !keepPrevious && IsUnder(candidate, versionsDir))
                {
                    try
                    {
                        Directory.Delete(candidate, true);
                    }
                    catch (Exception ex)
                    {
                        Console.WriteLine(
                            "Could not remove old version "
                                + candidate
                                + ": "
                                + ex.Message
                        );
                    }
                }
            }

            bool hasVersionRollbackPair = IsUnder(current, versionsDir)
                && IsUnder(previous, versionsDir)
                && !string.Equals(
                    current,
                    previous,
                    StringComparison.OrdinalIgnoreCase
                )
                && HasPortablePayload(current)
                && HasPortablePayload(previous);
            if (hasVersionRollbackPair)
            {
                DeleteLegacyPayload(Path.Combine(installRoot, "app"));
                DeleteLegacyPayload(Path.Combine(installRoot, "python"));
            }
        }
        catch (Exception ex)
        {
            Console.WriteLine("Could not prune old versions: " + ex.Message);
        }
    }

    private static void DeleteLegacyPayload(string directory)
    {
        try
        {
            if (Directory.Exists(directory))
            {
                Directory.Delete(directory, true);
                Console.WriteLine("Removed legacy portable payload " + directory);
            }
        }
        catch (Exception ex)
        {
            Console.WriteLine(
                "Could not remove legacy portable payload "
                    + directory
                    + ": "
                    + ex.Message
            );
        }
    }

    private static string RelativeVersionDirectory(
        string installRoot,
        string candidateDir
    )
    {
        string root = Path.GetFullPath(installRoot).TrimEnd(
            Path.DirectorySeparatorChar,
            Path.AltDirectorySeparatorChar
        );
        string candidate = Path.GetFullPath(candidateDir);
        return candidate.Substring(root.Length).TrimStart(
            Path.DirectorySeparatorChar,
            Path.AltDirectorySeparatorChar
        );
    }

    private static void OpenBrowser(string url)
    {
#if LAUNCHER_TESTING
        // 生命周期集成测试的构建：只记录「打开了哪个地址」，不拉起真实浏览器。
        Console.WriteLine("[launcher-test] open-ui " + url);
#else
        try
        {
            ProcessStartInfo info = new ProcessStartInfo();
            info.FileName = url;
            info.UseShellExecute = true;
            Process.Start(info);
        }
        catch
        {
            Console.WriteLine("Open this address in your browser:");
            Console.WriteLine(url);
        }
#endif
    }

    private static void StopServer()
    {
        // 主动停止（退出、关窗口）不算异常退出，不产生 crash 记录。
        suppressCrashReport = true;
        // 接管的实例不是本启动器启动的：关窗口只退出启动器，不停它。
        if (serverOwnership == ServerOwnership.Owned)
        {
            StopProcess(serverProcess);
        }
    }

    private static void StopProcess(Process process)
    {
        try
        {
            if (process != null && !process.HasExited)
            {
                process.Kill();
                process.WaitForExit(3000);
            }
        }
        catch
        {
        }
    }

    private static void TryDelete(string path)
    {
        try
        {
            if (File.Exists(path))
            {
                File.Delete(path);
            }
        }
        catch
        {
        }
    }

    private static string ResolvePort(string configPath)
    {
        string envPort = Environment.GetEnvironmentVariable("TRPG_WEB_PORT");
        if (IsPort(envPort))
        {
            return envPort;
        }
        try
        {
            if (File.Exists(configPath))
            {
                string text = File.ReadAllText(configPath);
                Match match = Regex.Match(text, "\"web_port\"\\s*:\\s*(\\d+)");
                if (match.Success && IsPort(match.Groups[1].Value))
                {
                    return match.Groups[1].Value;
                }
            }
        }
        catch
        {
        }
        return DefaultPort;
    }

    private static bool IsPort(string value)
    {
        int port;
        return !string.IsNullOrWhiteSpace(value)
            && int.TryParse(value, out port)
            && port >= 1
            && port <= 65535;
    }

    private static string Quote(string value)
    {
        return "\"" + value.Replace("\"", "\\\"") + "\"";
    }

    private static int Fail(string message)
    {
        Console.WriteLine(message);
        Console.WriteLine();
        if (consoleDetached)
        {
            NotifyUser(message);
            return 1;
        }
        // 重定向（CI / 自动化 / 被其它程序拉起）时不能等待按键：Console.ReadKey
        // 在没有真实控制台时会抛 InvalidOperationException，把可读的失败变成崩溃。
        if (!Console.IsInputRedirected && !Console.IsOutputRedirected)
        {
            Console.WriteLine("Press any key to close.");
            Console.ReadKey(true);
        }
        return 1;
    }

    // ---- 崩溃取证（Windows Portable） ------------------------------------
    // 目标：python.exe native crash 时自动留下 MiniDump 与异常退出 metadata，
    // 用户只需把 logs 文件夹打包反馈。这里不尝试诊断崩溃原因本身。

    private sealed class CrashDumpRegistryValue
    {
        public bool Existed;
        public object Data;
        public RegistryValueKind Kind;
    }

    private sealed class CrashDumpRegistrySnapshot
    {
        public bool KeyExisted;
        public CrashDumpRegistryValue DumpFolder;
        public CrashDumpRegistryValue DumpType;
        public CrashDumpRegistryValue DumpCount;
    }

    private static CrashDumpRegistryValue CaptureRegistryValue(RegistryKey key, string name)
    {
        CrashDumpRegistryValue captured = new CrashDumpRegistryValue();
        object data = key.GetValue(name, null, RegistryValueOptions.DoNotExpandEnvironmentNames);
        if (data == null)
        {
            // 值不存在时 GetValueKind 会抛异常，因此只在实际存在时读取。
            captured.Existed = false;
            captured.Kind = RegistryValueKind.String;
            return captured;
        }
        captured.Existed = true;
        captured.Data = data;
        captured.Kind = key.GetValueKind(name);
        return captured;
    }

    /// <summary>
    /// 临时启用 WER LocalDumps（MiniDump，最多 3 个）并返回原值快照。
    /// 任何失败都只打印提示并返回 null——绝不阻止 DiceFrame 启动。
    /// </summary>
    private static CrashDumpRegistrySnapshot EnableCrashDumpCapture(string logsDir)
    {
        // 快照必须在 try 之外持有：三个 value 写到一半失败时，catch 里要立刻把
        // 已经写进去的部分恢复掉，否则会永久污染用户的 LocalDumps 配置。
        CrashDumpRegistrySnapshot snapshot = null;
        try
        {
            string dumpDir = Path.Combine(logsDir, "crash-dumps");
            Directory.CreateDirectory(dumpDir);
            PruneCrashDumps(dumpDir, MaxCrashDumps);

            snapshot = new CrashDumpRegistrySnapshot();
            using (RegistryKey probe = Registry.CurrentUser.OpenSubKey(LocalDumpsPythonKey, false))
            {
                snapshot.KeyExisted = probe != null;
            }
            using (RegistryKey key = Registry.CurrentUser.CreateSubKey(LocalDumpsPythonKey))
            {
                if (key == null)
                {
                    throw new InvalidOperationException("cannot open LocalDumps key");
                }
                // 只快照本功能会改动的三个值，不动用户 key 里的其它配置。
                snapshot.DumpFolder = CaptureRegistryValue(key, "DumpFolder");
                snapshot.DumpType = CaptureRegistryValue(key, "DumpType");
                snapshot.DumpCount = CaptureRegistryValue(key, "DumpCount");

                key.SetValue("DumpFolder", dumpDir, RegistryValueKind.ExpandString);
                // DumpType = 1：MiniDump（本轮不做 Full Dump）。
                key.SetValue("DumpType", 1, RegistryValueKind.DWord);
                key.SetValue("DumpCount", MaxCrashDumps, RegistryValueKind.DWord);
            }
            return snapshot;
        }
        catch (Exception ex)
        {
            // 部分写入失败也要回滚到原值（RestoreCrashDumpCapture 支持只写了一部分）。
            RestoreCrashDumpCapture(snapshot);
            Console.WriteLine("Crash diagnostics could not be enabled: " + ex.Message);
            return null;
        }
    }

    /// <summary>恢复用户原有 WER 配置；失败只告警，不影响退出。</summary>
    private static void RestoreCrashDumpCapture(CrashDumpRegistrySnapshot snapshot)
    {
        if (snapshot == null)
        {
            return;
        }
        try
        {
            bool removeEmptyKey = false;
            using (RegistryKey key = Registry.CurrentUser.OpenSubKey(LocalDumpsPythonKey, true))
            {
                if (key == null)
                {
                    return;
                }
                RestoreRegistryValue(key, "DumpFolder", snapshot.DumpFolder);
                RestoreRegistryValue(key, "DumpType", snapshot.DumpType);
                RestoreRegistryValue(key, "DumpCount", snapshot.DumpCount);
                removeEmptyKey = !snapshot.KeyExisted
                    && key.ValueCount == 0
                    && key.SubKeyCount == 0;
                if (removeEmptyKey)
                {
                    // 删除前必须先关闭句柄，否则 DeleteSubKey 会失败。
                    key.Close();
                }
            }
            if (removeEmptyKey)
            {
                Registry.CurrentUser.DeleteSubKey(LocalDumpsPythonKey, false);
            }
        }
        catch (Exception ex)
        {
            Console.WriteLine("Crash diagnostics registry cleanup failed: " + ex.Message);
        }
    }

    private static void RestoreRegistryValue(
        RegistryKey key,
        string name,
        CrashDumpRegistryValue original
    )
    {
        if (original != null && original.Existed && original.Data != null)
        {
            key.SetValue(name, original.Data, original.Kind);
            return;
        }
        // 原本没有该值：只删掉本次临时写入的，不影响其它配置。
        if (key.GetValue(name) != null)
        {
            key.DeleteValue(name, false);
        }
    }

    /// <summary>只保留最近若干个 dump，避免长期占用磁盘。</summary>
    private static void PruneCrashDumps(string dumpDir, int keep)
    {
        try
        {
            FileInfo[] dumps = new DirectoryInfo(dumpDir).GetFiles("*.dmp");
            if (dumps.Length <= keep)
            {
                return;
            }
            Array.Sort(dumps, delegate(FileInfo left, FileInfo right)
            {
                return right.LastWriteTimeUtc.CompareTo(left.LastWriteTimeUtc);
            });
            for (int index = keep; index < dumps.Length; index++)
            {
                TryDelete(dumps[index].FullName);
            }
        }
        catch
        {
        }
    }

    /// <summary>
    /// 找本次崩溃对应的 dump。WER 自己决定文件名（常见 python.exe.&lt;pid&gt;.dmp），
    /// 这里只接受文件名包含当前 server pid、且晚于启动时间的那个：同机另一个
    /// python.exe 恰好崩溃时，不能把别人的 dump 当成本次崩溃的证据。
    /// 找不到就返回 null（metadata 照常写）。
    /// </summary>
    private static string FindLatestCrashDump(string dumpDir, DateTime sinceUtc)
    {
        try
        {
            if (!Directory.Exists(dumpDir) || serverPid <= 0)
            {
                return null;
            }
            string pidToken = "." + serverPid.ToString(CultureInfo.InvariantCulture) + ".";
            FileInfo newest = null;
            foreach (FileInfo file in new DirectoryInfo(dumpDir).GetFiles("*.dmp"))
            {
                if (file.Name.IndexOf(pidToken, StringComparison.OrdinalIgnoreCase) < 0)
                {
                    continue;
                }
                // 允许少量时钟/文件时间粒度误差，避免漏掉刚写出的 dump。
                if (file.LastWriteTimeUtc.AddSeconds(2) < sinceUtc)
                {
                    continue;
                }
                if (newest == null || file.LastWriteTimeUtc > newest.LastWriteTimeUtc)
                {
                    newest = file;
                }
            }
            return newest == null ? null : newest.FullName;
        }
        catch
        {
            return null;
        }
    }

    private static string WaitForCrashDump(string dumpDir, DateTime sinceUtc, TimeSpan timeout)
    {
        DateTime deadline = DateTime.UtcNow.Add(timeout);
        while (true)
        {
            string found = FindLatestCrashDump(dumpDir, sinceUtc);
            if (found != null || DateTime.UtcNow >= deadline)
            {
                return found;
            }
            Thread.Sleep(500);
        }
    }

    private static string FormatExitCode(int exitCode)
    {
        return "0x" + unchecked((uint)exitCode).ToString("X8", CultureInfo.InvariantCulture);
    }

    /// <summary>仅用于展示的粗分类；不据此自动下结论。</summary>
    private static string ClassifyExitCode(uint code)
    {
        switch (code)
        {
            case 0xC0000005:
                return "access_violation";
            case 0xC00000FD:
                return "stack_overflow";
            case 0xC000001D:
                return "illegal_instruction";
            case 0xC0000374:
                return "heap_corruption";
            case 0xC0000409:
                return "fail_fast";
            default:
                return "unexpected_exit";
        }
    }

    /// <summary>
    /// 记录一次异常退出并给出反馈路径。只写诊断所需的最小信息：
    /// 不含 API key / token / prompt / 聊天正文 / 角色信息 / 环境变量。
    /// </summary>
    private static void HandleUnexpectedServerExit(
        string logsDir,
        Process process,
        string activeDir
    )
    {
        int exitCode;
        try
        {
            exitCode = process.ExitCode;
        }
        catch
        {
            exitCode = 1;
        }
        DateTime crashedAtUtc = DateTime.UtcNow;
        uint code = unchecked((uint)exitCode);
        string formatted = FormatExitCode(exitCode);
        string classification = ClassifyExitCode(code);
        DateTime dumpSinceUtc = serverStartedAtUtc == DateTime.MinValue
            ? crashedAtUtc
            : serverStartedAtUtc;
        // WER 由 WerFault 异步写盘：给一个有限窗口再判定，既能让 dump 落到我们的
        // 目录（临时配置此时仍然有效），也不会让退出流程无限等待。
        string dumpFile = WaitForCrashDump(
            Path.Combine(logsDir, "crash-dumps"),
            dumpSinceUtc,
            TimeSpan.FromSeconds(CrashDumpWaitSeconds)
        );

        try
        {
            WriteCrashRecord(
                logsDir,
                exitCode: formatted,
                classification: classification,
                crashedAtUtc: crashedAtUtc,
                dumpFile: dumpFile,
                activeDir: activeDir
            );
        }
        catch (Exception ex)
        {
            Console.WriteLine("Crash diagnostics could not be written: " + ex.Message);
        }

        Console.WriteLine();
        Console.WriteLine("DiceFrame 后端异常退出。");
        Console.WriteLine();
        Console.WriteLine("错误代码：" + formatted);
        Console.WriteLine("类型：" + classification);
        Console.WriteLine();
        if (dumpFile != null)
        {
            Console.WriteLine("崩溃诊断文件已保存到：");
            Console.WriteLine(Path.GetDirectoryName(dumpFile));
            Console.WriteLine();
        }
        Console.WriteLine("反馈问题时请将 logs 文件夹打包发送。");
        if (consoleDetached)
        {
            NotifyUser(
                "DiceFrame 后端异常退出。\n\n错误代码：" + formatted + "\n类型：" + classification
                    + "\n\n反馈问题时请将 logs 文件夹打包发送：\n" + logsDir
            );
            return;
        }
        WaitForExitAcknowledgement();
    }

    private static void WriteCrashRecord(
        string logsDir,
        string exitCode,
        string classification,
        DateTime crashedAtUtc,
        string dumpFile,
        string activeDir
    )
    {
        DateTime startedUtc = serverStartedAtUtc == DateTime.MinValue ? crashedAtUtc : serverStartedAtUtc;
        double uptimeSeconds = Math.Max(0d, (crashedAtUtc - startedUtc).TotalSeconds);
        string dumpRelative = "";
        if (dumpFile != null)
        {
            string dumpDir = Path.Combine(logsDir, "crash-dumps");
            dumpRelative = IsUnder(dumpFile, dumpDir)
                ? "crash-dumps/" + Path.GetFileName(dumpFile)
                : Path.GetFileName(dumpFile);
        }
        StringBuilder json = new StringBuilder();
        json.Append("{\n");
        json.Append("  \"schema\": 1,\n");
        json.Append("  \"process\": \"python.exe\",\n");
        json.Append("  \"pid\": " + serverPid.ToString(CultureInfo.InvariantCulture) + ",\n");
        json.Append("  \"exit_code\": \"" + JsonEscape(exitCode) + "\",\n");
        json.Append("  \"classification\": \"" + JsonEscape(classification) + "\",\n");
        json.Append(
            "  \"started_at_utc\": \"" +
            startedUtc.ToUniversalTime().ToString("yyyy-MM-ddTHH:mm:ss.fffZ", CultureInfo.InvariantCulture) +
            "\",\n"
        );
        json.Append(
            "  \"crashed_at_utc\": \"" +
            crashedAtUtc.ToUniversalTime().ToString("yyyy-MM-ddTHH:mm:ss.fffZ", CultureInfo.InvariantCulture) +
            "\",\n"
        );
        json.Append(
            "  \"uptime_seconds\": " +
            ((long)Math.Round(uptimeSeconds)).ToString(CultureInfo.InvariantCulture) +
            ",\n"
        );
        json.Append("  \"dump\": " + (dumpRelative.Length == 0 ? "null" : "\"" + JsonEscape(dumpRelative) + "\"") + ",\n");
        string versionDir = string.IsNullOrEmpty(activeDir) ? "" : activeDir;
        json.Append("  \"active_version_dir\": \"" + JsonEscape(versionDir) + "\"\n");
        json.Append("}\n");
        AtomicWriteText(Path.Combine(logsDir, "last-crash.json"), json.ToString());
    }

    /// <summary>交互式运行时让用户看到反馈路径；重定向（CI/自动化）时不阻塞。</summary>
    private static void WaitForExitAcknowledgement()
    {
        try
        {
            if (Console.IsInputRedirected || Console.IsOutputRedirected)
            {
                return;
            }
            Console.WriteLine();
            Console.WriteLine("按 Enter 键退出……");
            Console.ReadLine();
        }
        catch
        {
        }
    }
}
