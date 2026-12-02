using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Linq;
using System.Threading.Tasks;
using System.Web;
using System.Web.Script.Serialization;
using System.Windows.Forms;
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.WinForms;

[assembly: System.Reflection.AssemblyVersion("1.1.1.0")]
[assembly: System.Reflection.AssemblyFileVersion("1.1.1.0")]

namespace PngRegulatoryDesktop
{
    public sealed class ServerProfile
    {
        public string id { get; set; }
        public string name { get; set; }
        public string url { get; set; }
        public override string ToString() { return name; }
    }

    public sealed class DesktopConfig
    {
        public List<ServerProfile> profiles { get; set; }
        public static DesktopConfig Load(string filename)
        {
            var config = new JavaScriptSerializer().Deserialize<DesktopConfig>(File.ReadAllText(filename));
            if (config == null || config.profiles == null || config.profiles.Count == 0)
                throw new InvalidOperationException("No server profiles are configured.");
            var ids = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
            foreach (var profile in config.profiles)
            {
                Uri uri;
                if (String.IsNullOrWhiteSpace(profile.id) || profile.id.Length > 40 ||
                    profile.id.Any(c => !Char.IsLetterOrDigit(c) && c != '-') || !ids.Add(profile.id) ||
                    String.IsNullOrWhiteSpace(profile.name) || !Uri.TryCreate(profile.url, UriKind.Absolute, out uri) ||
                    !SafeWebUri(uri) || uri.AbsolutePath != "/" || uri.Query != "" || uri.Fragment != "")
                    throw new InvalidOperationException("Invalid or duplicate server profile. Use an HTTP or HTTPS server root URL.");
                profile.url = uri.GetLeftPart(UriPartial.Authority) + "/";
            }
            return config;
        }
        public static bool SafeWebUri(Uri uri)
        {
            return uri != null && (uri.Scheme == "https" || uri.Scheme == "http") &&
                String.IsNullOrEmpty(uri.UserInfo) && !String.IsNullOrEmpty(uri.Host);
        }
        public static bool SameOrigin(string root, string target)
        {
            Uri uri;
            return Uri.TryCreate(target, UriKind.Absolute, out uri) && SafeWebUri(uri) &&
                String.Equals(new Uri(root).GetLeftPart(UriPartial.Authority),
                    uri.GetLeftPart(UriPartial.Authority), StringComparison.OrdinalIgnoreCase);
        }
        public ServerProfile ResolveLink(string link, out string target)
        {
            Uri protocol;
            if (!Uri.TryCreate(link, UriKind.Absolute, out protocol) || protocol.Scheme != "pngregulatory" ||
                protocol.Host != "open" || !String.IsNullOrEmpty(protocol.UserInfo) || !protocol.IsDefaultPort)
                throw new InvalidOperationException("Invalid desktop link.");
            target = HttpUtility.ParseQueryString(protocol.Query)["url"];
            string resolvedTarget = target;
            var profile = profiles.FirstOrDefault(p => SameOrigin(p.url, resolvedTarget));
            if (profile == null)
                throw new InvalidOperationException("This server is not in your approved desktop profiles. Ask your platform administrator to update servers.json.");
            return profile;
        }
    }

    internal static class Program
    {
        [STAThread]
        private static int Main(string[] args)
        {
            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);
            try
            {
                if (args.Contains("--self-test")) return SelfTest();
                var config = DesktopConfig.Load(Path.Combine(AppDomain.CurrentDomain.BaseDirectory, "servers.json"));
                ServerProfile selected = config.profiles[0];
                string workspace = "platform";
                string target = null;
                for (int i = 0; i < args.Length; i++)
                {
                    if (args[i].StartsWith("pngregulatory:", StringComparison.OrdinalIgnoreCase))
                        selected = config.ResolveLink(args[i], out target);
                    else if (args[i] == "--profile" && i + 1 < args.Length)
                    {
                        string id = args[++i];
                        selected = config.profiles.FirstOrDefault(p => p.id == id);
                        if (selected == null) throw new InvalidOperationException("Unknown server profile.");
                    }
                    else if (args[i] == "--workspace" && i + 1 < args.Length) workspace = args[++i];
                    else throw new InvalidOperationException("Unknown desktop launch argument.");
                }
                if (!new[] { "platform", "medical", "nursing", "correspondence" }.Contains(workspace)) throw new InvalidOperationException("Unknown workspace.");
                if (target != null && !DesktopConfig.SameOrigin(selected.url, target))
                    throw new InvalidOperationException("The desktop link and selected server do not match.");
                if (target != null) workspace = target.IndexOf("correspondence", StringComparison.OrdinalIgnoreCase) >= 0 ? "correspondence" :
                    target.IndexOf("medical", StringComparison.OrdinalIgnoreCase) >= 0 ? "medical" :
                    target.IndexOf("nursing", StringComparison.OrdinalIgnoreCase) >= 0 ? "nursing" : "platform";
                Application.Run(new DesktopWindow(config, selected, workspace, target));
                return 0;
            }
            catch (Exception error)
            {
                MessageBox.Show(error.Message, "PNG Regulatory Desktop", MessageBoxButtons.OK, MessageBoxIcon.Error);
                return 1;
            }
        }

        private static int SelfTest()
        {
            var config = DesktopConfig.Load(Path.Combine(AppDomain.CurrentDomain.BaseDirectory, "servers.json"));
            int failures = 0;
            foreach (var profile in config.profiles)
            {
                string target;
                string valid = profile.url + "accounts/nursing-council/staff/login/";
                if (config.ResolveLink("pngregulatory://open/?url=" + Uri.EscapeDataString(valid), out target) != profile || target != valid) failures++;
                if (DesktopConfig.SameOrigin(profile.url, "https://example.invalid/")) failures++;
                if (DesktopConfig.SameOrigin(profile.url, "file:///C:/Windows/win.ini")) failures++;
                if (DesktopConfig.SameOrigin(profile.url, "javascript:alert(1)")) failures++;
                if (DesktopConfig.SameOrigin(profile.url, profile.url.Replace("://", "://user@"))) failures++;
            }
            foreach (var malicious in new[] { "pngregulatory://open/?url=https%3A%2F%2Fevil.invalid%2F", "pngregulatory://wrong/?url=x", "https://example.invalid/", "pngregulatory://open/?url=file%3A%2F%2F%2FC%3A%2FWindows%2Fwin.ini" })
            {
                try { string target; config.ResolveLink(malicious, out target); failures++; }
                catch (InvalidOperationException) { }
            }
            if (DesktopWindow.WorkspacePath("platform") != "") failures++;
            if (DesktopWindow.WorkspacePath("correspondence") != "correspondence/sign-in/") failures++;
            foreach (var id in new[] { "platform", "medical", "nursing", "correspondence" })
                if (String.IsNullOrEmpty(DesktopWindow.WorkspaceLabel(id))) failures++;
            try { DesktopWindow.WorkspacePath("unknown"); failures++; } catch (InvalidOperationException) { }
            File.WriteAllText(Path.Combine(AppDomain.CurrentDomain.BaseDirectory, "self-test-result.txt"),
                failures == 0 ? "PASS: configured links accepted; unapproved origins, schemes, credentials and malformed links rejected." : "FAIL: " + failures);
            return failures == 0 ? 0 : 1;
        }
    }

    public sealed class ToolbarButton : Button
    {
        private bool hovered;
        private bool pressed;

        public ToolbarButton()
        {
            SetStyle(ControlStyles.UserPaint | ControlStyles.AllPaintingInWmPaint |
                     ControlStyles.OptimizedDoubleBuffer | ControlStyles.ResizeRedraw, true);
            AutoSize = true;
            MinimumSize = new Size(84, 38);
            Padding = new Padding(14, 6, 14, 6);
            Margin = new Padding(0, 0, 8, 0);
            Font = new Font("Segoe UI", 10, FontStyle.Bold);
            UseVisualStyleBackColor = false;
            UseMnemonic = false;
            BackColor = Color.White;
            ForeColor = Color.FromArgb(24, 50, 74);
            FlatStyle = FlatStyle.Flat;
        }

        protected override void OnPaint(PaintEventArgs e)
        {
            Color background = !Enabled ? Color.FromArgb(230, 236, 242) :
                pressed ? Color.FromArgb(193, 216, 240) :
                hovered ? Color.FromArgb(222, 237, 252) : Color.White;
            Color foreground = Enabled ? Color.FromArgb(24, 50, 74) : Color.FromArgb(77, 94, 111);
            e.Graphics.Clear(background);
            using (var border = new Pen(Color.FromArgb(174, 192, 208)))
                e.Graphics.DrawRectangle(border, 0, 0, Width - 1, Height - 1);
            TextRenderer.DrawText(e.Graphics, Text, Font, ClientRectangle, foreground,
                TextFormatFlags.HorizontalCenter | TextFormatFlags.VerticalCenter |
                TextFormatFlags.SingleLine | TextFormatFlags.NoPrefix);
            if (Focused && ShowFocusCues)
                ControlPaint.DrawFocusRectangle(e.Graphics, Rectangle.Inflate(ClientRectangle, -4, -4), foreground, background);
        }

        protected override void OnMouseEnter(EventArgs e) { hovered = true; Invalidate(); base.OnMouseEnter(e); }
        protected override void OnMouseLeave(EventArgs e) { hovered = false; pressed = false; Invalidate(); base.OnMouseLeave(e); }
        protected override void OnMouseDown(MouseEventArgs e) { pressed = e.Button == MouseButtons.Left; Invalidate(); base.OnMouseDown(e); }
        protected override void OnMouseUp(MouseEventArgs e) { pressed = false; Invalidate(); base.OnMouseUp(e); }
        protected override void OnKeyDown(KeyEventArgs e) { if (e.KeyCode == Keys.Space) { pressed = true; Invalidate(); } base.OnKeyDown(e); }
        protected override void OnKeyUp(KeyEventArgs e) { pressed = false; Invalidate(); base.OnKeyUp(e); }
        protected override void OnEnabledChanged(EventArgs e) { pressed = false; Invalidate(); base.OnEnabledChanged(e); }
        protected override void OnGotFocus(EventArgs e) { Invalidate(); base.OnGotFocus(e); }
        protected override void OnLostFocus(EventArgs e) { pressed = false; Invalidate(); base.OnLostFocus(e); }
    }

    public sealed class DesktopWindow : Form
    {
        private readonly DesktopConfig config;
        private readonly ServerProfile profile;
        private readonly string workspace;
        private readonly string initialUrl;
        private readonly WebView2 browser = new WebView2();
        private readonly Label status = new Label();
        private readonly Panel failure = new Panel();
        private readonly Button back = new ToolbarButton();
        private readonly Button reload = new ToolbarButton();

        public DesktopWindow(DesktopConfig config, ServerProfile profile, string workspace, string target)
        {
            this.config = config; this.profile = profile; this.workspace = workspace;
            initialUrl = target ?? LoginUrl();
            Text = WorkspaceLabel(workspace) + " | " + profile.name;
            Width = 1360; Height = 900; MinimumSize = new Size(900, 600);
            StartPosition = FormStartPosition.CenterScreen;
            AutoScaleDimensions = new SizeF(96, 96);
            AutoScaleMode = AutoScaleMode.Dpi;
            Font = new Font("Segoe UI", 10);
            BackColor = Color.FromArgb(243, 245, 244);
            var iconFile = Path.Combine(AppDomain.CurrentDomain.BaseDirectory, "platform.ico");
            if (File.Exists(iconFile)) Icon = new Icon(iconFile);
            var toolbar = new FlowLayoutPanel { Dock = DockStyle.Top, AutoSize = true,
                AutoSizeMode = AutoSizeMode.GrowAndShrink, MinimumSize = new Size(0, 62),
                Padding = new Padding(12), WrapContents = true, BackColor = Color.FromArgb(24, 50, 74) };
            back.Text = "Back"; back.Enabled = false; back.Click += (s, e) => { if (browser.CanGoBack) browser.GoBack(); };
            reload.Text = "Reload"; reload.Enabled = false; reload.Click += (s, e) => { failure.Visible = false; browser.Reload(); };
            var home = new ToolbarButton { Text = "Workspace" };
            home.Click += (s, e) => { if (browser.CoreWebView2 != null) browser.CoreWebView2.Navigate(LoginUrl()); };
            var servers = new ComboBox { DropDownStyle = ComboBoxStyle.DropDownList, Width = 245,
                Font = new Font("Segoe UI", 10), BackColor = Color.White,
                ForeColor = Color.FromArgb(24, 50, 74), Margin = new Padding(0, 6, 8, 0),
                AccessibleName = "Server connection" };
            foreach (var server in config.profiles) servers.Items.Add(server);
            servers.SelectedItem = profile;
            servers.SelectionChangeCommitted += (s, e) => {
                var next = (ServerProfile)servers.SelectedItem;
                if (next != profile) new DesktopWindow(config, next, workspace, null).Show();
                servers.SelectedItem = profile;
            };
            var workspaces = new ComboBox { DropDownStyle = ComboBoxStyle.DropDownList, Width = 195,
                Font = new Font("Segoe UI", 10), AccessibleName = "Platform workspace", Margin = new Padding(0, 6, 8, 0) };
            string[] workspaceIds = { "platform", "nursing", "medical", "correspondence" };
            foreach (var id in workspaceIds) workspaces.Items.Add(WorkspaceLabel(id));
            workspaces.SelectedIndex = Array.IndexOf(workspaceIds, workspace);
            workspaces.SelectionChangeCommitted += (s, e) => {
                var nextWorkspace = workspaceIds[workspaces.SelectedIndex];
                if (nextWorkspace != workspace) new DesktopWindow(config, profile, nextWorkspace, null).Show();
                workspaces.SelectedIndex = Array.IndexOf(workspaceIds, workspace);
            };
            var external = new ToolbarButton { Text = "Open in browser" };
            external.Click += (s, e) => { if (browser.Source != null) OpenExternal(browser.Source.ToString()); };
            toolbar.Controls.AddRange(new Control[] { back, reload, home, servers, workspaces, external });
            status.Dock = DockStyle.Bottom; status.Height = 28; status.Padding = new Padding(8, 5, 0, 0);
            status.Text = "Connecting to " + profile.url;
            browser.Dock = DockStyle.Fill;
            failure.Dock = DockStyle.Fill; failure.BackColor = BackColor; failure.Visible = false;
            var message = new Label { Dock = DockStyle.Top, Height = 150, Padding = new Padding(35), Font = new Font("Segoe UI", 13),
                Text = "Cannot reach " + profile.name + ".\r\nConnect to the building LAN / PC hotspot, or connect Tailscale for Docker access.\r\nThen select Reload. Unsaved forms are not stored offline." };
            failure.Controls.Add(message);
            Controls.Add(browser); Controls.Add(failure); Controls.Add(toolbar); Controls.Add(status);
            Shown += async (s, e) => await InitializeBrowser();
            FormClosed += (s, e) => browser.Dispose();
        }

        public static string WorkspaceLabel(string id)
        {
            switch (id) {
                case "platform": return "NDOH Platform";
                case "medical": return "Medical Board";
                case "nursing": return "Nursing Council";
                case "correspondence": return "Secure Correspondence";
                default: throw new InvalidOperationException("Unknown workspace.");
            }
        }
        public static string WorkspacePath(string id)
        {
            switch (id) {
                case "platform": return "";
                case "medical": return "accounts/medical-board/staff/login/";
                case "nursing": return "accounts/nursing-council/staff/login/";
                case "correspondence": return "correspondence/sign-in/";
                default: throw new InvalidOperationException("Unknown workspace.");
            }
        }

        private string LoginUrl()
        {
            return profile.url + WorkspacePath(workspace);
        }

        private async Task InitializeBrowser()
        {
            try
            {
                string userData = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
                    "PNGRegulatoryDesktop", "BrowserData", profile.id);
                var environment = await CoreWebView2Environment.CreateAsync(null, userData);
                await browser.EnsureCoreWebView2Async(environment);
                browser.CoreWebView2.Settings.AreHostObjectsAllowed = false;
                browser.CoreWebView2.Settings.IsWebMessageEnabled = false;
                browser.CoreWebView2.Settings.AreDevToolsEnabled = false;
                browser.CoreWebView2.Settings.IsPasswordAutosaveEnabled = false;
                browser.CoreWebView2.Settings.IsGeneralAutofillEnabled = false;
                browser.CoreWebView2.Settings.UserAgent += " PNGRegulatoryDesktop/1.0";
                browser.CoreWebView2.PermissionRequested += (s, e) => e.State = CoreWebView2PermissionState.Deny;
                browser.CoreWebView2.NavigationStarting += (s, e) => {
                    if (!DesktopConfig.SameOrigin(profile.url, e.Uri))
                    {
                        e.Cancel = true;
                        if (e.IsUserInitiated) OpenExternal(e.Uri);
                    }
                    else { failure.Visible = false; status.Text = "Loading " + profile.name + "..."; }
                };
                browser.CoreWebView2.NewWindowRequested += (s, e) => {
                    e.Handled = true;
                    if (DesktopConfig.SameOrigin(profile.url, e.Uri)) new DesktopWindow(config, profile, workspace, e.Uri).Show();
                    else if (e.IsUserInitiated) OpenExternal(e.Uri);
                };
                browser.CoreWebView2.HistoryChanged += (s, e) => back.Enabled = browser.CanGoBack;
                browser.CoreWebView2.NavigationCompleted += (s, e) => {
                    if (!e.IsSuccess && e.WebErrorStatus != CoreWebView2WebErrorStatus.OperationCanceled)
                    {
                        failure.Visible = true; failure.BringToFront();
                        status.Text = "Connection unavailable | " + profile.url;
                    }
                    else status.Text = profile.name + " | " + profile.url;
                };
                browser.CoreWebView2.ProcessFailed += (s, e) => { status.Text = "Browser interrupted. Close and reopen this desktop window."; };
                reload.Enabled = true;
                browser.CoreWebView2.Navigate(initialUrl);
            }
            catch (Exception error)
            {
                status.Text = "Desktop browser could not start.";
                MessageBox.Show("Install Microsoft Edge WebView2 Evergreen Runtime, then reopen the app.\r\n\r\n" + error.Message,
                    "Desktop startup", MessageBoxButtons.OK, MessageBoxIcon.Information);
            }
        }

        private static void OpenExternal(string address)
        {
            Uri uri;
            if (!Uri.TryCreate(address, UriKind.Absolute, out uri) || !DesktopConfig.SafeWebUri(uri)) return;
            try { Process.Start(new ProcessStartInfo(uri.AbsoluteUri) { UseShellExecute = true }); }
            catch (Exception error) { MessageBox.Show(error.Message, "Open browser"); }
        }
    }
}
