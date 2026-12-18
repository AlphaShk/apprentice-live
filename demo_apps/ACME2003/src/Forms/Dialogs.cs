namespace AcmeBM2003;

public class SplashForm : AppForm
{
    private static readonly string[] Steps =
    {
        "Loading configuration...", "Connecting to SRV01...", "Opening database ACME_PROD...",
        "Checking licenses...", "Loading modules...", "Starting user interface..."
    };
    private readonly System.Windows.Forms.Timer timer = new() { Interval = 330 };
    private int step;

    public SplashForm()
    {
        Text = Ui.MsgTitle;
        FormBorderStyle = FormBorderStyle.None;
        StartPosition = FormStartPosition.CenterScreen;
        ClientSize = new Size(460, 270);
        DoubleBuffered = true;
        EndInit();
        Cursor = Cursors.AppStarting;
        timer.Tick += (_, _) =>
        {
            if (++step >= Steps.Length) { timer.Dispose(); Close(); }
            else Invalidate();
        };
        Shown += (_, _) => timer.Start();
    }

    protected override void OnPaint(PaintEventArgs e)
    {
        Graphics g = e.Graphics;
        float k = ClientSize.Width / 460f;
        g.SmoothingMode = System.Drawing.Drawing2D.SmoothingMode.AntiAlias;
        Theme.Gradient(g, ClientRectangle, Theme.HeadTop, Theme.HeadBottom);
        g.ScaleTransform(k, k);
        var state = g.Save();
        g.TranslateTransform(28, 46); g.ScaleTransform(4.4f, 4.4f);
        Icons.Draw(g, "logo");
        g.Restore(state);
        g.DrawRectangle(Pens.White, 28, 46, 71, 71);
        using var big = new Font("Tahoma", 25, FontStyle.Bold, GraphicsUnit.Pixel);
        using var mid = new Font("Tahoma", 15, GraphicsUnit.Pixel);
        using var small = new Font("Tahoma", 11, GraphicsUnit.Pixel);
        using var pale = new SolidBrush(Theme.Light);
        g.DrawString("ACME", big, Brushes.White, 114, 42);
        g.DrawString("Business Manager", big, Brushes.White, 114, 70);
        g.DrawString("2003", mid, Brushes.Gold, 116, 102);
        g.DrawString($"Version {Ui.Version} (Build 1187)", small, pale, 26, 156);
        g.DrawString("Licensed to: ACME Distribution GmbH", small, pale, 26, 172);
        g.DrawString("Copyright (c) 1998-2003 ACME Software", small, pale, 26, 188);
        g.DrawString(Steps[Math.Min(step, Steps.Length - 1)], small, Brushes.White, 26, 220);
        using var frame = new Pen(Theme.Light);
        g.DrawRectangle(frame, 28, 238, 404, 11);
        for (int i = 0; i < 40 * (step + 1) / Steps.Length; i++) g.FillRectangle(Brushes.Gold, 30 + i * 10, 240, 8, 8);
    }
}

public class LoginForm : DialogForm
{
    private readonly TextBox txtUser = new() { Text = "ADMIN", MaxLength = 12, CharacterCasing = CharacterCasing.Upper };
    private readonly TextBox txtPassword = new() { UseSystemPasswordChar = true, MaxLength = 20 };
    private readonly ComboBox cboClient = new() { DropDownStyle = ComboBoxStyle.DropDownList };
    private readonly ComboBox cboDatabase = new() { DropDownStyle = ComboBoxStyle.DropDownList };

    public LoginForm() : base("Log On - ACME Business Manager")
    {
        ShowInTaskbar = true;
        StartPosition = FormStartPosition.CenterScreen;
        ClientSize = new Size(350, 250);
        TableLayoutPanel root = Ui.Rows(4, 2);
        root.Controls.Add(new Banner("ACME Business Manager 2003", "Please log on."), 0, 0);

        TableLayoutPanel t = Ui.Fields(Ui.Auto(), Ui.Pct(100));
        t.Padding = new Padding(14, 8, 14, 0);
        cboClient.Items.Add("100");
        cboDatabase.Items.AddRange(new object[] { "ACME_PROD", "ACME_TEST" });
        cboClient.SelectedIndex = cboDatabase.SelectedIndex = 0;
        int row = 0;
        foreach ((string label, Control c) in new (string, Control)[] { ("User", txtUser), ("Password", txtPassword), ("Client", cboClient), ("Database", cboDatabase) })
        {
            c.Anchor = AnchorStyles.Left | AnchorStyles.Right;
            t.Controls.Add(Ui.Label(label), 0, row);
            t.Controls.Add(c, 1, row++);
        }
        root.Controls.Add(t, 0, 1);

        Button ok = Ui.Button("OK", (_, _) => LogOn());
        Button cancel = Ui.Button("Cancel", (_, _) => DialogResult = DialogResult.Cancel);
        root.Controls.Add(Ui.ButtonRow(ok, cancel), 0, 3);
        AcceptButton = ok;
        CancelButton = cancel;
        Controls.Add(root);
        EndInit();
        Shown += (_, _) => { Activate(); txtPassword.Focus(); };
    }

    private void LogOn()
    {
        string error = txtUser.Text.Trim() != "ADMIN" ? "Error 1101: Unknown user or wrong password."
            : cboDatabase.SelectedIndex != 0 ? "Error 1120: Database ACME_TEST on SRV01 is not available."
            : null;
        if (error == null) { DialogResult = DialogResult.OK; return; }
        MessageBox.Show(this, error, Ui.MsgTitle, MessageBoxButtons.OK, MessageBoxIcon.Error);
    }
}

// Blue header strip with the logo.
public class Banner : Control
{
    private readonly string subtitle;

    public Banner(string title, string subtitle)
    {
        Text = title;
        this.subtitle = subtitle;
        Dock = DockStyle.Fill;
        Height = 54;
        Margin = Padding.Empty;
        DoubleBuffered = ResizeRedraw = true;
        TabStop = false;
    }

    protected override void OnPaint(PaintEventArgs e)
    {
        Theme.Gradient(e.Graphics, ClientRectangle, Theme.HeadTop, Theme.HeadBottom);
        int s = Ui.S(this, 32), pad = Ui.S(this, 11);
        e.Graphics.DrawImage(Icons.Get("logo", s), pad, (Height - s) / 2, s, s);
        using var f = new Font(Font.FontFamily, Font.Size * 1.3f, FontStyle.Bold);
        int x = pad * 2 + s;
        TextRenderer.DrawText(e.Graphics, Text, f, new Rectangle(x, 0, Width - x, Height * 3 / 5), Color.White, TextFormatFlags.Bottom | TextFormatFlags.EndEllipsis);
        TextRenderer.DrawText(e.Graphics, subtitle, Font, new Rectangle(x, Height * 3 / 5, Width - x, Height * 2 / 5), Theme.Light, TextFormatFlags.Top | TextFormatFlags.EndEllipsis);
    }
}

public class AboutForm : DialogForm
{
    public AboutForm() : base("About ACME Business Manager")
    {
        ClientSize = new Size(390, 270);
        TableLayoutPanel root = Ui.Rows(3, 1);
        root.Controls.Add(new Banner("ACME Business Manager 2003", $"Version {Ui.Version} (Build 1187)"), 0, 0);
        root.Controls.Add(new Label
        {
            Dock = DockStyle.Fill, Padding = new Padding(12, 10, 12, 0),
            Text = "Copyright (c) 1998-2003 ACME Software\r\nLicensed to: ACME Distribution GmbH\r\nSerial number: ABM-4210-0100-1187\r\n\r\n" +
                   "Licensed modules: Customers, Vendors, Inventory, Sales, Finance, Reports\r\n\r\n" +
                   "Fictional application for demonstration purposes."
        }, 0, 1);
        Button ok = Ui.Button("OK", (_, _) => Close());
        root.Controls.Add(Ui.ButtonRow(ok), 0, 2);
        AcceptButton = CancelButton = ok;
        Controls.Add(root);
        EndInit();
    }
}

// Looks complete, changes nothing.
public class OptionsForm : DialogForm
{
    public OptionsForm() : base("Options")
    {
        ClientSize = new Size(430, 320);
        TableLayoutPanel root = Ui.Rows(2, 0);
        root.Padding = new Padding(6);
        var tabs = new TabControl { Dock = DockStyle.Fill };

        TableLayoutPanel general = Tab(tabs, "General");
        Combo(general, "Language", "English", "Deutsch", "Français");
        Combo(general, "Date format", "DD.MM.YYYY", "MM/DD/YYYY", "YYYY-MM-DD");
        Combo(general, "Start module", "Customers", "Sales Orders", "Open Items");
        Check(general, "Show tooltips", true);
        Check(general, "Confirm before closing the application", false);
        Check(general, "Play sound on error messages", true);

        TableLayoutPanel print = Tab(tabs, "Printing");
        Combo(print, "Default printer", "(none assigned)", "LPT1: Matrix 24-pin");
        Combo(print, "Paper tray", "Automatic", "Tray 1", "Tray 2 (letterhead)");
        Combo(print, "Copies of invoices", "1", "2", "3");
        Check(print, "Print company logo", true);

        TableLayoutPanel mail = Tab(tabs, "E-mail");
        Box(mail, "SMTP server", "mail.acme-distribution.example");
        Box(mail, "Port", "25");
        Box(mail, "Sender address", "invoice@acme-distribution.example");
        Check(mail, "Send invoices as PDF attachment", true);

        TableLayoutPanel db = Tab(tabs, "Database");
        Box(db, "Server", "SRV01");
        Box(db, "Database", "ACME_PROD");
        Box(db, "Timeout (seconds)", "30");
        Check(db, "Nightly backup at 02:00", true);

        root.Controls.Add(tabs, 0, 0);
        Button ok = Ui.Button("OK", (_, _) => Close());
        Button cancel = Ui.Button("Cancel", (_, _) => Close());
        Button apply = Ui.Button("&Apply", null);
        apply.Enabled = false;
        root.Controls.Add(Ui.ButtonRow(ok, cancel, apply), 0, 1);
        AcceptButton = ok;
        CancelButton = cancel;
        Controls.Add(root);
        EndInit();
    }

    private static TableLayoutPanel Tab(TabControl tabs, string title)
    {
        TableLayoutPanel t = Ui.Fields(Ui.Px(130), Ui.Pct(100));
        var page = new TabPage(title);
        page.Controls.Add(t);
        tabs.TabPages.Add(page);
        return t;
    }

    private static void Row(TableLayoutPanel t, string label, Control c)
    {
        c.Anchor = AnchorStyles.Left | AnchorStyles.Right;
        t.Controls.Add(Ui.Label(label), 0, t.RowCount);
        t.Controls.Add(c, 1, t.RowCount++);
    }

    private static void Combo(TableLayoutPanel t, string label, params string[] items)
    {
        var c = new ComboBox { DropDownStyle = ComboBoxStyle.DropDownList };
        c.Items.AddRange(items);
        c.SelectedIndex = 0;
        Row(t, label, c);
    }

    private static void Box(TableLayoutPanel t, string label, string value) => Row(t, label, new TextBox { Text = value });

    private static void Check(TableLayoutPanel t, string text, bool on)
    {
        var c = new CheckBox { Text = text, Checked = on, AutoSize = true };
        t.Controls.Add(c, 0, t.RowCount++);
        t.SetColumnSpan(c, 2);
    }
}
