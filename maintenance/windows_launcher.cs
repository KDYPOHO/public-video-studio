// Build with the Windows .NET Framework csc; no separately installed .NET is needed.
using System;
using System.ComponentModel;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Text;
using System.Windows.Forms;

namespace PublicVideoStudio
{
    internal sealed class OwnedJob : IDisposable
    {
        private IntPtr handle;
        [StructLayout(LayoutKind.Sequential)]
        private struct BasicLimits
        {
            public long ProcessTime, JobTime;
            public uint Flags;
            public UIntPtr MinimumWorkingSet, MaximumWorkingSet;
            public uint ActiveProcessLimit;
            public UIntPtr Affinity;
            public uint PriorityClass, SchedulingClass;
        }
        [StructLayout(LayoutKind.Sequential)]
        private struct IoCounters { public ulong ReadOperations, WriteOperations, OtherOperations, ReadBytes, WriteBytes, OtherBytes; }
        [StructLayout(LayoutKind.Sequential)]
        private struct ExtendedLimits
        {
            public BasicLimits Basic;
            public IoCounters Io;
            public UIntPtr ProcessMemory, JobMemory, PeakProcessMemory, PeakJobMemory;
        }
        [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
        private static extern IntPtr CreateJobObject(IntPtr attributes, string name);
        [DllImport("kernel32.dll", SetLastError = true)]
        private static extern bool SetInformationJobObject(IntPtr job, int infoClass, IntPtr info, uint size);
        [DllImport("kernel32.dll", SetLastError = true)]
        private static extern bool AssignProcessToJobObject(IntPtr job, IntPtr process);
        [DllImport("kernel32.dll", SetLastError = true)]
        private static extern bool CloseHandle(IntPtr handle);

        public OwnedJob()
        {
            handle = CreateJobObject(IntPtr.Zero, null);
            if (handle == IntPtr.Zero) throw new Win32Exception(Marshal.GetLastWin32Error());
            ExtendedLimits limits = new ExtendedLimits();
            limits.Basic.Flags = 0x2000; // JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE: only this job's descendants.
            int size = Marshal.SizeOf(typeof(ExtendedLimits));
            IntPtr memory = Marshal.AllocHGlobal(size);
            try
            {
                Marshal.StructureToPtr(limits, memory, false);
                if (!SetInformationJobObject(handle, 9, memory, (uint)size))
                    throw new Win32Exception(Marshal.GetLastWin32Error());
            }
            catch { Dispose(); throw; }
            finally { Marshal.FreeHGlobal(memory); }
        }
        public void Attach(Process process)
        {
            if (!AssignProcessToJobObject(handle, process.Handle))
                throw new Win32Exception(Marshal.GetLastWin32Error(), "앱 전용 프로세스 보호를 준비하지 못했습니다.");
        }
        public void Dispose()
        {
            if (handle != IntPtr.Zero) { CloseHandle(handle); handle = IntPtr.Zero; }
        }
    }

    internal static class Program
    {
        internal static readonly string Root = AppDomain.CurrentDomain.BaseDirectory;

        internal static ProcessStartInfo StartInfo(bool check)
        {
            string python = Path.Combine(Root, "runtime", "python", "python.exe");
            if (!File.Exists(python))
                throw new FileNotFoundException("앱 실행 파일이 빠져 있습니다. Windows 사용용 ZIP을 새 폴더에 모두 풀어 주세요.", python);
            ProcessStartInfo info = new ProcessStartInfo(python,
                "-X utf8 -m maintenance.portable_start" + (check ? " --check" : ""));
            info.WorkingDirectory = Root;
            info.UseShellExecute = false;
            info.CreateNoWindow = true;
            info.RedirectStandardOutput = true;
            info.RedirectStandardError = true;
            info.StandardOutputEncoding = new UTF8Encoding(false);
            info.StandardErrorEncoding = new UTF8Encoding(false);
            info.EnvironmentVariables["PYTHONUTF8"] = "1";
            info.EnvironmentVariables["PYTHONIOENCODING"] = "utf-8";
            info.EnvironmentVariables["PYTHONUNBUFFERED"] = "1";
            return info;
        }

        [STAThread]
        private static int Main(string[] args)
        {
            bool check = Array.IndexOf(args, "--check") >= 0;
            if (check)
            {
                try
                {
                    // A winexe still supports redirected --check streams; make Korean
                    // diagnostics reproducible without depending on the shell code page.
                    Console.SetOut(new StreamWriter(Console.OpenStandardOutput(), new UTF8Encoding(false)) { AutoFlush = true });
                    Console.SetError(new StreamWriter(Console.OpenStandardError(), new UTF8Encoding(false)) { AutoFlush = true });
                    using (OwnedJob job = new OwnedJob())
                    using (Process process = new Process())
                    {
                        process.StartInfo = StartInfo(true);
                        process.OutputDataReceived += delegate(object sender, DataReceivedEventArgs e)
                        { if (e.Data != null) Console.Out.WriteLine(e.Data); };
                        process.ErrorDataReceived += delegate(object sender, DataReceivedEventArgs e)
                        { if (e.Data != null) Console.Error.WriteLine(e.Data); };
                        process.Start();
                        try { job.Attach(process); }
                        catch { if (!process.HasExited) process.Kill(); throw; }
                        process.BeginOutputReadLine();
                        process.BeginErrorReadLine();
                        process.WaitForExit();
                        return process.ExitCode;
                    }
                }
                catch (Exception error) { Console.Error.WriteLine(error.Message); return 1; }
            }
            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);
            Application.Run(new Launcher());
            return 0;
        }
    }

    internal sealed class Launcher : Form
    {
        private readonly Label status = new Label();
        private readonly Label hint = new Label();
        private readonly ProgressBar progress = new ProgressBar();
        private readonly Button open = new Button();
        private readonly Button retry = new Button();
        private readonly TextBox details = new TextBox();
        private readonly Button toggle = new Button();
        private Process ownedProcess;
        private OwnedJob job;
        private string url;
        private bool existing, closing, opened;
        private readonly Color navy = Color.FromArgb(22, 43, 66);

        public Launcher()
        {
            Text = "공공영상 제작소";
            Font = new Font("Malgun Gothic", 10F);
            BackColor = Color.FromArgb(247, 249, 252);
            ForeColor = navy;
            ClientSize = new Size(660, 490);
            MinimumSize = new Size(620, 470);
            StartPosition = FormStartPosition.CenterScreen;
            try { Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath); } catch { }

            TableLayoutPanel layout = new TableLayoutPanel();
            layout.Dock = DockStyle.Fill;
            layout.Padding = new Padding(28, 24, 28, 16);
            layout.ColumnCount = 1;
            layout.RowCount = 8;
            layout.RowStyles.Add(new RowStyle(SizeType.Absolute, 74));
            layout.RowStyles.Add(new RowStyle(SizeType.Absolute, 38));
            layout.RowStyles.Add(new RowStyle(SizeType.Absolute, 52));
            layout.RowStyles.Add(new RowStyle(SizeType.Absolute, 16));
            layout.RowStyles.Add(new RowStyle(SizeType.Absolute, 52));
            layout.RowStyles.Add(new RowStyle(SizeType.Absolute, 32));
            layout.RowStyles.Add(new RowStyle(SizeType.Percent, 100));
            layout.RowStyles.Add(new RowStyle(SizeType.Absolute, 25));
            Controls.Add(layout);

            Label heading = new Label();
            heading.Text = "공공영상 제작소\n영상 한 편으로 시작하세요.";
            heading.Font = new Font("Malgun Gothic", 17F, FontStyle.Bold);
            heading.AutoSize = false; heading.Dock = DockStyle.Fill;
            layout.Controls.Add(heading, 0, 0);
            status.Text = "제작소를 준비합니다…";
            status.Font = new Font(Font, FontStyle.Bold);
            status.Dock = DockStyle.Fill;
            layout.Controls.Add(status, 0, 1);
            hint.Text = "첫 실행은 준비에 시간이 걸릴 수 있습니다. 이 창을 열어 두세요.";
            hint.Dock = DockStyle.Fill;
            hint.ForeColor = Color.FromArgb(75, 91, 110);
            layout.Controls.Add(hint, 0, 2);
            progress.Dock = DockStyle.Fill;
            progress.Style = ProgressBarStyle.Marquee;
            progress.MarqueeAnimationSpeed = 25;
            layout.Controls.Add(progress, 0, 3);

            FlowLayoutPanel buttons = new FlowLayoutPanel();
            buttons.Dock = DockStyle.Fill;
            buttons.Padding = new Padding(0, 10, 0, 0);
            open.Text = "제작소 열기";
            open.Width = 130; open.Height = 34; open.Enabled = false;
            open.BackColor = navy; open.ForeColor = Color.White; open.FlatStyle = FlatStyle.Flat;
            open.Click += delegate { OpenBrowser(); };
            retry.Text = "다시 준비"; retry.Width = 110; retry.Height = 34;
            retry.Click += delegate { if (ConfirmStop()) Start(); };
            Button shortcut = new Button();
            shortcut.Text = "바탕화면 바로가기"; shortcut.Width = 170; shortcut.Height = 34;
            shortcut.Click += delegate { CreateShortcut(); };
            buttons.Controls.Add(open); buttons.Controls.Add(retry); buttons.Controls.Add(shortcut);
            layout.Controls.Add(buttons, 0, 4);
            toggle.Text = "자세한 기록 보기"; toggle.AutoSize = true;
            toggle.FlatStyle = FlatStyle.Flat; toggle.FlatAppearance.BorderSize = 0;
            toggle.Click += delegate { details.Visible = !details.Visible; toggle.Text = details.Visible ? "기록 접기" : "자세한 기록 보기"; };
            layout.Controls.Add(toggle, 0, 5);
            details.Multiline = true; details.ReadOnly = true; details.ScrollBars = ScrollBars.Vertical;
            details.Dock = DockStyle.Fill; details.Visible = false;
            details.BackColor = Color.White; details.Font = new Font("Malgun Gothic", 9F);
            layout.Controls.Add(details, 0, 6);
            Label credit = new Label();
            credit.Text = "개발자 강동엽 · 개인 개발 도구 · 원본은 이 PC에 보관합니다.";
            credit.Font = new Font("Malgun Gothic", 9F);
            credit.ForeColor = Color.FromArgb(80, 96, 115); credit.Dock = DockStyle.Fill;
            layout.Controls.Add(credit, 0, 7);
            Shown += delegate { Start(); };
            FormClosing += OnClosing;
        }

        private void Ui(Action action)
        {
            if (closing || IsDisposed || !IsHandleCreated) return;
            try { BeginInvoke(action); } catch (InvalidOperationException) { }
        }
        private void Log(string line)
        {
            // Bound memory even when a tool writes an unusually verbose log.
            if (line.Length > 2000) line = line.Substring(0, 2000);
            if (details.TextLength > 30000) details.Text = details.Text.Substring(details.TextLength - 18000);
            details.AppendText(line + Environment.NewLine);
        }
        private bool Running()
        {
            try { return ownedProcess != null && !ownedProcess.HasExited; }
            catch (InvalidOperationException) { return false; }
        }
        private bool ConfirmStop()
        {
            if (!Running() || existing) return true;
            return MessageBox.Show(this,
                "영상 제작이나 첫 준비가 진행 중이면 중단됩니다. 원본 프로젝트는 보존됩니다.\n계속하시겠습니까?",
                "진행 중인 작업 확인", MessageBoxButtons.YesNo, MessageBoxIcon.Warning,
                MessageBoxDefaultButton.Button2) == DialogResult.Yes;
        }
        private void StopOwned()
        {
            Process previous = ownedProcess;
            ownedProcess = null; // Ignore queued callbacks from a previous attempt.
            if (job != null) { job.Dispose(); job = null; }
            if (previous != null) previous.Dispose();
        }
        private void Start()
        {
            StopOwned();
            existing = false; opened = false; url = null;
            open.Enabled = false;
            progress.Style = ProgressBarStyle.Marquee;
            status.Text = "제작소를 준비합니다…";
            hint.Text = "준비가 끝나면 브라우저가 열립니다. 처음에는 다운로드가 필요할 수 있습니다.";
            Log("— 새 준비 시작 —");
            try
            {
                job = new OwnedJob();
                Process process = new Process();
                process.StartInfo = Program.StartInfo(false);
                ownedProcess = process;
                process.OutputDataReceived += delegate(object sender, DataReceivedEventArgs e)
                { if (e.Data != null) Ui(delegate { if (ownedProcess == process) Line(e.Data, false); }); };
                process.ErrorDataReceived += delegate(object sender, DataReceivedEventArgs e)
                { if (e.Data != null) Ui(delegate { if (ownedProcess == process) Line(e.Data, true); }); };
                process.Exited += delegate
                {
                    try
                    {
                        // Drain async stdout before deciding whether STUDIO_EXISTING was seen.
                        process.WaitForExit();
                        int code = process.ExitCode;
                        Ui(delegate { if (ownedProcess == process) Finished(code); });
                    }
                    catch (InvalidOperationException) { }
                };
                process.Start();
                try { job.Attach(process); }
                catch { if (!process.HasExited) process.Kill(); throw; }
                process.BeginOutputReadLine(); process.BeginErrorReadLine();
                // Enable after both readers exist, including an already-exited helper.
                // Otherwise a fast STUDIO_EXISTING exit can overtake its stdout reader.
                process.EnableRaisingEvents = true;
            }
            catch (Exception error) { StopOwned(); Fail(error.Message); }
        }
        private void Line(string line, bool error)
        {
            Log(line);
            string marker = line.StartsWith("STUDIO_READY ", StringComparison.Ordinal) ? "STUDIO_READY " :
                line.StartsWith("STUDIO_EXISTING ", StringComparison.Ordinal) ? "STUDIO_EXISTING " : null;
            if (!error && marker != null)
            {
                Uri address;
                string candidate = line.Substring(marker.Length).Trim();
                if (!Uri.TryCreate(candidate, UriKind.Absolute, out address) || address.Scheme != "http" ||
                    address.Host != "127.0.0.1" || address.Port < 1 || address.UserInfo.Length > 0 ||
                    address.AbsolutePath != "/" || address.Query.Length > 0 || address.Fragment.Length > 0)
                { Fail("제작소 주소를 확인하지 못했습니다. 다시 준비를 눌러 주세요."); return; }
                url = address.AbsoluteUri;
                existing = marker == "STUDIO_EXISTING ";
                open.Enabled = true;
                progress.Style = ProgressBarStyle.Blocks; progress.Value = 100;
                status.Text = existing ? "이미 열려 있는 제작소에 연결했습니다." : "제작소가 준비됐습니다.";
                hint.Text = existing ? "이 창을 닫아도 기존 제작소는 계속 실행됩니다." :
                    "영상 선택 → 올리고 자동 제작 → 검수본 다운로드\n사용 중에는 이 창을 열어 두세요.";
                if (!opened) { opened = true; OpenBrowser(); }
            }
            else if (url == null && !String.IsNullOrWhiteSpace(line))
            {
                // The producer's progress text is plain UI text, never a command or browser URL.
                status.Text = error ? "준비 상태를 확인하고 있습니다…" : "제작소 준비 중…";
                hint.Text = line.Length > 150 ? line.Substring(0, 150) + "…" : line;
            }
        }
        private void Finished(int code)
        {
            if (existing && url != null)
            {
                if (job != null) { job.Dispose(); job = null; }
                Log("기존 제작소 연결 완료. 종료 코드: " + code);
                return;
            }
            StopOwned();
            Fail("준비 프로그램이 종료됐습니다 (코드 " + code + "). 인터넷 연결과 저장 공간을 확인한 뒤 다시 준비를 눌러 주세요.");
        }
        private void Fail(string message)
        {
            open.Enabled = false;
            progress.Style = ProgressBarStyle.Blocks; progress.Value = 0;
            status.Text = "제작소를 준비하지 못했습니다.";
            hint.Text = message;
            details.Visible = true; toggle.Text = "기록 접기";
            Log(message);
        }
        private void OpenBrowser()
        {
            if (url == null) return;
            try { Process.Start(new ProcessStartInfo(url) { UseShellExecute = true }); }
            catch (Exception error)
            { hint.Text = "브라우저를 직접 열고 이 주소를 입력하세요: " + url; Log(error.Message); }
        }
        private void CreateShortcut()
        {
            object shell = null, link = null;
            try
            {
                Type type = Type.GetTypeFromProgID("WScript.Shell", true);
                shell = Activator.CreateInstance(type);
                string desktop = Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory);
                string path = Path.Combine(desktop, "공공영상 제작소.lnk");
                int suffix = 2;
                while (File.Exists(path)) path = Path.Combine(desktop, "공공영상 제작소 (" + suffix++ + ").lnk");
                link = type.InvokeMember("CreateShortcut", BindingFlags.InvokeMethod, null, shell, new object[] { path });
                Type linkType = link.GetType();
                linkType.InvokeMember("TargetPath", BindingFlags.SetProperty, null, link, new object[] { Application.ExecutablePath });
                linkType.InvokeMember("WorkingDirectory", BindingFlags.SetProperty, null, link, new object[] { Program.Root });
                linkType.InvokeMember("IconLocation", BindingFlags.SetProperty, null, link, new object[] { Application.ExecutablePath + ",0" });
                linkType.InvokeMember("Description", BindingFlags.SetProperty, null, link, new object[] { "공공영상 제작소 · 개발자 강동엽" });
                linkType.InvokeMember("Save", BindingFlags.InvokeMethod, null, link, null);
                MessageBox.Show(this, "바탕화면에 바로가기를 만들었습니다. 앱 폴더는 그대로 두세요.", Text,
                    MessageBoxButtons.OK, MessageBoxIcon.Information);
            }
            catch (Exception error) { MessageBox.Show(this, "바로가기를 만들지 못했습니다.\n" + error.Message, Text); }
            finally
            {
                if (link != null && Marshal.IsComObject(link)) Marshal.FinalReleaseComObject(link);
                if (shell != null && Marshal.IsComObject(shell)) Marshal.FinalReleaseComObject(shell);
            }
        }
        private void OnClosing(object sender, FormClosingEventArgs e)
        {
            if (!ConfirmStop()) { e.Cancel = true; return; }
            closing = true;
            StopOwned();
        }
    }
}
