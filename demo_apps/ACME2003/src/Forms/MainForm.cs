using System.Reflection;

namespace AcmeBM2003;

public class MainForm : AppForm
{
    public static MainForm Instance;

    private readonly ToolStripStatusLabel lblStatus = new("Ready") { Spring = true, TextAlign = ContentAlignment.MiddleLeft };
    private readonly ToolStrip tools = new() { GripStyle = ToolStripGripStyle.Hidden, Font = Ui.Font };
    private readonly MenuStrip menu = new() { Font = Ui.Font };
    private readonly StatusStrip status = new() { Font = Ui.Font };
    private readonly NavigationBar nav;
    private readonly MdiClient desk;
    private int cascade;

    public MainForm()
    {
        Instance = this;
        Text = Ui.AppTitle;
        IsMdiContainer = true;
        desk = Controls.OfType<MdiClient>().First();
        ClientSize = new Size(1180, 720);
        MinimumSize = new Size(760, 580);
        StartPosition = FormStartPosition.CenterScreen;

        nav = new NavigationBar(new NavModule[]
        {
            new("customers", "Customers", new NavLink[] { new("Customer List", "customers", OpenCustomerList), new("New Customer", "customernew", OpenNewCustomer) }),
            new("vendors", "Vendors", new NavLink[] { new("Vendor List", "vendors", OpenVendors) }),
            new("articles", "Articles / Inventory", new NavLink[] { new("Article List", "articles", OpenArticles), new("Inventory Valuation", "reports", () => OpenReport(2)) }),
            new("orders", "Sales Orders", new NavLink[] { new("Order List", "orders", OpenOrders), new("Revenue by Customer", "reports", () => OpenReport(0)) }),
            new("invoices", "Invoices", new NavLink[] { new("Invoice List", "invoices", OpenInvoices) }),
            new("openitems", "Open Items", new NavLink[] { new("Open Item List", "openitems", OpenOpenItems), new("Open Items Aging", "reports", () => OpenReport(1)) }),
            new("reports", "Reports", Reports.All.Select((r, i) => new NavLink(r.Name, "reports", () => OpenReport(i))).ToArray()),
            new("admin", "Administration", new NavLink[] { new("Users", "users", OpenUsers), new("Number Ranges", "numbers", OpenNumberRanges), new("Options", "options", ShowOptions) })
        }) { Dock = DockStyle.Left, Width = 190 };
        var splitter = new Splitter { Dock = DockStyle.Left, Width = 4, MinSize = 120, BackColor = Ui.Classic ? SystemColors.Control : Theme.Bar };

        BuildMenu(splitter);
        BuildToolbar();
        BuildStatusBar();
        Controls.Add(splitter);
        Controls.Add(nav);
        Controls.Add(tools);
        Controls.Add(menu);
        Controls.Add(status);
        MainMenuStrip = menu;

        MdiChildActivate += (_, _) => { if (ActiveMdiChild is AppForm f) nav.Select(f.Module); };
        SetUpDesk();
        EndInit();
        Load += (_, _) =>
        {
            Rectangle area = Screen.FromControl(this).WorkingArea;
            Size = new Size(Math.Min(Width, area.Width), Math.Min(Height, area.Height));
            CenterToScreen();
        };
    }

    // ---------------------------------------------------------------- menu, toolbar, status bar

    private void BuildMenu(Splitter splitter)
    {
        ToolStripMenuItem file = Menu("&File");
        Add(file, "&Reset demo database...", Keys.None, () => OpenModal(OnReset));
        Add(file, "-");
        Add(file, "&Print Setup...");
        Add(file, "&Export to Excel... (not licensed)");
        Add(file, "-");
        Add(file, "E&xit", Keys.Alt | Keys.F4, Close);

        ToolStripMenuItem edit = Menu("&Edit");
        Add(edit, "&Undo", "Ctrl+Z", () => EditBox?.Undo());
        Add(edit, "-");
        Add(edit, "Cu&t", "Ctrl+X", () => EditBox?.Cut());
        Add(edit, "&Copy", "Ctrl+C", () => EditBox?.Copy());
        Add(edit, "&Paste", "Ctrl+V", () => EditBox?.Paste());
        Add(edit, "-");
        Add(edit, "&Find...", Keys.Control | Keys.F, Find);

        ToolStripMenuItem view = Menu("&View");
        Toggle(view, "&Navigation Bar", nav, splitter);
        Toggle(view, "&Toolbar", tools);
        Toggle(view, "&Status Bar", status);
        Add(view, "-");
        Add(view, "&Refresh", Keys.F5, () => (ActiveMdiChild as ListForm)?.Reload());

        ToolStripMenuItem cust = Menu("&Customers");
        Add(cust, "&New Customer...", Keys.Control | Keys.N, OpenNewCustomer);
        Add(cust, "Customer &List", Keys.Control | Keys.L, OpenCustomerList);
        Add(cust, "-");
        Add(cust, "&Search...", Keys.None, () => { OpenCustomerList(); Find(); });
        Add(cust, "&Merge Duplicates... (not licensed)");
        Add(cust, "Online &Credit Check (not licensed)");

        ToolStripMenuItem logistics = Menu("&Logistics");
        Add(logistics, "&Vendors", Keys.Control | Keys.D2, OpenVendors);
        Add(logistics, "&Articles / Inventory", Keys.Control | Keys.D3, OpenArticles);
        Add(logistics, "-");
        Add(logistics, "&Stocktaking (not licensed)");
        Add(logistics, "&Barcode Terminal (not licensed)");

        ToolStripMenuItem sales = Menu("&Sales");
        Add(sales, "Sales &Orders", Keys.Control | Keys.D4, OpenOrders);
        Add(sales, "&Invoices", Keys.Control | Keys.D5, OpenInvoices);
        Add(sales, "Open I&tems", Keys.Control | Keys.D6, OpenOpenItems);
        Add(sales, "-");
        Add(sales, "&Dunning Run (not licensed)");
        Add(sales, "&EDI Interface (not licensed)");

        ToolStripMenuItem rep = Menu("&Reports");
        for (int i = 0; i < Reports.All.Length; i++) { int n = i; Add(rep, Reports.All[i].Name, Keys.None, () => OpenReport(n)); }

        ToolStripMenuItem admin = Menu("&Administration");
        Add(admin, "&Users", Keys.None, OpenUsers);
        Add(admin, "&Number Ranges", Keys.None, OpenNumberRanges);
        Add(admin, "-");
        Add(admin, "&Web Services / API (not licensed)");
        Add(admin, "&Options...", Keys.None, ShowOptions);

        ToolStripMenuItem win = Menu("&Window");
        Add(win, "&Cascade", Keys.None, () => LayoutMdi(MdiLayout.Cascade));
        Add(win, "Tile &Horizontal", Keys.None, () => LayoutMdi(MdiLayout.TileHorizontal));
        Add(win, "Tile &Vertical", Keys.None, () => LayoutMdi(MdiLayout.TileVertical));
        Add(win, "Close &All", Keys.None, () => { foreach (Form f in MdiChildren) f.Close(); });
        menu.MdiWindowListItem = win;

        ToolStripMenuItem help = Menu("&Help");
        Add(help, "&Help Topics (CD-ROM not found)");
        Add(help, "-");
        Add(help, "&About ACME Business Manager...", Keys.None, () => OpenModal(() => { using var f = new AboutForm(); f.ShowDialog(this); }));
    }

    private ToolStripMenuItem Menu(string text)
    {
        var m = new ToolStripMenuItem(text);
        menu.Items.Add(m);
        return m;
    }

    // Without an action the item is disabled; "-" adds a separator.
    private static void Add(ToolStripMenuItem m, string text, Keys keys = Keys.None, Action click = null)
    {
        if (text == "-") { m.DropDownItems.Add(new ToolStripSeparator()); return; }
        var i = new ToolStripMenuItem(text) { ShortcutKeys = keys, Enabled = click != null };
        if (click != null) i.Click += (_, _) => click();
        m.DropDownItems.Add(i);
    }

    // Edit commands: the text boxes handle the keys themselves, the menu only shows them.
    private static void Add(ToolStripMenuItem m, string text, string shortcutText, Action click)
    {
        var i = new ToolStripMenuItem(text) { ShortcutKeyDisplayString = shortcutText };
        i.Click += (_, _) => click();
        m.DropDownItems.Add(i);
    }

    private static void Toggle(ToolStripMenuItem m, string text, params Control[] controls)
    {
        var i = new ToolStripMenuItem(text) { Checked = true, CheckOnClick = true };
        i.CheckedChanged += (_, _) => { foreach (Control c in controls) c.Visible = i.Checked; };
        m.DropDownItems.Add(i);
    }

    private void BuildToolbar()
    {
        Tool("New Customer", "customernew", "Enter a new customer (Ctrl+N)", OpenNewCustomer);
        Tool("Customer List", "customers", "Show all customers (Ctrl+L)", OpenCustomerList);
        tools.Items.Add(new ToolStripSeparator());
        Tool("Articles", "articles", "Articles and stock (Ctrl+3)", OpenArticles);
        Tool("Orders", "orders", "Sales orders (Ctrl+4)", OpenOrders);
        Tool("Invoices", "invoices", "Invoices (Ctrl+5)", OpenInvoices);
        tools.Items.Add(new ToolStripSeparator());
        Tool("Find", "find", "Search in the current list (Ctrl+F)", Find);
        Tool("Refresh", "refresh", "Reload the current list (F5)", () => (ActiveMdiChild as ListForm)?.Reload());
        Tool("Print", "print", "No printer assigned to this workstation", null);
        tools.Items.Add(new ToolStripSeparator());
        Tool("Exit", "exit", "Close the application (Alt+F4)", Close);
        SetToolbarIcons();
    }

    private void Tool(string text, string icon, string tip, Action click)
    {
        var b = new ToolStripButton(text) { Tag = icon, ToolTipText = tip, Enabled = click != null };
        if (click != null) b.Click += (_, _) => click();
        tools.Items.Add(b);
    }

    private void SetToolbarIcons()
    {
        int s = Ui.S(this, 16);
        tools.ImageScalingSize = new Size(s, s);
        foreach (ToolStripItem i in tools.Items) if (i.Tag is string icon) i.Image = Icons.Get(icon, s);
    }

    private void BuildStatusBar()
    {
        status.ShowItemToolTips = true;
        status.Items.Add(lblStatus);
        foreach (string s in new[] { "SRV01 / ACME_PROD", "User: ADMIN", "Client 100", "v" + Ui.Version, DateTime.Today.ToString("dd.MM.yyyy") })
            status.Items.Add(new ToolStripStatusLabel(s) { BorderSides = ToolStripStatusLabelBorderSides.Left, BorderStyle = Border3DStyle.Etched });
    }

    public void SetStatus(string text) => lblStatus.Text = text;

    protected override void OnDpiChanged(DpiChangedEventArgs e)
    {
        base.OnDpiChanged(e);
        SetToolbarIcons();
    }

    // ---------------------------------------------------------------- empty MDI desk

    private void SetUpDesk()
    {
        desk.BackColor = Ui.Classic ? SystemColors.AppWorkspace : Color.FromArgb(144, 160, 192);
        typeof(Control).GetProperty("DoubleBuffered", BindingFlags.Instance | BindingFlags.NonPublic)!.SetValue(desk, true);
        desk.Resize += (_, _) => { KeepChildrenVisible(); desk.Invalidate(); };
        string lastLogin = "Last login: " + DateTime.Today.AddDays(-1).ToString("dd.MM.yyyy") + " 17:42 from WS-0142";
        desk.Paint += (_, e) =>
        {
            if (!Ui.Classic) Theme.Gradient(e.Graphics, desk.ClientRectangle, Color.FromArgb(170, 186, 214), Color.FromArgb(112, 130, 168));
            int s = Ui.S(this, 48), pad = Ui.S(this, 16);
            Rectangle r = desk.ClientRectangle;
            int y = r.Bottom - s - pad;
            e.Graphics.DrawImage(Icons.Get("logo", s), pad, y, s, s);
            TextRenderer.DrawText(e.Graphics, "Welcome, System Administrator", Ui.Heading, new Point(pad + s + pad / 2, y + Ui.S(this, 4)), Color.White);
            TextRenderer.DrawText(e.Graphics, lastLogin, Ui.Font, new Point(pad + s + pad / 2, y + Ui.S(this, 27)), Color.White);
        };
    }

    // ---------------------------------------------------------------- windows

    // When the main window gets smaller, move and shrink the child windows with it.
    private void KeepChildrenVisible()
    {
        if (WindowState == FormWindowState.Minimized) return;
        Size room = desk.ClientSize;
        foreach (Form f in MdiChildren.Where(f => f.WindowState == FormWindowState.Normal))
        {
            if (f.Right <= room.Width && f.Bottom <= room.Height) continue;
            int w = Math.Min(f.Width, room.Width), h = Math.Min(f.Height, room.Height);
            f.Bounds = new Rectangle(Math.Max(0, Math.Min(f.Left, room.Width - w)), Math.Max(0, Math.Min(f.Top, room.Height - h)), w, h);
        }
    }

    private void ShowChild(Form f)
    {
        // Cascade, and never let a window start larger than the visible area.
        if (MdiChildren.Length == 0) cascade = 0;
        int offset = Ui.S(this, 10) + cascade * Ui.S(this, 24);
        cascade = (cascade + 1) % 5;
        f.FormClosed += (_, _) => SetStatus("Ready");
        f.MdiParent = this;
        f.StartPosition = FormStartPosition.Manual;
        f.Location = new Point(offset, offset);
        Size room = desk.ClientSize;
        f.Size = new Size(Math.Min(f.Width, room.Width - offset), Math.Min(f.Height, room.Height - offset));
        f.Show();
        f.Activate();
    }

    // One window per title: bring it to the front if it is already open.
    private void Open(string title, Func<Form> create)
    {
        Form f = MdiChildren.FirstOrDefault(x => x.Text == title);
        if (f == null) { ShowChild(create()); return; }
        if (f.WindowState == FormWindowState.Minimized) f.WindowState = FormWindowState.Normal;
        f.Activate();
    }

    public void ShowCard(Form card)
    {
        // Two open cards for the same customer would overwrite each other.
        Form open = card is CustomerForm c
            ? MdiChildren.OfType<CustomerForm>().FirstOrDefault(x => x.EditingNo == c.EditingNo)
            : MdiChildren.FirstOrDefault(x => x.Text == card.Text);
        if (open == null) { ShowChild(card); return; }
        card.Dispose();
        if (open.WindowState == FormWindowState.Minimized) open.WindowState = FormWindowState.Normal;
        open.Activate();
    }

    public void OpenNewCustomer() => Open("New Customer", () => new CustomerForm());
    public void OpenCustomerList() => Open("Customer List", () => new CustomerListForm());
    private void OpenVendors() => Open("Vendor List", () => new ListForm("Vendor List", "vendors", "vendors", FakeData.VendorTable, r => DetailForm.ForVendor((int)r[0]), "Ctry", "Category"));
    private void OpenArticles() => Open("Article List", () => new ListForm("Article List", "articles", "articles", FakeData.ArticleTable, r => DetailForm.ForArticle((string)r[0]), "Group", "Status"));
    private void OpenOrders() => Open("Sales Order List", () => new ListForm("Sales Order List", "orders", "orders", FakeData.OrderTable, r => DetailForm.ForOrder((int)r[0]), "Status", "Sales Rep."));
    private void OpenInvoices() => Open("Invoice List", () => new ListForm("Invoice List", "invoices", "invoices", FakeData.InvoiceTable, r => DetailForm.ForInvoice((int)r[0], "invoices"), "Status"));
    private void OpenOpenItems() => Open("Open Item List", () => new ListForm("Open Item List", "openitems", "open items", FakeData.OpenItemTable, r => DetailForm.ForInvoice((int)r[0], "openitems"), "Status", "Customer"));
    private void OpenUsers() => Open("User List", () => new ListForm("User List", "admin", "users", FakeData.UserTable, r => DetailForm.ForRow("User " + r[0], r), "Department", "Status"));
    private void OpenNumberRanges() => Open("Number Ranges", () => new ListForm("Number Ranges", "admin", "number ranges", FakeData.NumberRangeTable, r => DetailForm.ForRow("Number Range " + r[0], r)));
    private void OpenReport(int i) => Open("Report: " + Reports.All[i].Name, () => new ReportForm(Reports.All[i].Build()));

    private void ShowOptions() => OpenModal(() => { using var f = new OptionsForm(); f.ShowDialog(this); });

    // Opens a modal dialog after the current click is finished. Otherwise a click that comes
    // from UI Automation would block its caller until the dialog is closed.
    private void OpenModal(Action show) => BeginInvoke(show);

    private void Find()
    {
        if (ActiveMdiChild is not ListForm) OpenCustomerList();
        (ActiveMdiChild as ListForm)?.FocusSearch();
    }

    // Text box with the keyboard focus in the active window, if any.
    private TextBoxBase EditBox
    {
        get
        {
            Control c = ActiveMdiChild?.ActiveControl;
            while (c is ContainerControl k && k.ActiveControl != null) c = k.ActiveControl;
            return c as TextBoxBase;
        }
    }

    private void OnReset()
    {
        if (MessageBox.Show(this,
            "This will restore the demo database (8 customers) and delete all records added since.\r\n\r\nContinue?",
            Ui.MsgTitle, MessageBoxButtons.YesNo, MessageBoxIcon.Question) != DialogResult.Yes) return;
        // Edit cards point at records that are about to disappear.
        foreach (CustomerForm f in MdiChildren.OfType<CustomerForm>().ToList())
            if (f.EditingNo != 0) f.Dispose(); else f.NewRecord();
        CustomerListForm.Highlight = 0;
        Store.Reset();
        SetStatus("Demo database restored.");
    }
}
