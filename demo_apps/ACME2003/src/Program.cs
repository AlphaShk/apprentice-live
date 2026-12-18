namespace AcmeBM2003;

// Command line switches (also accepted with - or --):
//   /reset      restore the demo database before starting
//   /nologin    skip splash screen and login dialog (automation runs)
//   /classic    Windows 2000 look: no visual styles, gray toolbars
//   /zoom:N     scale the whole UI to N percent on top of the Windows scaling
//               (layout testing, or a bigger picture on a projector)
public static class Program
{
    [STAThread]
    public static void Main(string[] args)
    {
        bool reset = false, noLogin = false;
        foreach (string a in args)
        {
            string s = a.TrimStart('/', '-').ToLowerInvariant();
            if (s == "reset") reset = true;
            else if (s == "nologin") noLogin = true;
            else if (s == "classic") Ui.Classic = true;
            else if (s.StartsWith("zoom:") && int.TryParse(s[5..], out int pct))
                Ui.Zoom = Math.Clamp(pct, 50, 300) / 100f;
        }

        Application.SetHighDpiMode(HighDpiMode.PerMonitorV2);
        if (!Ui.Classic) Application.EnableVisualStyles();
        Application.SetCompatibleTextRenderingDefault(false);
        Ui.Init();

        if (reset) Store.Reset(); else Store.Load();

        if (!noLogin)
        {
            using (var splash = new SplashForm()) splash.ShowDialog();
            using var login = new LoginForm();
            if (login.ShowDialog() != DialogResult.OK) return;
        }
        Application.Run(new MainForm());
    }
}
