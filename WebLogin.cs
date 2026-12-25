// Separate private WebView2 process. Only the parent can use its anonymous pipes.
// A remote document never receives a host object or access to the desktop API.
using System;
using System.IO;
using System.Text;
using System.Threading.Tasks;
using System.Windows.Forms;
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.WinForms;

internal sealed class WebLogin : Form {
    readonly WebView2 browser = new WebView2 { Dock = DockStyle.Fill };
    readonly string profile;
    bool exiting;
    bool navigating = true;
    bool failed;
    bool loginDenied;
    string adapter;

    WebLogin(string folder) {
        profile = folder;
        Text = "独立收发 · 微信网页版扫码登录  |  关闭此窗口将隐藏网页版";
        StartPosition = FormStartPosition.CenterScreen;
        Width = 1030;
        Height = 735;
        ShowInTaskbar = false;
        Opacity = 0;
        Controls.Add(browser);
        FormClosing += (s, e) => {
            if (!exiting && e.CloseReason == CloseReason.UserClosing) {
                e.Cancel = true;
                HidePage();
            }
        };
        Shown += async (s, e) => {
            try { await Serve(); }
            catch { /* Parent handles pipe closure as session loss. */ }
            finally {
                exiting = true;
                browser.Dispose();
                Close();
            }
        };
    }

    void HidePage() { Hide(); ShowInTaskbar = false; }

    void ShowPage() {
#if !LOCAL_FIXTURE
        ShowInTaskbar = true;
        Opacity = 1;
        if (WindowState == FormWindowState.Minimized) WindowState = FormWindowState.Normal;
        Show();
        Activate();
#endif
    }

    static bool Allowed(string url) {
#if LOCAL_FIXTURE
        return url == "about:blank" || url.StartsWith("data:text/html", StringComparison.Ordinal);
#else
        Uri uri;
        if (!Uri.TryCreate(url, UriKind.Absolute, out uri) || uri.Scheme != Uri.UriSchemeHttps
            || !uri.IsDefaultPort || uri.UserInfo != "") return false;
        switch (uri.IdnHost) {
            case "wx.qq.com": case "wx2.qq.com": case "wx8.qq.com":
            case "web.wechat.com": case "web2.wechat.com":
            case "login.weixin.qq.com": return true;
        }
        return false;
#endif
    }

    async Task Serve() {
        var env = await CoreWebView2Environment.CreateAsync(null, profile);
        var options = env.CreateCoreWebView2ControllerOptions();
        options.IsInPrivateModeEnabled = true;
        await browser.EnsureCoreWebView2Async(env, options);
        var core = browser.CoreWebView2;
        var settings = core.Settings;
        settings.AreDevToolsEnabled = false;
        settings.AreHostObjectsAllowed = false;
        settings.IsWebMessageEnabled = false;
        settings.AreDefaultContextMenusEnabled = false;
        settings.AreBrowserAcceleratorKeysEnabled = false;
        settings.IsGeneralAutofillEnabled = false;
        settings.IsPasswordAutosaveEnabled = false;
        settings.AreDefaultScriptDialogsEnabled = false;
        core.ScriptDialogOpening += (s, e) => {
            // The web login page can show a blocking warning and immediately reload.
            // Keep only the category, never the text of a page dialog.
            if (e.Kind == CoreWebView2ScriptDialogKind.Alert) {
                string msg = e.Message ?? "";
                if (System.Text.RegularExpressions.Regex.IsMatch(msg,
                    "不能登[录陆]|无法登[录陆]|限制登[录陆]|不支持.*网页|登[录陆]失败|unable to use wechat|unable to log|not allowed to log",
                    System.Text.RegularExpressions.RegexOptions.IgnoreCase)) loginDenied = true;
                e.Accept();
            }
        };
        core.NewWindowRequested += (s, e) => { e.Handled = true; };
        core.DownloadStarting += (s, e) => { e.Cancel = true; };
        core.PermissionRequested += (s, e) => { e.State = CoreWebView2PermissionState.Deny; };
        core.NavigationStarting += (s, e) => {
            e.Cancel = !Allowed(e.Uri);
            failed = e.Cancel;
            navigating = !e.Cancel;
        };
        core.NavigationCompleted += (s, e) => {
            navigating = false;
            failed = !e.IsSuccess || !Allowed(core.Source);
        };
        core.ProcessFailed += (s, e) => { failed = true; };
        adapter = File.ReadAllText(Path.Combine(AppDomain.CurrentDomain.BaseDirectory, "web_channel.js"), Encoding.UTF8);
#if LOCAL_FIXTURE
        core.NavigateToString(File.ReadAllText(Path.Combine(AppDomain.CurrentDomain.BaseDirectory, "fixture.html"), Encoding.UTF8));
#else
        core.Navigate("https://wx.qq.com/");
#endif
        ShowPage();
        for (;;) {
            string line = await Task.Run(() => Console.ReadLine());
            if (line == null || line == "QUIT") return;
            string response = "{\"ok\":true}";
            if (line == "SHOW") ShowPage();
            else if (line == "HIDE") HidePage();
            else if (loginDenied) response = "{\"state\":\"blocked\"}";
            else if (failed) response = "{\"state\":\"unavailable\"}";
            else if (navigating || !Allowed(core.Source)) response = "{\"state\":\"loading\"}";
            else {
                // Only base64 is interpolated. No data is parsed as a script.
                if (line.Length > 65536 || Convert.ToBase64String(Convert.FromBase64String(line)) != line) return;
                string input = "JSON.parse(new TextDecoder().decode(Uint8Array.from(atob('" + line + "'),c=>c.charCodeAt(0))))";
                response = await core.ExecuteScriptAsync("(" + adapter + "\n)(" + input + ")");
                if (response == null || response == "null") response = "{\"state\":\"incompatible\"}";
            }
            Console.WriteLine(response);
            Console.Out.Flush();
        }
    }

    [STAThread]
    static int Main(string[] args) {
        if (args.Length != 1 || !Console.IsInputRedirected || !Console.IsOutputRedirected) return 2;
        Console.InputEncoding = new UTF8Encoding(false);
        Console.OutputEncoding = new UTF8Encoding(false);
        Application.EnableVisualStyles();
        Application.SetCompatibleTextRenderingDefault(false);
        Application.Run(new WebLogin(args[0]));
        return 0;
    }
}
