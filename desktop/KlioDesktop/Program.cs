using System.Diagnostics;
using System.Net;
using System.Net.Sockets;
using System.Security.Cryptography;
using System.Text;
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.WinForms;

namespace KlioDesktop;
static class Program
{
    internal static string Home = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "KlioDesktop");
    internal static string Package = AppContext.BaseDirectory;
    [STAThread]
    static int Main(string[] args)
    {
        if (args.Length == 2 && args[0] == "--self-test")
        {
            try { SelfTest.Run().GetAwaiter().GetResult(); File.WriteAllText(args[1], "PASS Windows runtime, local server, login, private data isolation, exact panel resources", Encoding.UTF8); return 0; }
            catch(Exception ex) { File.WriteAllText(args[1], "FAIL "+ex.GetType().Name+": "+ex.Message); return 1; }
        }
        ApplicationConfiguration.Initialize();
        try
        {
            Directory.CreateDirectory(Home);
            using var mutex = new Mutex(true, "Local\\KlioDesktop-5.3", out var first);
            if (!first) { MessageBox.Show("КЛИО уже запущено."); return 0; }
            using var chooser = new StartDialog();
            if (chooser.ShowDialog() != DialogResult.OK) return 0;
            bool local=chooser.Local;
            using var host=local ? new LocalHost(Path.Combine(Home,"Test-5.3")) : null;
            if(host!=null)
            {
                if(!host.Initialized)
                {
                    using var setup=new PasswordDialog();
                    if(setup.ShowDialog()!=DialogResult.OK)return 0;
                    host.Initialize(setup.Password);
                }
                host.Start().GetAwaiter().GetResult();
            }
            Application.Run(new PanelWindow(host));
            return 0;
        }
        catch(Exception ex) { MessageBox.Show("Не удалось запустить КЛИО. "+ex.Message,"КЛИО",MessageBoxButtons.OK,MessageBoxIcon.Error);return 1; }
    }
}
sealed class StartDialog : Form
{
    public bool Local {get;private set;}
    public StartDialog()
    {
        Text="КЛИО — запуск"; Width=510;Height=275;StartPosition=FormStartPosition.CenterScreen;
        FormBorderStyle=FormBorderStyle.FixedDialog;MaximizeBox=false;MinimizeBox=false;
        var layout=new TableLayoutPanel{Dock=DockStyle.Fill,Padding=new Padding(20),RowCount=4,ColumnCount=1};
        layout.Controls.Add(new Label{Text="Выберите режим работы",AutoSize=true,Font=new Font("Segoe UI",16,FontStyle.Bold)});
        layout.Controls.Add(new Label{Text="Тестовый режим использует отдельные демонстрационные данные. Рабочий сайт не затрагивается.",AutoSize=true,MaximumSize=new Size(440,0)});
        var local=new Button{Text="Локальная админ-панель (без интернета)",AutoSize=true,Dock=DockStyle.Top};
        var remote=new Button{Text="Экспериментальный сервер Timeweb",AutoSize=true,Dock=DockStyle.Top};
        local.Click+=(s,e)=>{Local=true;DialogResult=DialogResult.OK;};remote.Click+=(s,e)=>{Local=false;DialogResult=DialogResult.OK;};
        layout.Controls.Add(local);layout.Controls.Add(remote);Controls.Add(layout);
    }
}
sealed class PasswordDialog : Form
{
    readonly TextBox box=new(){UseSystemPasswordChar=true,Dock=DockStyle.Top,MaxLength=64};
    public string Password=>box.Text;
    public PasswordDialog()
    {
        Text="Первый локальный запуск"; Width=470;Height=220;StartPosition=FormStartPosition.CenterScreen;FormBorderStyle=FormBorderStyle.FixedDialog;
        var p=new FlowLayoutPanel{Dock=DockStyle.Fill,Padding=new Padding(16),FlowDirection=FlowDirection.TopDown,WrapContents=false};
        p.Controls.Add(new Label{Text="Логин: local-owner. Создайте отдельный тестовый пароль (12–64 латинских символов/цифр). Не используйте рабочий пароль.",AutoSize=true,MaximumSize=new Size(410,0)});
        box.Width=400;p.Controls.Add(box);var ok=new Button{Text="Создать тестовую базу",AutoSize=true};
        ok.Click+=(s,e)=>{if(box.Text.Length<12||box.Text.Any(c=>c<33||c>126)){MessageBox.Show("Введите минимум 12 печатных ASCII-символов без пробелов.");return;}DialogResult=DialogResult.OK;};
        p.Controls.Add(ok);Controls.Add(p);AcceptButton=ok;
    }
}
sealed class LocalHost : IDisposable
{
    readonly string root,site,php,router,seed;
    Process? server;
    public string Secret {get;}=Convert.ToHexString(RandomNumberGenerator.GetBytes(32));
    public Uri Origin {get;private set;}=new("http://127.0.0.1:1/");
    public bool Initialized=>File.Exists(Path.Combine(site,"api","data","access-state.json"));
    public LocalHost(string root)
    {
        this.root=root;site=Path.Combine(root,"site");php=Path.Combine(Program.Package,"php","php.exe");
        router=Path.Combine(Program.Package,"local","router.php");seed=Path.Combine(Program.Package,"local","seed.php");
        Directory.CreateDirectory(root);
        if(!Directory.Exists(site))
        {
            string temp=site+".new";
            if(Directory.Exists(temp))Directory.Delete(temp,true);
            CopyTree(Path.Combine(Program.Package,"site"),temp);Directory.Move(temp,site);
        }
        Directory.CreateDirectory(Path.Combine(site,"api","data"));
        Directory.CreateDirectory(Path.Combine(root,"sessions"));
    }
    static void CopyTree(string src,string dest)
    {
        Directory.CreateDirectory(dest);
        foreach(var f in Directory.GetFiles(src))File.Copy(f,Path.Combine(dest,Path.GetFileName(f)));
        foreach(var d in Directory.GetDirectories(src))CopyTree(d,Path.Combine(dest,Path.GetFileName(d)));
    }
    ProcessStartInfo PhpInfo()
    {
        var p=new ProcessStartInfo(php){WorkingDirectory=site,UseShellExecute=false,CreateNoWindow=true};
        foreach(string a in new[]{"-n","-d","extension_dir="+Path.Combine(Program.Package,"php","ext"),"-d","extension=mbstring","-d","extension=pdo_sqlite","-d","session.save_path="+Path.Combine(root,"sessions"),"-d","allow_url_fopen=0","-d","display_errors=0","-d","date.timezone=Europe/Moscow"})p.ArgumentList.Add(a);
        p.Environment["KLIO_LOCAL_ROOT"]=site;
        p.Environment["KLIO_LOCAL_SECRET"]=Secret;
        p.Environment["KLIO_STAGING_PUSH_ENABLED"]="0";
        p.Environment["KLIO_LOYALTY_TEST"]="1";
        p.Environment["KLIO_CLIENT_TEST"]="1";
        return p;
    }
    public void Initialize(string password)
    {
        if(Initialized)return;
        var p=PhpInfo();p.ArgumentList.Add(seed);p.RedirectStandardInput=true;
        using var child=Process.Start(p)??throw new Exception("Не удалось создать тестовые данные.");
        child.StandardInput.Write(password);child.StandardInput.Close();
        if(!child.WaitForExit(20000)){child.Kill(true);throw new Exception("Создание тестовой базы не завершилось.");}
        if(child.ExitCode!=0||!Initialized)throw new Exception("Не удалось подготовить локальную базу.");
    }
    public async Task Start()
    {
        for(int attempt=0;attempt<3;attempt++)
        {
            var listener=new TcpListener(IPAddress.Loopback,0);listener.Start();int port=((IPEndPoint)listener.LocalEndpoint).Port;listener.Stop();
            Origin=new Uri($"http://127.0.0.1:{port}/");
            var p=PhpInfo();p.ArgumentList.Add("-S");p.ArgumentList.Add($"127.0.0.1:{port}");p.ArgumentList.Add("-t");p.ArgumentList.Add(site);p.ArgumentList.Add(router);
            server=Process.Start(p)??throw new Exception("PHP не запускается.");
            using var client=new HttpClient{Timeout=TimeSpan.FromSeconds(1)};client.DefaultRequestHeaders.Add("X-Klio-Local",Secret);
            for(int i=0;i<30&&!server.HasExited;i++)
            {
                try{if(await client.GetStringAsync(new Uri(Origin,"/__klio_health")).ConfigureAwait(false)=="klio-local-ok")return;}catch(HttpRequestException){}catch(TaskCanceledException){}
                await Task.Delay(150).ConfigureAwait(false);
            }
            Dispose();
        }
        throw new Exception("Не удалось запустить локальный PHP. Проверьте комплект приложения и Microsoft Visual C++ Runtime.");
    }
    public void Dispose(){if(server!=null){try{if(!server.HasExited){server.Kill(true);server.WaitForExit(3000);}}catch{}server.Dispose();server=null;}}
}
sealed class PanelWindow : Form
{
    readonly LocalHost? local;
    readonly WebView2 view=new(){Dock=DockStyle.Fill};
    readonly Uri origin;
    public PanelWindow(LocalHost? local)
    {
        this.local=local;origin=local?.Origin??new Uri("https://test.ca904736.tw1.ru/");
        Text=local!=null?"КЛИО — Управление салоном [ЛОКАЛЬНЫЙ ТЕСТ]":"КЛИО — Управление салоном [ТЕСТОВЫЙ СЕРВЕР]";
        StartPosition=FormStartPosition.CenterScreen;Width=1280;Height=850;MinimumSize=new Size(800,560);WindowState=FormWindowState.Maximized;
        var icon=Path.Combine(Program.Package,"site","favicon.ico");if(File.Exists(icon)){try{Icon=new Icon(icon);}catch{}}
        Controls.Add(view);Shown+=async(s,e)=>await Init();
    }
    bool Allowed(string url)
    {
        return Uri.TryCreate(url,UriKind.Absolute,out var u)&&u.Scheme==origin.Scheme&&u.Host==origin.Host&&u.Port==origin.Port&&string.IsNullOrEmpty(u.UserInfo);
    }
    async Task Init()
    {
        try
        {
            string profile=Path.Combine(Program.Home,local!=null?"WebView-Local":"WebView-Staging");
            var env=await CoreWebView2Environment.CreateAsync(null,profile);
            await view.EnsureCoreWebView2Async(env);
            var core=view.CoreWebView2;
            core.Settings.AreDevToolsEnabled=false;core.Settings.AreHostObjectsAllowed=false;
            core.Settings.IsWebMessageEnabled=false;
            core.NavigationStarting+=(s,e)=>{if(!Allowed(e.Uri))e.Cancel=true;};
            core.NewWindowRequested+=(s,e)=>{e.Handled=true;if(Allowed(e.Uri))core.Navigate(e.Uri);};
            core.PermissionRequested+=(s,e)=>{if(local!=null)e.State=CoreWebView2PermissionState.Deny;};
            if(local!=null)
            {
                core.AddWebResourceRequestedFilter("*",CoreWebView2WebResourceContext.All);
                core.WebResourceRequested+=(s,e)=>{
                    if(Allowed(e.Request.Uri))e.Request.Headers.SetHeader("X-Klio-Local",local.Secret);
                    else if(Uri.TryCreate(e.Request.Uri,UriKind.Absolute,out var u)&&u.Scheme is "http" or "https" or "ws" or "wss")
                        e.Response=env.CreateWebResourceResponse(null,403,"Offline test","");
                };
            }
            core.Navigate(new Uri(origin,"/admin/index.php").AbsoluteUri);
        }
        catch(Exception ex){MessageBox.Show("WebView2 недоступен. Для запуска нужен установленный Microsoft Edge WebView2 Runtime.\n"+ex.Message,"КЛИО");Close();}
    }
}
static class SelfTest
{
    public static async Task Run()
    {
        string root=Path.Combine(Path.GetTempPath(),"KlioDesktop-test-"+Guid.NewGuid().ToString("N"));
        try{
            using var host=new LocalHost(root);
            string pw=Convert.ToHexString(RandomNumberGenerator.GetBytes(18));host.Initialize(pw);await host.Start();
            using var handler=new HttpClientHandler{CookieContainer=new CookieContainer(),AllowAutoRedirect=true};
            using var c=new HttpClient(handler){BaseAddress=host.Origin};c.DefaultRequestHeaders.Add("X-Klio-Local",host.Secret);
            string html=await c.GetStringAsync("admin/index.php");
            var csrf=System.Text.RegularExpressions.Regex.Match(html,"name=\"csrf\" value=\"([^\"]+)\"").Groups[1].Value;
            if(csrf.Length<16)throw new Exception("Login form missing.");
            var r=await c.PostAsync("admin/index.php",new FormUrlEncodedContent(new Dictionary<string,string>{{"action","login"},{"login","local-owner"},{"password",pw},{"csrf",csrf}}));
            if(!r.IsSuccessStatusCode)throw new Exception("Login failed.");
            string panel=await c.GetStringAsync("admin/index.php?p=leads");
            string profile=await c.GetStringAsync("admin/index.php?p=client&kind=lead&id=klio-local-demo");
            if(!profile.Contains("Скидка 20%")||!profile.Contains("Тестовый клиент"))throw new Exception("Local customer profile or coupon missing.");
            if(!panel.Contains("data-client-profile")||!panel.Contains("Тестовый клиент"))throw new Exception("Panel fixture missing.");
            if(!(await c.GetStringAsync("manage/manage.js")).Contains("function openCard("))throw new Exception("Management asset missing.");
            if((await c.GetAsync("api/data/access-state.json")).StatusCode!=HttpStatusCode.Forbidden)throw new Exception("Private file exposed.");
            using var outsider=new HttpClient{BaseAddress=host.Origin};
            if((await outsider.GetAsync("admin/index.php")).StatusCode!=HttpStatusCode.Forbidden)throw new Exception("Local guard failed.");
            if((await outsider.GetAsync("api/lead.php")).StatusCode!=HttpStatusCode.Forbidden)throw new Exception("Local API guard failed.");
        }finally{try{Directory.Delete(root,true);}catch{}}
    }
}
