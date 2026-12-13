using System;
using System.ComponentModel;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Reflection;
using System.Security.Cryptography;
using System.Text;
using System.Threading;
using System.Windows.Forms;

namespace LexBriefDesktop
{
    internal static class Program
    {
        [STAThread]
        private static int Main(string[] args)
        {
            string executable = Path.GetFullPath(Assembly.GetExecutingAssembly().Location);
            string root = Path.GetDirectoryName(executable);
            if (args.Length == 1 && String.Equals(args[0], "--diagnose", StringComparison.OrdinalIgnoreCase))
                return Installation.Problem(root) == null ? 0 : 2;
            if (args.Length != 0)
                return 1;

            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);
            try
            {
                using (SingleInstance instance = new SingleInstance(executable))
                {
                    if (!instance.IsOwner)
                    {
                        instance.Activate();
                        return 0;
                    }
                    using (DesktopWindow window = new DesktopWindow(root))
                    {
                        window.Shown += delegate { instance.Listen(window); };
                        Application.Run(window);
                    }
                }
                return 0;
            }
            catch (Exception error)
            {
                MessageBox.Show("LexBrief could not open. Close any other LexBrief launcher and try again.\n\n" +
                    Diagnostics.SafeLine(error.Message), "LexBrief", MessageBoxButtons.OK, MessageBoxIcon.Error);
                return 1;
            }
        }
    }

    internal static class Installation
    {
        internal static string Python(string root)
        {
            return Path.Combine(root, ".venv", "Scripts", "python.exe");
        }

        internal static string Helper(string root)
        {
            return Path.Combine(root, "scripts", "desktop_app.py");
        }

        internal static string Problem(string root)
        {
            if (String.IsNullOrEmpty(root) || !Directory.Exists(root))
                return "The LexBrief installation folder is missing. Restore the local installation before starting the panel.";
            if (!File.Exists(Python(root)))
                return "The LexBrief Python environment is missing:\n" + Python(root) +
                    "\nRestore the installation's virtual environment, then select Start panel.";
            if (!File.Exists(Helper(root)))
                return "The LexBrief desktop helper is missing:\n" + Helper(root) +
                    "\nFinish installing the desktop helper, then select Start panel.";
            return null;
        }

        internal static ProcessStartInfo StartInfo(string root, bool setup)
        {
            // This is a direct executable launch, never a shell command. Windows file
            // names cannot contain quotes; the quoted argument is an absolute file path.
            return new ProcessStartInfo
            {
                FileName = Python(root),
                Arguments = "-X utf8 \"" + Helper(root) + "\" " + (setup ? "--setup" : "--serve"),
                WorkingDirectory = root,
                UseShellExecute = setup,
                CreateNoWindow = !setup,
                WindowStyle = setup ? ProcessWindowStyle.Normal : ProcessWindowStyle.Hidden,
                RedirectStandardInput = !setup,
                RedirectStandardOutput = !setup,
                RedirectStandardError = !setup
            };
        }
    }

    internal sealed class SingleInstance : IDisposable
    {
        private readonly Mutex mutex;
        private readonly EventWaitHandle activate;
        private RegisteredWaitHandle registration;
        internal bool IsOwner { get; private set; }

        internal SingleInstance(string executable)
        {
            string suffix;
            using (SHA256 hash = SHA256.Create())
                suffix = BitConverter.ToString(hash.ComputeHash(Encoding.UTF8.GetBytes(
                    executable.ToUpperInvariant()))).Replace("-", "");
            string name = "Local\\LexBrief.Desktop." + suffix;
            // Open the event first: a second launch can signal even before the first
            // window exists, and the pending auto-reset signal is not lost.
            activate = new EventWaitHandle(false, EventResetMode.AutoReset, name + ".Activate");
            try
            {
                mutex = new Mutex(false, name + ".Mutex");
                try { IsOwner = mutex.WaitOne(0, false); }
                catch (AbandonedMutexException) { IsOwner = true; }
            }
            catch
            {
                if (mutex != null) mutex.Dispose();
                activate.Dispose();
                throw;
            }
        }

        internal void Activate() { activate.Set(); }

        internal void Listen(DesktopWindow window)
        {
            registration = ThreadPool.RegisterWaitForSingleObject(activate,
                delegate(object state, bool timedOut) { window.Post(window.Reveal); },
                null, Timeout.Infinite, false);
        }

        public void Dispose()
        {
            if (registration != null) registration.Unregister(null);
            if (IsOwner) mutex.ReleaseMutex();
            mutex.Dispose();
            activate.Dispose();
        }
    }

    internal sealed class Diagnostics
    {
        private const int Capacity = 8192;
        private readonly StringBuilder buffer = new StringBuilder();
        private readonly object gate = new object();

        internal static string SafeLine(string text)
        {
            if (String.IsNullOrEmpty(text)) return String.Empty;
            // Neither setup output nor credential files are read. Conservatively omit
            // sensitive-looking serve diagnostics rather than displaying their values.
            string[] sensitive = { "password", "passwd", "secret", "totp", "token", "api_key",
                "api-key", "apikey", "authorization", "credential", "cookie", "admin_id", "admin id" };
            foreach (string word in sensitive)
                if (text.IndexOf(word, StringComparison.OrdinalIgnoreCase) >= 0)
                    return "[A sensitive diagnostic line was omitted.]";
            StringBuilder clean = new StringBuilder();
            int length = Math.Min(text.Length, 1024);
            for (int i = 0; i < length; ++i)
                clean.Append(Char.IsControl(text[i]) ? ' ' : text[i]);
            if (length < text.Length) clean.Append("...");
            return clean.ToString();
        }

        internal void Add(string line)
        {
            string safe = SafeLine(line);
            if (safe.Length == 0) return;
            safe += Environment.NewLine;
            lock (gate)
            {
                int excess = buffer.Length + safe.Length - Capacity;
                if (excess > 0) buffer.Remove(0, excess);
                buffer.Append(safe);
            }
        }

        internal string Snapshot() { lock (gate) { return buffer.ToString(); } }
        internal void Clear() { lock (gate) { buffer.Clear(); } }
    }

    internal enum PanelOwnership { Unknown, Owned, External }

    internal sealed class HelperProcess : IDisposable
    {
        private readonly Process process;
        private readonly ManualResetEvent readersStarted = new ManualResetEvent(false);
        private readonly Action<HelperProcess, string> output;
        private readonly Action<HelperProcess, int> exited;
        private int completionQueued;
        private int stopRequested;
        internal readonly Diagnostics Errors = new Diagnostics();
        internal bool Started { get; private set; }
        // These protocol fields are only accessed on the UI thread.
        internal PanelOwnership Ownership;
        internal bool ReadySeen;
        internal bool Stopping;
        internal bool SetupRequired;
        internal string Failure;

        internal HelperProcess(string root, Action<HelperProcess, string> output,
            Action<HelperProcess, int> exited)
        {
            this.output = output;
            this.exited = exited;
            process = new Process { StartInfo = Installation.StartInfo(root, false), EnableRaisingEvents = true };
            process.StartInfo.StandardOutputEncoding = Encoding.UTF8;
            process.StartInfo.StandardErrorEncoding = Encoding.UTF8;
            process.OutputDataReceived += delegate(object sender, DataReceivedEventArgs e)
            {
                // Unrecognized stdout is not retained. The setup process never uses
                // this class and its console streams are never redirected.
                if (e.Data != null && (e.Data.StartsWith("READY|", StringComparison.Ordinal) ||
                    e.Data.StartsWith("ERROR|", StringComparison.Ordinal) || e.Data == "SETUP_REQUIRED" ||
                    e.Data == "STOPPING" || e.Data == "BUSY"))
                    this.output(this, e.Data);
            };
            process.ErrorDataReceived += delegate(object sender, DataReceivedEventArgs e)
            {
                if (e.Data != null) Errors.Add(e.Data);
            };
            process.Exited += delegate { QueueCompletion(); };
        }

        internal void Start()
        {
            try
            {
                if (!process.Start()) throw new InvalidOperationException("The Python helper did not start.");
                Started = true;
                process.BeginOutputReadLine();
                process.BeginErrorReadLine();
                if (process.HasExited) QueueCompletion();
            }
            finally { readersStarted.Set(); }
        }

        private void QueueCompletion()
        {
            if (Interlocked.Exchange(ref completionQueued, 1) != 0) return;
            ThreadPool.QueueUserWorkItem(delegate
            {
                readersStarted.WaitOne();
                int code = -1;
                try
                {
                    // Exited can precede the last stdout event. Drain asynchronous
                    // readers off the UI thread before reporting completion.
                    process.WaitForExit();
                    code = process.ExitCode;
                }
                catch (InvalidOperationException) { }
                catch (Win32Exception) { }
                exited(this, code);
            });
        }

        internal void RequestStop()
        {
            if (!Started || Interlocked.Exchange(ref stopRequested, 1) != 0) return;
            Stopping = true;
            ThreadPool.QueueUserWorkItem(delegate
            {
                try
                {
                    process.StandardInput.WriteLine("STOP");
                    process.StandardInput.Flush();
                }
                catch (IOException) { }
                catch (InvalidOperationException) { }
                finally
                {
                    // EOF is also a shutdown request. Never kill the helper, listener,
                    // journalist, Ollama, or any background model process.
                    try { process.StandardInput.Close(); }
                    catch (IOException) { }
                    catch (InvalidOperationException) { }
                }
            });
        }

        public void Dispose()
        {
            // The window disposes a started helper only after its Exited callback.
            process.Dispose();
            readersStarted.Dispose();
            Errors.Clear();
        }
    }

    internal sealed class DesktopWindow : Form
    {
        private readonly string root;
        private readonly Label status;
        private readonly Button openButton;
        private readonly Button startButton;
        private readonly Button setupButton;
        private readonly Button quitButton;
        private readonly NotifyIcon tray;
        private readonly ContextMenuStrip trayMenu;
        private readonly ToolStripMenuItem trayOpen;
        private readonly Font headingFont;
        private readonly Font bodyFont;
        private HelperProcess helper;
        private Process setup;
        private Uri dashboard;
        private bool setupRequired;
        private bool browserOpened;
        private bool balloonShown;
        private bool quitRequested;
        private bool quitPromptOpen;
        private bool closeAllowed;
        private bool closeQueued;
        private bool resourcesDisposed;

        internal DesktopWindow(string root)
        {
            this.root = root;
            Text = "LexBrief";
            Icon = SystemIcons.Application;
            StartPosition = FormStartPosition.CenterScreen;
            ClientSize = new Size(600, 350);
            MinimumSize = new Size(580, 340);
            AutoScaleMode = AutoScaleMode.Dpi;
            BackColor = Color.White;
            bodyFont = new Font("Segoe UI", 10F);
            headingFont = new Font("Segoe UI", 20F, FontStyle.Bold);
            Font = bodyFont;
            Color teal = Color.FromArgb(0, 112, 116);

            TableLayoutPanel layout = new TableLayoutPanel
            {
                Dock = DockStyle.Fill, Padding = new Padding(18, 12, 18, 12),
                ColumnCount = 1, RowCount = 5, BackColor = Color.White
            };
            layout.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
            layout.RowStyles.Add(new RowStyle(SizeType.AutoSize));
            layout.RowStyles.Add(new RowStyle(SizeType.AutoSize));
            layout.RowStyles.Add(new RowStyle(SizeType.Percent, 100));
            layout.RowStyles.Add(new RowStyle(SizeType.Absolute, 80));
            layout.RowStyles.Add(new RowStyle(SizeType.AutoSize));
            layout.Controls.Add(new Label { Text = "LexBrief", Font = headingFont, ForeColor = teal,
                AutoSize = true, Margin = new Padding(0, 0, 0, 2) }, 0, 0);
            layout.Controls.Add(new Label { Text = "Your local newsroom panel", AutoSize = true,
                ForeColor = Color.FromArgb(70, 86, 92), Margin = new Padding(1, 0, 0, 8) }, 0, 1);
            status = new Label
            {
                Text = "Preparing the local panel...", Dock = DockStyle.Fill,
                BackColor = Color.FromArgb(235, 247, 246), ForeColor = Color.FromArgb(28, 64, 67),
                Padding = new Padding(10), Margin = new Padding(0, 0, 0, 8),
                TextAlign = ContentAlignment.MiddleLeft, AutoEllipsis = true, AccessibleName = "Panel status"
            };
            layout.Controls.Add(status, 0, 2);
            TableLayoutPanel buttons = new TableLayoutPanel { Dock = DockStyle.Fill,
                ColumnCount = 2, RowCount = 2, Margin = new Padding(0) };
            buttons.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 50));
            buttons.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 50));
            buttons.RowStyles.Add(new RowStyle(SizeType.Percent, 50));
            buttons.RowStyles.Add(new RowStyle(SizeType.Percent, 50));
            openButton = MakeButton("Open dashboard", teal, Color.White);
            startButton = MakeButton("Start panel", Color.White, teal);
            setupButton = MakeButton("Create admin", Color.White, teal);
            quitButton = MakeButton("Quit", Color.White, Color.FromArgb(65, 75, 80));
            buttons.Controls.Add(openButton, 0, 0);
            buttons.Controls.Add(startButton, 1, 0);
            buttons.Controls.Add(setupButton, 0, 1);
            buttons.Controls.Add(quitButton, 1, 1);
            layout.Controls.Add(buttons, 0, 3);
            layout.Controls.Add(new Label { Text = "Closing this window keeps LexBrief in the system tray.",
                AutoSize = true, ForeColor = Color.FromArgb(80, 94, 98),
                Margin = new Padding(0, 8, 0, 0) }, 0, 4);
            Controls.Add(layout);

            trayMenu = new ContextMenuStrip();
            trayOpen = new ToolStripMenuItem("Open dashboard", null, delegate { OpenDashboard(); });
            trayMenu.Items.Add(trayOpen);
            trayMenu.Items.Add("Show LexBrief", null, delegate { Reveal(); });
            trayMenu.Items.Add(new ToolStripSeparator());
            trayMenu.Items.Add("Quit", null, delegate { RequestQuit(false); });
            tray = new NotifyIcon { Icon = SystemIcons.Application, Text = "LexBrief",
                ContextMenuStrip = trayMenu, Visible = true };
            tray.DoubleClick += delegate { Reveal(); };
            openButton.Click += delegate { OpenDashboard(); };
            startButton.Click += delegate { StartPanel(); };
            setupButton.Click += delegate { CreateAdmin(); };
            quitButton.Click += delegate { RequestQuit(false); };
            Shown += delegate { StartPanel(); };
            UpdateButtons();
        }

        private static Button MakeButton(string text, Color background, Color foreground)
        {
            Button button = new Button { Text = text, Dock = DockStyle.Fill, FlatStyle = FlatStyle.Flat,
                BackColor = background, ForeColor = foreground, Margin = new Padding(3),
                UseVisualStyleBackColor = false, Cursor = Cursors.Hand };
            button.FlatAppearance.BorderColor = Color.FromArgb(143, 183, 183);
            return button;
        }

        internal void Post(Action action)
        {
            if (IsDisposed || Disposing || !IsHandleCreated) return;
            try
            {
                BeginInvoke((MethodInvoker)delegate
                {
                    if (!IsDisposed && !Disposing) action();
                });
            }
            catch (InvalidOperationException) { }
        }

        internal void Reveal()
        {
            if (IsDisposed || Disposing) return;
            Show();
            ShowInTaskbar = true;
            if (WindowState == FormWindowState.Minimized) WindowState = FormWindowState.Normal;
            BringToFront();
            Activate();
        }

        private void UpdateButtons()
        {
            if (resourcesDisposed || IsDisposed || Disposing) return;
            bool ready = dashboard != null && helper != null && helper.ReadySeen &&
                !helper.Stopping && !quitRequested;
            openButton.Enabled = ready;
            trayOpen.Enabled = ready;
            bool idle = helper == null && setup == null && !quitRequested;
            startButton.Enabled = idle;
            setupButton.Enabled = idle && setupRequired;
            quitButton.Enabled = !quitRequested;
        }

        private bool CheckInstallation()
        {
            string problem = Installation.Problem(root);
            if (problem == null) return true;
            ShowFailure(problem, null);
            return false;
        }

        private void StartPanel()
        {
            if (helper != null || setup != null || quitRequested) return;
            if (!CheckInstallation()) return;
            setupRequired = false;
            dashboard = null;
            status.Text = "Starting the local panel. Please wait...";
            HelperProcess run = new HelperProcess(root,
                delegate(HelperProcess sender, string line) { Post(delegate { HandleLine(sender, line); }); },
                delegate(HelperProcess sender, int code) { Post(delegate { HelperExited(sender, code); }); });
            helper = run;
            UpdateButtons();
            try { run.Start(); }
            catch (Exception error)
            {
                string message = "Could not start the LexBrief helper: " + Diagnostics.SafeLine(error.Message);
                if (run.Started)
                {
                    run.Failure = message;
                    dashboard = null;
                    run.RequestStop();
                    status.Text = message + "\nWaiting for safe shutdown...";
                }
                else
                {
                    helper = null;
                    run.Dispose();
                    ShowFailure(message, null);
                }
                UpdateButtons();
            }
        }

        private static bool TryDashboard(string value, out Uri uri)
        {
            uri = null;
            Uri candidate;
            if (!Uri.TryCreate(value, UriKind.Absolute, out candidate) ||
                !String.Equals(candidate.Scheme, Uri.UriSchemeHttp, StringComparison.OrdinalIgnoreCase) ||
                !String.Equals(candidate.Host, "127.0.0.1", StringComparison.Ordinal) ||
                candidate.Port < 1024 || candidate.Port > 65535 || candidate.AbsolutePath != "/" ||
                candidate.UserInfo.Length != 0 || candidate.Query.Length != 0 || candidate.Fragment.Length != 0)
                return false;
            uri = candidate;
            return true;
        }

        private void HandleLine(HelperProcess run, string line)
        {
            if (helper != run) return;
            if (line.StartsWith("READY|", StringComparison.Ordinal))
            {
                if (quitRequested || run.Stopping || run.ReadySeen) return;
                string[] fields = line.Split('|');
                Uri uri;
                if (fields.Length != 3 || (fields[2] != "owned" && fields[2] != "external") ||
                    !TryDashboard(fields[1], out uri))
                {
                    run.Failure = "The helper returned an invalid local dashboard address. No browser was opened.";
                    run.RequestStop();
                    status.Text = run.Failure + "\nWaiting for safe shutdown...";
                    UpdateButtons();
                    return;
                }
                run.Ownership = fields[2] == "owned" ? PanelOwnership.Owned : PanelOwnership.External;
                run.ReadySeen = true;
                dashboard = uri;
                status.Text = run.Ownership == PanelOwnership.External
                    ? "Dashboard already running. Connected to the verified local LexBrief panel.\nQuitting this launcher leaves that panel running."
                    : "Your dashboard is ready.\nQuitting stops this panel after its current work completes. Journalist and Ollama are not stopped.";
                UpdateButtons();
                if (!browserOpened)
                {
                    browserOpened = true;
                    OpenDashboard();
                }
                return;
            }
            if (line == "SETUP_REQUIRED")
            {
                run.SetupRequired = true;
                run.Stopping = true;
                setupRequired = true;
                dashboard = null;
                if (!quitRequested) status.Text = "Admin setup is required. Select Create admin once the helper exits.\nEnter and save your details in the visible setup console, not in this window.";
            }
            else if (line.StartsWith("ERROR|", StringComparison.Ordinal))
            {
                run.Failure = Diagnostics.SafeLine(line.Substring(6));
                if (String.IsNullOrWhiteSpace(run.Failure)) run.Failure = "The desktop helper reported an error.";
                run.Stopping = true;
                dashboard = null;
                if (!quitRequested) status.Text = run.Failure;
            }
            else if (line == "STOPPING" || line == "BUSY")
            {
                run.Stopping = true;
                dashboard = null;
                status.Text = line == "BUSY"
                    ? "Waiting for current background work to finish safely. This may take a while.\nNo processes will be forcibly stopped."
                    : run.Ownership == PanelOwnership.External
                        ? "Disconnecting from the dashboard. The existing panel will keep running."
                        : "Stopping the panel safely. Waiting for active requests and work to finish...";
            }
            UpdateButtons();
        }

        private void HelperExited(HelperProcess run, int code)
        {
            if (helper != run) return;
            string diagnostics = run.Errors.Snapshot();
            helper = null;
            dashboard = null;
            run.Dispose();
            if (quitRequested) { FinishQuit(); return; }
            if (run.SetupRequired)
            {
                setupRequired = true;
                status.Text = "Admin setup is required. Select Create admin to open a private, visible console.\nSave your setup details before pressing Enter to close it.";
            }
            else if (run.Failure != null || code != 0 || !run.ReadySeen)
            {
                ShowFailure(run.Failure ?? "The LexBrief helper exited before the panel was ready or stopped unexpectedly (exit " + code + ").", diagnostics);
            }
            else
            {
                status.Text = run.Ownership == PanelOwnership.External
                    ? "Disconnected from the existing dashboard; it was not stopped.\nSelect Start panel to reconnect."
                    : "The panel has stopped. Select Start panel to start it again.";
            }
            UpdateButtons();
        }

        private void OpenDashboard()
        {
            if (dashboard == null || helper == null || !helper.ReadySeen || helper.Stopping || quitRequested) return;
            Uri validated;
            if (!TryDashboard(dashboard.AbsoluteUri, out validated)) return;
            try
            {
                using (Process browser = Process.Start(new ProcessStartInfo
                {
                    FileName = validated.AbsoluteUri, UseShellExecute = true
                })) { }
            }
            catch (Exception error)
            {
                MessageBox.Show(this, "The dashboard is ready, but the default browser could not open.\n" +
                    validated.AbsoluteUri + "\n\n" + Diagnostics.SafeLine(error.Message),
                    "LexBrief", MessageBoxButtons.OK, MessageBoxIcon.Warning);
            }
        }

        private void CreateAdmin()
        {
            if (!setupRequired || setup != null || helper != null || quitRequested) return;
            if (!CheckInstallation()) return;
            Process console = new Process { StartInfo = Installation.StartInfo(root, true), EnableRaisingEvents = true };
            int exitQueued = 0;
            console.Exited += delegate
            {
                if (Interlocked.Exchange(ref exitQueued, 1) != 0) return;
                ThreadPool.QueueUserWorkItem(delegate
                {
                    int code = -1;
                    try { console.WaitForExit(); code = console.ExitCode; }
                    catch (InvalidOperationException) { }
                    catch (Win32Exception) { }
                    Post(delegate { SetupExited(console, code); });
                });
            };
            setup = console;
            status.Text = "Complete admin setup in the visible console. Save your details before pressing Enter.\nThis window does not read or store your console input or output.";
            UpdateButtons();
            try
            {
                if (!console.Start()) throw new InvalidOperationException("The setup console did not start.");
            }
            catch (Exception error)
            {
                setup = null;
                console.Dispose();
                ShowFailure("Could not open the setup console: " + Diagnostics.SafeLine(error.Message), null);
                UpdateButtons();
            }
        }

        private void SetupExited(Process console, int code)
        {
            if (setup != console) return;
            setup = null;
            console.Dispose();
            if (quitRequested) { FinishQuit(); return; }
            if (code == 0)
            {
                setupRequired = false;
                StartPanel();
            }
            else
            {
                setupRequired = true;
                status.Text = "Admin setup did not complete (exit " + code + ").\nSelect Create admin to try again. No reset or content generation was requested.";
            }
            UpdateButtons();
        }

        private void ShowFailure(string message, string diagnostics)
        {
            status.Text = message;
            UpdateButtons();
            string details = String.IsNullOrWhiteSpace(diagnostics) ? String.Empty :
                "\n\nHelper diagnostics (memory only):\n" + diagnostics;
            MessageBox.Show(this, message + details, "LexBrief", MessageBoxButtons.OK, MessageBoxIcon.Warning);
        }

        private void RequestQuit(bool sessionEnding)
        {
            if (closeAllowed) return;
            if (quitRequested)
            {
                if (helper != null) helper.RequestStop();
                FinishQuit();
                return;
            }
            if (!sessionEnding && helper != null && helper.Ownership != PanelOwnership.External)
            {
                if (quitPromptOpen) return;
                quitPromptOpen = true;
                DialogResult answer;
                try
                {
                    answer = MessageBox.Show(this,
                        "Quit LexBrief? Any panel started by this launcher will stop after its current work completes.\n\n" +
                        "LexBrief will wait for a safe shutdown. Journalist and Ollama will keep running.",
                        "Quit LexBrief", MessageBoxButtons.YesNo, MessageBoxIcon.Question,
                        MessageBoxDefaultButton.Button2);
                }
                finally { quitPromptOpen = false; }
                // Session-ending messages may have arrived during the modal prompt.
                if (quitRequested || closeAllowed || IsDisposed) return;
                if (answer != DialogResult.Yes) return;
            }
            quitRequested = true;
            dashboard = null;
            Reveal();
            if (helper != null)
            {
                bool external = helper.Ownership == PanelOwnership.External;
                helper.RequestStop();
                status.Text = external
                    ? "Disconnecting. The already-running dashboard will stay running."
                    : "Stopping this panel safely. Waiting for current work to complete...\nJournalist and Ollama are not being stopped.";
            }
            else if (setup != null)
            {
                status.Text = "Finish or close the admin setup console to quit.\nThe console will not be forcibly stopped, and setup will not restart the panel.";
            }
            if (sessionEnding && (helper != null || setup != null))
                status.Text += "\nWindows sign-out/shutdown is paused; retry it after LexBrief closes.";
            UpdateButtons();
            FinishQuit();
        }

        private void FinishQuit()
        {
            if (!quitRequested || helper != null || setup != null || closeQueued) return;
            closeQueued = true;
            // Queue rather than reentering Close from FormClosing or a modal loop.
            Post(delegate { closeAllowed = true; Close(); });
        }

        protected override void OnFormClosing(FormClosingEventArgs e)
        {
            if (!closeAllowed)
            {
                e.Cancel = true;
                if (e.CloseReason == CloseReason.WindowsShutDown)
                {
                    if (helper == null && setup == null)
                    {
                        quitRequested = true;
                        closeAllowed = true;
                        e.Cancel = false;
                    }
                    else
                    {
                        // Veto this shutdown attempt while the helper drains instead
                        // of waiting inside Windows' time-limited shutdown callback.
                        RequestQuit(true);
                    }
                }
                else if (e.CloseReason != CloseReason.UserClosing)
                {
                    RequestQuit(false);
                }
                else if (!quitRequested)
                {
                    Hide();
                    ShowInTaskbar = false;
                    if (!balloonShown)
                    {
                        balloonShown = true;
                        tray.ShowBalloonTip(4000, "LexBrief is still running",
                            "Use the tray icon to reopen the window or choose Quit for a safe shutdown.", ToolTipIcon.Info);
                    }
                }
            }
            base.OnFormClosing(e);
        }

        protected override void Dispose(bool disposing)
        {
            bool release = disposing && !resourcesDisposed;
            if (release)
            {
                resourcesDisposed = true;
                // Defensive EOF/STOP for abnormal UI disposal. Normal Quit only reaches
                // disposal after helper Exited and after its output readers have drained.
                if (helper != null) helper.RequestStop();
                if (tray != null)
                {
                    tray.Visible = false;
                    tray.Dispose();
                }
                if (trayMenu != null) trayMenu.Dispose();
            }
            base.Dispose(disposing);
            if (release)
            {
                if (headingFont != null) headingFont.Dispose();
                if (bodyFont != null) bodyFont.Dispose();
            }
        }
    }
}
