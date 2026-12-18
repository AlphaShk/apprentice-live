// =====================================================================
//  ACME Business Manager 2003  -  fictional "legacy" ERP for demos
//
//  Single-file Windows Forms app, written in C# 5 on purpose so it
//  compiles with the csc.exe that ships with every Windows 10/11
//  (see build.bat). No installs, no NuGet, no designer files.
//
//  Data file: %LOCALAPPDATA%\ACME_BM2003\customers.xml
//  Reset:     File > Reset demo database...   or   AcmeBM2003.exe /reset
// =====================================================================
using System;
using System.Collections.Generic;
using System.Drawing;
using System.Globalization;
using System.IO;
using System.Runtime.InteropServices;
using System.Text.RegularExpressions;
using System.Windows.Forms;
using System.Xml.Serialization;

namespace AcmeBM2003
{
    // -----------------------------------------------------------------
    //  Data
    // -----------------------------------------------------------------
    public class Customer
    {
        public int CustNo;
        public string Name1 = "";
        public string Name2 = "";
        public string VatId = "";
        public string Country = "";
        public string Street = "";
        public string Zip = "";
        public string City = "";
        public string Contact = "";
        public string Email = "";
        public string CustSince = "";      // DD.MM.YYYY
        public string PaymentTerms = "";   // N14 / N30 / N60 / PIA
        public decimal CreditLimit;
        public string InvoiceVia = "POST"; // POST / EMAIL
        public bool TaxExempt;
        public string CreatedBy = "ADMIN";
        public string CreatedAt = "";
    }

    [XmlRoot("CustomerMaster")]
    public class CustomerDb
    {
        public int NextCustNo = 10423;
        [XmlElement("Customer")]
        public List<Customer> Customers = new List<Customer>();
    }

    public static class Store
    {
        public static CustomerDb Db = new CustomerDb();
        public static event EventHandler Changed;
        private static readonly XmlSerializer Ser = new XmlSerializer(typeof(CustomerDb));

        public static string DataDir
        {
            get
            {
                return Path.Combine(Environment.GetFolderPath(
                    Environment.SpecialFolder.LocalApplicationData), "ACME_BM2003");
            }
        }

        public static string DataFile
        {
            get { return Path.Combine(DataDir, "customers.xml"); }
        }

        public static void Load()
        {
            if (!File.Exists(DataFile)) { Reset(); return; }
            try
            {
                using (FileStream fs = File.OpenRead(DataFile))
                {
                    Db = (CustomerDb)Ser.Deserialize(fs);
                }
            }
            catch
            {
                Reset();
            }
        }

        public static void Save()
        {
            Directory.CreateDirectory(DataDir);
            using (FileStream fs = File.Create(DataFile))
            {
                Ser.Serialize(fs, Db);
            }
            if (Changed != null) Changed(null, EventArgs.Empty);
        }

        public static void Reset()
        {
            Db = new CustomerDb();
            Db.Customers.AddRange(Seed());
            Db.NextCustNo = 10423;
            Save();
        }

        public static Customer FindByVat(string vat)
        {
            string n = Rules.NormalizeVat(vat);
            foreach (Customer c in Db.Customers)
            {
                if (Rules.NormalizeVat(c.VatId) == n) return c;
            }
            return null;
        }

        private static Customer C(int no, string n1, string n2, string vat, string ctry,
            string street, string zip, string city, string contact, string email,
            string since, string terms, decimal limit, string via)
        {
            Customer c = new Customer();
            c.CustNo = no; c.Name1 = n1; c.Name2 = n2; c.VatId = vat; c.Country = ctry;
            c.Street = street; c.Zip = zip; c.City = city; c.Contact = contact;
            c.Email = email; c.CustSince = since; c.PaymentTerms = terms;
            c.CreditLimit = limit; c.InvoiceVia = via;
            c.CreatedBy = "MIGRATION"; c.CreatedAt = "02.01.2004 08:00";
            return c;
        }

        // Existing customers. 10415 (Weber & Soehne) is duplicated in the demo CSV.
        public static List<Customer> Seed()
        {
            List<Customer> l = new List<Customer>();
            l.Add(C(10415, "Weber & S\u00f6hne KG", "Lager", "DE287341956", "Germany",
                "Bahnhofstra\u00dfe 5", "90402", "N\u00fcrnberg", "Klaus Weber",
                "k.weber@weber-soehne.example", "30.06.2015", "N30", 22000m, "EMAIL"));
            l.Add(C(10416, "Alpenblick Hotelbedarf GmbH", "", "ATU63918274", "Austria",
                "Getreidegasse 21", "5020", "Salzburg", "Maria Huber",
                "m.huber@alpenblick-hotelbedarf.example", "11.04.2012", "N30", 18000m, "POST"));
            l.Add(C(10417, "Meridian Office Supplies Ltd", "", "GB173946285", "United Kingdom",
                "42 Wellington Street", "LS1 4LT", "Leeds", "Oliver Grant",
                "o.grant@meridian-office.example", "02.09.2019", "N30", 15000m, "EMAIL"));
            l.Add(C(10418, "Costa Azul Distribuci\u00f3n S.L.", "", "ESB27394815", "Spain",
                "Avinguda del Port 77", "46023", "Valencia", "Luc\u00eda Ferrer",
                "l.ferrer@costa-azul.example", "17.03.2016", "N60", 30000m, "EMAIL"));
            l.Add(C(10419, "Polderland Agro B.V.", "", "NL812947365B01", "Netherlands",
                "Biltstraat 140", "3572 BK", "Utrecht", "Bram de Vries",
                "b.devries@polderland-agro.example", "23.10.2014", "N14", 12000m, "EMAIL"));
            l.Add(C(10420, "Baltic Amber Trading Sp. z o.o.", "", "PL5842719360", "Poland",
                "ul. D\u0142uga 31", "80-827", "Gda\u0144sk", "Anna Nowak",
                "a.nowak@baltic-amber.example", "05.05.2020", "PIA", 0m, "EMAIL"));
            l.Add(C(10421, "Ferretti Utensili S.r.l.", "Magazzino", "IT07294185631", "Italy",
                "Via dell'Industria 9", "40138", "Bologna", "Giulia Ferretti",
                "g.ferretti@ferretti-utensili.example", "14.02.2011", "N60", 40000m, "POST"));
            l.Add(C(10422, "Morel & Fils SARL", "", "FR19493827156", "France",
                "12 Quai de Rive Neuve", "13007", "Marseille", "Antoine Morel",
                "a.morel@morel-fils.example", "08.12.2017", "N30", 25000m, "EMAIL"));
            return l;
        }
    }

    // -----------------------------------------------------------------
    //  Business rules (also used by the self-test)
    // -----------------------------------------------------------------
    public class CountryInfo
    {
        public string Name;
        public string Prefix;
        public Regex Pattern;
        public CountryInfo(string name, string prefix, string pattern)
        {
            Name = name; Prefix = prefix; Pattern = new Regex(pattern);
        }
    }

    public class CheckResult
    {
        public string Code;      // e.g. "4711"
        public string Message;
        public string Field;     // field to focus, may be null
        public bool IsWarning;
        public CheckResult(string code, string message, string field, bool warning)
        {
            Code = code; Message = message; Field = field; IsWarning = warning;
        }
    }

    public static class Rules
    {
        public const decimal CreditAuthority = 50000m;

        public static readonly List<CountryInfo> Countries = new List<CountryInfo>
        {
            new CountryInfo("Austria",        "AT", @"^ATU\d{8}$"),
            new CountryInfo("Belgium",        "BE", @"^BE[01]\d{9}$"),
            new CountryInfo("Czech Republic", "CZ", @"^CZ\d{8,10}$"),
            new CountryInfo("Denmark",        "DK", @"^DK\d{8}$"),
            new CountryInfo("France",         "FR", @"^FR[0-9A-Z]{2}\d{9}$"),
            new CountryInfo("Germany",        "DE", @"^DE\d{9}$"),
            new CountryInfo("Ireland",        "IE", @"^IE\d{7}[A-Z]{1,2}$"),
            new CountryInfo("Italy",          "IT", @"^IT\d{11}$"),
            new CountryInfo("Netherlands",    "NL", @"^NL\d{9}B\d{2}$"),
            new CountryInfo("Poland",         "PL", @"^PL\d{10}$"),
            new CountryInfo("Spain",          "ES", @"^ES[0-9A-Z]\d{7}[0-9A-Z]$"),
            new CountryInfo("Sweden",         "SE", @"^SE\d{10}01$"),
            new CountryInfo("United Kingdom", "GB", @"^GB(\d{9}|\d{12})$")
        };

        public static readonly string[] Terms =
        {
            "N14 - Net 14 days",
            "N30 - Net 30 days",
            "N60 - Net 60 days",
            "PIA - Payment in advance"
        };

        public static string NormalizeVat(string s)
        {
            return Regex.Replace((s ?? "").ToUpperInvariant(), @"[\s\.\-]", "");
        }

        public static CountryInfo FindCountry(string name)
        {
            foreach (CountryInfo ci in Countries)
            {
                if (ci.Name == name) return ci;
            }
            return null;
        }

        private static bool Empty(string s)
        {
            return s == null || s.Trim().Length == 0;
        }

        private static CheckResult Mandatory(string label, string field)
        {
            return new CheckResult("1002",
                string.Format("Error 1002: Mandatory field '{0}' is empty.", label), field, false);
        }

        // Returns null when the record may be saved.
        public static CheckResult Check(Customer c)
        {
            if (Empty(c.Name1)) return Mandatory("Name 1", "Name1");
            if (Empty(c.VatId)) return Mandatory("Tax ID / VAT", "VatId");
            if (Empty(c.Country)) return Mandatory("Ctry", "Country");
            if (Empty(c.Street)) return Mandatory("Street", "Street");
            if (Empty(c.Zip)) return Mandatory("ZIP", "Zip");
            if (Empty(c.City)) return Mandatory("City", "City");
            if (Empty(c.CustSince)) return Mandatory("Cust. since", "CustSince");
            if (Empty(c.PaymentTerms)) return Mandatory("Pmt. Terms", "PaymentTerms");

            DateTime since;
            if (!DateTime.TryParseExact(c.CustSince, "dd.MM.yyyy", CultureInfo.InvariantCulture,
                DateTimeStyles.None, out since))
            {
                return new CheckResult("3021",
                    "Error 3021: Invalid date in field 'Cust. since'.\r\nExpected format: DD.MM.YYYY",
                    "CustSince", false);
            }
            if (since > DateTime.Today)
            {
                return new CheckResult("3022",
                    "Error 3022: 'Cust. since' cannot be in the future.", "CustSince", false);
            }

            CountryInfo ci = FindCountry(c.Country);
            string vat = NormalizeVat(c.VatId);
            if (ci == null || !ci.Pattern.IsMatch(vat))
            {
                return new CheckResult("4711",
                    string.Format("Error 4711: Invalid tax identification number '{0}' for country {1}.",
                        c.VatId, c.Country), "VatId", false);
            }

            if (c.InvoiceVia == "EMAIL" && Empty(c.Email))
            {
                return new CheckResult("2210",
                    "Error 2210: E-mail address required for invoice dispatch via e-mail.",
                    "Email", false);
            }
            if (!Empty(c.Email) && !Regex.IsMatch(c.Email.Trim(), @"^[^@\s]+@[^@\s]+\.[^@\s]+$"))
            {
                return new CheckResult("2211", "Error 2211: Invalid e-mail address.", "Email", false);
            }

            if (c.CreditLimit > CreditAuthority)
            {
                return new CheckResult("W-0815",
                    string.Format("W-0815: Credit limit {0:N2} EUR exceeds your authority ({1:N2} EUR).\r\n\r\n" +
                        "Supervisor approval required. Record has NOT been saved.",
                        c.CreditLimit, CreditAuthority), "CreditLimit", true);
            }

            Customer dup = Store.FindByVat(c.VatId);
            if (dup != null)
            {
                return new CheckResult("E-1023",
                    string.Format("Error E-1023: Record already exists.\r\n" +
                        "Tax ID {0} is assigned to customer {1} ({2}).",
                        vat, dup.CustNo, dup.Name1), "VatId", false);
            }
            return null;
        }
    }

    // -----------------------------------------------------------------
    //  Main MDI window
    // -----------------------------------------------------------------
    public class MainForm : Form
    {
        public static MainForm Instance;
        private ToolStripStatusLabel lblStatus;
        private CustomerForm customerForm;
        private CustomerListForm listForm;

        public MainForm()
        {
            Instance = this;
            SuspendLayout();
            Font = new Font("Microsoft Sans Serif", 8.25f);
            AutoScaleDimensions = new SizeF(6f, 13f);
            AutoScaleMode = AutoScaleMode.Font;
            Text = "ACME Business Manager 2003";
            IsMdiContainer = true;
            ClientSize = new Size(1000, 680);
            StartPosition = FormStartPosition.CenterScreen;

            // ---- menu
            MenuStrip menu = new MenuStrip();
            menu.RenderMode = ToolStripRenderMode.System;

            ToolStripMenuItem file = new ToolStripMenuItem("&File");
            file.DropDownItems.Add(Item("&Reset demo database...", Keys.None, OnReset));
            file.DropDownItems.Add(Disabled("&Print Setup..."));
            file.DropDownItems.Add(new ToolStripSeparator());
            file.DropDownItems.Add(Item("E&xit", Keys.Alt | Keys.F4, delegate { Close(); }));

            ToolStripMenuItem edit = new ToolStripMenuItem("&Edit");
            edit.DropDownItems.Add(Disabled("&Undo"));
            edit.DropDownItems.Add(new ToolStripSeparator());
            edit.DropDownItems.Add(Disabled("Cu&t"));
            edit.DropDownItems.Add(Disabled("&Copy"));
            edit.DropDownItems.Add(Disabled("&Paste"));

            ToolStripMenuItem cust = new ToolStripMenuItem("&Customers");
            cust.DropDownItems.Add(Item("&New Customer...", Keys.Control | Keys.N, delegate { OpenCustomer(); }));
            cust.DropDownItems.Add(Item("Customer &List", Keys.Control | Keys.L, delegate { OpenList(); }));
            cust.DropDownItems.Add(new ToolStripSeparator());
            cust.DropDownItems.Add(Disabled("&Search..."));
            cust.DropDownItems.Add(Disabled("&Merge Duplicates..."));

            ToolStripMenuItem rep = new ToolStripMenuItem("&Reports");
            rep.DropDownItems.Add(Disabled("&Open Items"));
            rep.DropDownItems.Add(Disabled("&Revenue by Customer"));
            rep.DropDownItems.Add(Disabled("&Credit Limit Utilization"));

            ToolStripMenuItem win = new ToolStripMenuItem("&Window");
            win.DropDownItems.Add(Item("&Cascade", Keys.None, delegate { LayoutMdi(MdiLayout.Cascade); }));
            win.DropDownItems.Add(Item("Tile &Horizontal", Keys.None, delegate { LayoutMdi(MdiLayout.TileHorizontal); }));
            menu.MdiWindowListItem = win;

            ToolStripMenuItem help = new ToolStripMenuItem("&Help");
            help.DropDownItems.Add(Item("&About ACME Business Manager...", Keys.None, OnAbout));

            menu.Items.AddRange(new ToolStripItem[] { file, edit, cust, rep, win, help });

            // ---- toolbar
            ToolStrip tools = new ToolStrip();
            tools.RenderMode = ToolStripRenderMode.System;
            tools.GripStyle = ToolStripGripStyle.Hidden;
            tools.Items.Add(Tool("New Customer", delegate { OpenCustomer(); }));
            tools.Items.Add(Tool("Customer List", delegate { OpenList(); }));
            tools.Items.Add(new ToolStripSeparator());
            ToolStripButton print = Tool("Print", null); print.Enabled = false; tools.Items.Add(print);
            ToolStripButton find = Tool("Find", null); find.Enabled = false; tools.Items.Add(find);
            tools.Items.Add(new ToolStripSeparator());
            tools.Items.Add(Tool("Exit", delegate { Close(); }));

            // ---- status bar
            StatusStrip status = new StatusStrip();
            status.RenderMode = ToolStripRenderMode.System;
            lblStatus = new ToolStripStatusLabel("Ready");
            lblStatus.Spring = true;
            lblStatus.TextAlign = ContentAlignment.MiddleLeft;
            status.Items.Add(lblStatus);
            status.Items.Add(Panel("SRV01 / ACME_PROD"));
            status.Items.Add(Panel("User: ADMIN"));
            status.Items.Add(Panel("Client 100"));
            status.Items.Add(Panel("v4.2.1"));

            Controls.Add(tools);
            Controls.Add(menu);
            Controls.Add(status);
            MainMenuStrip = menu;
            ResumeLayout(false);
            PerformLayout();
        }

        private static ToolStripStatusLabel Panel(string text)
        {
            ToolStripStatusLabel l = new ToolStripStatusLabel(text);
            l.BorderSides = ToolStripStatusLabelBorderSides.Left;
            l.BorderStyle = Border3DStyle.Etched;
            return l;
        }

        private static ToolStripMenuItem Item(string text, Keys keys, EventHandler click)
        {
            ToolStripMenuItem i = new ToolStripMenuItem(text);
            if (keys != Keys.None) i.ShortcutKeys = keys;
            if (click != null) i.Click += click;
            return i;
        }

        private static ToolStripMenuItem Disabled(string text)
        {
            ToolStripMenuItem i = new ToolStripMenuItem(text);
            i.Enabled = false;
            return i;
        }

        private static ToolStripButton Tool(string text, EventHandler click)
        {
            ToolStripButton b = new ToolStripButton(text);
            b.DisplayStyle = ToolStripItemDisplayStyle.Text;
            if (click != null) b.Click += click;
            return b;
        }

        public void SetStatus(string text)
        {
            lblStatus.Text = text;
        }

        public void OpenCustomer()
        {
            if (customerForm == null || customerForm.IsDisposed)
            {
                customerForm = new CustomerForm();
                customerForm.MdiParent = this;
                customerForm.StartPosition = FormStartPosition.Manual;
                customerForm.Location = new Point(10, 10);
                customerForm.Show();
            }
            customerForm.Activate();
        }

        public void OpenList()
        {
            if (listForm == null || listForm.IsDisposed)
            {
                listForm = new CustomerListForm();
                listForm.MdiParent = this;
                listForm.StartPosition = FormStartPosition.Manual;
                listForm.Location = new Point(40, 40);
                listForm.Show();
            }
            listForm.Activate();
        }

        private void OnReset(object sender, EventArgs e)
        {
            DialogResult r = MessageBox.Show(this,
                "This will restore the demo database (8 customers) and delete all records added since.\r\n\r\nContinue?",
                "ACME Business Manager", MessageBoxButtons.YesNo, MessageBoxIcon.Question);
            if (r != DialogResult.Yes) return;
            Store.Reset();
            if (customerForm != null && !customerForm.IsDisposed) customerForm.NewRecord();
            SetStatus("Demo database restored.");
        }

        private void OnAbout(object sender, EventArgs e)
        {
            MessageBox.Show(this,
                "ACME Business Manager 2003\r\nVersion 4.2.1 (Build 1187)\r\n\r\n" +
                "Copyright (c) 1998-2003 ACME Software\r\nLicensed to: ACME Distribution GmbH\r\n\r\n" +
                "Fictional application for demonstration purposes.",
                "About ACME Business Manager", MessageBoxButtons.OK, MessageBoxIcon.Information);
        }
    }

    // -----------------------------------------------------------------
    //  New Customer window
    // -----------------------------------------------------------------
    public class CustomerForm : Form
    {
        private TextBox txtCustNo, txtName1, txtName2, txtVat, txtStreet, txtZip, txtCity, txtContact, txtEmail;
        private ComboBox cboCountry, cboTerms;
        private MaskedTextBox mtbSince;
        private NumericUpDown numCredit;
        private RadioButton rbPost, rbEmail;
        private CheckBox chkTaxExempt;
        private Button btnSave, btnNew, btnClose;
        private TabControl tabs;
        private TabPage tabGeneral, tabBilling;
        private Label lblRecordStatus;
        private Timer saveTimer;
        private readonly Random rnd = new Random();
        private bool busy, saved;
        private Customer pending;
        private int tabIndex;

        public CustomerForm()
        {
            SuspendLayout();
            Font = new Font("Microsoft Sans Serif", 8.25f);
            AutoScaleDimensions = new SizeF(6f, 13f);
            AutoScaleMode = AutoScaleMode.Font;
            Text = "New Customer";
            FormBorderStyle = FormBorderStyle.FixedSingle;
            MaximizeBox = false;
            ClientSize = new Size(520, 400);
            KeyPreview = true;

            Lbl(this, "Cust. No.", 12, 15, 70);
            txtCustNo = new TextBox();
            txtCustNo.ReadOnly = true;
            txtCustNo.TabStop = false;
            txtCustNo.Bounds = new Rectangle(85, 12, 90, 20);
            Controls.Add(txtCustNo);

            lblRecordStatus = new Label();
            lblRecordStatus.AutoSize = true;
            lblRecordStatus.Location = new Point(400, 15);
            Controls.Add(lblRecordStatus);

            tabs = new TabControl();
            tabs.Bounds = new Rectangle(10, 42, 500, 310);
            tabs.TabIndex = Next();
            tabGeneral = new TabPage("General");
            tabBilling = new TabPage("Billing");
            tabs.TabPages.Add(tabGeneral);
            tabs.TabPages.Add(tabBilling);
            Controls.Add(tabs);

            // ---- General tab
            int lx = 12, cx = 105, y = 16, dy = 30;
            Lbl(tabGeneral, "Name 1", lx, y + 3, 90);
            txtName1 = Txt(tabGeneral, cx, y, 300, 35); y += dy;
            Lbl(tabGeneral, "Name 2", lx, y + 3, 90);
            txtName2 = Txt(tabGeneral, cx, y, 300, 35); y += dy;
            Lbl(tabGeneral, "Tax ID / VAT", lx, y + 3, 90);
            txtVat = Txt(tabGeneral, cx, y, 140, 20);
            Lbl(tabGeneral, "Ctry", 262, y + 3, 30);
            cboCountry = new ComboBox();
            cboCountry.DropDownStyle = ComboBoxStyle.DropDownList;
            cboCountry.Bounds = new Rectangle(296, y, 150, 21);
            foreach (CountryInfo ci in Rules.Countries) cboCountry.Items.Add(ci.Name);
            cboCountry.TabIndex = Next();
            tabGeneral.Controls.Add(cboCountry);
            y += dy;
            Lbl(tabGeneral, "Street", lx, y + 3, 90);
            txtStreet = Txt(tabGeneral, cx, y, 300, 35); y += dy;
            Lbl(tabGeneral, "ZIP/City", lx, y + 3, 90);
            txtZip = Txt(tabGeneral, cx, y, 70, 10);
            txtCity = Txt(tabGeneral, cx + 76, y, 224, 30); y += dy;
            Lbl(tabGeneral, "Contact", lx, y + 3, 90);
            txtContact = Txt(tabGeneral, cx, y, 220, 35); y += dy;
            Lbl(tabGeneral, "E-mail", lx, y + 3, 90);
            txtEmail = Txt(tabGeneral, cx, y, 300, 60); y += dy;
            Lbl(tabGeneral, "Cust. since", lx, y + 3, 90);
            mtbSince = new MaskedTextBox(@"00\.00\.0000");
            mtbSince.PromptChar = '_';
            mtbSince.Bounds = new Rectangle(cx, y, 80, 20);
            mtbSince.TabIndex = Next();
            tabGeneral.Controls.Add(mtbSince);
            Label hint = new Label();
            hint.Text = "(DD.MM.YYYY)";
            hint.AutoSize = true;
            hint.ForeColor = SystemColors.GrayText;
            hint.Location = new Point(cx + 88, y + 3);
            tabGeneral.Controls.Add(hint);

            // ---- Billing tab
            y = 16;
            Lbl(tabBilling, "Pmt. Terms", lx, y + 3, 90);
            cboTerms = new ComboBox();
            cboTerms.DropDownStyle = ComboBoxStyle.DropDownList;
            cboTerms.Bounds = new Rectangle(cx, y, 200, 21);
            cboTerms.Items.AddRange(Rules.Terms);
            cboTerms.TabIndex = Next();
            tabBilling.Controls.Add(cboTerms);
            y += dy;
            Lbl(tabBilling, "Cred. Lim.", lx, y + 3, 90);
            numCredit = new NumericUpDown();
            numCredit.Maximum = 9999999m;
            numCredit.DecimalPlaces = 2;
            numCredit.ThousandsSeparator = true;
            numCredit.Increment = 1000m;
            numCredit.TextAlign = HorizontalAlignment.Right;
            numCredit.Bounds = new Rectangle(cx, y, 110, 20);
            numCredit.TabIndex = Next();
            tabBilling.Controls.Add(numCredit);
            Label eur = new Label();
            eur.Text = "EUR";
            eur.AutoSize = true;
            eur.Location = new Point(cx + 116, y + 3);
            tabBilling.Controls.Add(eur);
            y += dy + 4;

            GroupBox grp = new GroupBox();
            grp.Text = "Inv. via";
            grp.Bounds = new Rectangle(lx, y, 200, 50);
            grp.TabIndex = Next();
            rbPost = new RadioButton();
            rbPost.Text = "Post";
            rbPost.Bounds = new Rectangle(12, 20, 70, 20);
            rbEmail = new RadioButton();
            rbEmail.Text = "E-mail";
            rbEmail.Bounds = new Rectangle(95, 20, 80, 20);
            grp.Controls.Add(rbPost);
            grp.Controls.Add(rbEmail);
            tabBilling.Controls.Add(grp);
            y += 62;

            chkTaxExempt = new CheckBox();
            chkTaxExempt.Text = "Tax exempt";
            chkTaxExempt.Bounds = new Rectangle(lx + 2, y, 150, 20);
            chkTaxExempt.TabIndex = Next();
            tabBilling.Controls.Add(chkTaxExempt);

            // ---- buttons
            btnSave = Btn("&Save (F2)", 180, delegate { DoSave(); });
            btnNew = Btn("&New (F3)", 290, delegate { NewRecord(); });
            btnClose = Btn("&Close", 400, delegate { Close(); });
            CancelButton = btnClose;

            saveTimer = new Timer();
            saveTimer.Tick += SaveTimer_Tick;

            KeyDown += OnKeyDownHandler;
            ResumeLayout(false);
            PerformLayout();
            NewRecord();
        }

        private int Next()
        {
            return tabIndex++;
        }

        private Label Lbl(Control parent, string text, int x, int y, int w)
        {
            Label l = new Label();
            l.Text = text;
            l.Bounds = new Rectangle(x, y, w, 15);
            l.TabIndex = Next();
            parent.Controls.Add(l);
            return l;
        }

        private TextBox Txt(Control parent, int x, int y, int w, int maxLen)
        {
            TextBox t = new TextBox();
            t.Bounds = new Rectangle(x, y, w, 20);
            t.MaxLength = maxLen;
            t.TabIndex = Next();
            parent.Controls.Add(t);
            return t;
        }

        private Button Btn(string text, int x, EventHandler click)
        {
            Button b = new Button();
            b.Text = text;
            b.Bounds = new Rectangle(x, 362, 100, 25);
            b.TabIndex = Next();
            b.Click += click;
            Controls.Add(b);
            return b;
        }

        private void OnKeyDownHandler(object sender, KeyEventArgs e)
        {
            if (e.KeyCode == Keys.F2) { DoSave(); e.Handled = true; }
            else if (e.KeyCode == Keys.F3) { NewRecord(); e.Handled = true; }
        }

        public void NewRecord()
        {
            if (busy) return;
            foreach (TextBox t in new TextBox[] { txtName1, txtName2, txtVat, txtStreet, txtZip, txtCity, txtContact, txtEmail })
            {
                t.Text = "";
            }
            cboCountry.SelectedIndex = -1;
            cboTerms.SelectedIndex = -1;
            mtbSince.Text = "";
            numCredit.Value = 0m;
            rbPost.Checked = true;
            chkTaxExempt.Checked = false;
            txtCustNo.Text = "(new)";
            lblRecordStatus.Text = "Status: NEW";
            saved = false;
            SetEditable(true);
            btnSave.Enabled = true;
            tabs.SelectedTab = tabGeneral;
            txtName1.Focus();
            if (MainForm.Instance != null) MainForm.Instance.SetStatus("Ready");
        }

        private void SetEditable(bool on)
        {
            tabs.Enabled = on;
        }

        private Customer ReadForm()
        {
            Customer c = new Customer();
            c.Name1 = txtName1.Text.Trim();
            c.Name2 = txtName2.Text.Trim();
            c.VatId = txtVat.Text.Trim();
            c.Country = cboCountry.SelectedItem == null ? "" : cboCountry.SelectedItem.ToString();
            c.Street = txtStreet.Text.Trim();
            c.Zip = txtZip.Text.Trim();
            c.City = txtCity.Text.Trim();
            c.Contact = txtContact.Text.Trim();
            c.Email = txtEmail.Text.Trim();
            c.CustSince = mtbSince.MaskCompleted ? mtbSince.Text : (mtbSince.MaskFull || HasDigits(mtbSince.Text) ? "??" : "");
            c.PaymentTerms = cboTerms.SelectedItem == null ? "" : cboTerms.SelectedItem.ToString().Substring(0, 3);
            c.CreditLimit = numCredit.Value;
            c.InvoiceVia = rbEmail.Checked ? "EMAIL" : "POST";
            c.TaxExempt = chkTaxExempt.Checked;
            c.CreatedAt = DateTime.Now.ToString("dd.MM.yyyy HH:mm", CultureInfo.InvariantCulture);
            return c;
        }

        private static bool HasDigits(string s)
        {
            return Regex.IsMatch(s ?? "", @"\d");
        }

        // Like a real old app: hourglass first, then either an error box or success.
        private void DoSave()
        {
            if (busy || saved) return;
            numCredit.Validate();
            pending = ReadForm();
            busy = true;
            SetEditable(false);
            btnSave.Enabled = false;
            btnNew.Enabled = false;
            Cursor = Cursors.WaitCursor;
            MainForm.Instance.SetStatus("Saving record...");
            saveTimer.Interval = rnd.Next(300, 801);
            saveTimer.Start();
        }

        private void SaveTimer_Tick(object sender, EventArgs e)
        {
            saveTimer.Stop();
            Cursor = Cursors.Default;
            busy = false;
            btnNew.Enabled = true;

            CheckResult err = Rules.Check(pending);
            if (err != null)
            {
                SetEditable(true);
                btnSave.Enabled = true;
                MainForm.Instance.SetStatus(err.IsWarning ? "Approval required." : "Error " + err.Code.Replace("W-", ""));
                MessageBox.Show(this, err.Message, "ACME Business Manager", MessageBoxButtons.OK,
                    err.IsWarning ? MessageBoxIcon.Warning : MessageBoxIcon.Error);
                FocusField(err.Field);
                return;
            }

            pending.CustNo = Store.Db.NextCustNo;
            Store.Db.NextCustNo++;
            Store.Db.Customers.Add(pending);
            Store.Save();
            txtCustNo.Text = pending.CustNo.ToString(CultureInfo.InvariantCulture);
            lblRecordStatus.Text = "Status: SAVED";
            saved = true;
            MainForm.Instance.SetStatus(string.Format("Customer {0} saved.", pending.CustNo));
            btnNew.Focus();
        }

        private void FocusField(string field)
        {
            Control c = null;
            bool billing = false;
            switch (field)
            {
                case "Name1": c = txtName1; break;
                case "VatId": c = txtVat; break;
                case "Country": c = cboCountry; break;
                case "Street": c = txtStreet; break;
                case "Zip": c = txtZip; break;
                case "City": c = txtCity; break;
                case "Email": c = txtEmail; break;
                case "CustSince": c = mtbSince; break;
                case "PaymentTerms": c = cboTerms; billing = true; break;
                case "CreditLimit": c = numCredit; billing = true; break;
            }
            if (c == null) return;
            tabs.SelectedTab = billing ? tabBilling : tabGeneral;
            c.Focus();
        }
    }

    // -----------------------------------------------------------------
    //  Customer List window
    // -----------------------------------------------------------------
    public class CustomerListForm : Form
    {
        private DataGridView grid;
        private Label lblCount;

        public CustomerListForm()
        {
            SuspendLayout();
            Font = new Font("Microsoft Sans Serif", 8.25f);
            AutoScaleDimensions = new SizeF(6f, 13f);
            AutoScaleMode = AutoScaleMode.Font;
            Text = "Customer List";
            ClientSize = new Size(900, 420);

            Panel top = new Panel();
            top.Dock = DockStyle.Top;
            top.Height = 32;
            Button refresh = new Button();
            refresh.Text = "&Refresh";
            refresh.Bounds = new Rectangle(6, 4, 80, 24);
            refresh.Click += delegate { Fill(); };
            top.Controls.Add(refresh);
            lblCount = new Label();
            lblCount.AutoSize = true;
            lblCount.Location = new Point(100, 9);
            top.Controls.Add(lblCount);

            grid = new DataGridView();
            grid.Dock = DockStyle.Fill;
            grid.ReadOnly = true;
            grid.AllowUserToAddRows = false;
            grid.AllowUserToDeleteRows = false;
            grid.RowHeadersVisible = false;
            grid.SelectionMode = DataGridViewSelectionMode.FullRowSelect;
            grid.BackgroundColor = SystemColors.AppWorkspace;
            grid.EnableHeadersVisualStyles = false;
            AddCol("Cust. No.", 70);
            AddCol("Name 1", 210);
            AddCol("Ctry", 100);
            AddCol("Tax ID / VAT", 120);
            AddCol("City", 110);
            AddCol("Pmt.", 45);
            AddCol("Cred. Lim.", 85);
            AddCol("Cust. since", 80);
            AddCol("Created by", 80);

            Controls.Add(grid);
            Controls.Add(top);
            ResumeLayout(false);

            Store.Changed += OnStoreChanged;
            FormClosed += delegate { Store.Changed -= OnStoreChanged; };
            Shown += delegate { Fill(); };
            Fill();
        }

        private void AddCol(string header, int width)
        {
            int i = grid.Columns.Add("c" + grid.Columns.Count, header);
            grid.Columns[i].Width = width;
            grid.Columns[i].SortMode = DataGridViewColumnSortMode.NotSortable;
        }

        private void OnStoreChanged(object sender, EventArgs e)
        {
            if (!IsDisposed) Fill();
        }

        private void Fill()
        {
            grid.Rows.Clear();
            foreach (Customer c in Store.Db.Customers)
            {
                grid.Rows.Add(c.CustNo, c.Name1, c.Country, c.VatId, c.City, c.PaymentTerms,
                    c.CreditLimit.ToString("N2"), c.CustSince, c.CreatedBy);
            }
            if (grid.Rows.Count > 0 && grid.IsHandleCreated)
            {
                // newest customer visible and highlighted
                grid.FirstDisplayedScrollingRowIndex = grid.Rows.Count - 1;
                grid.ClearSelection();
                grid.Rows[grid.Rows.Count - 1].Selected = true;
            }
            lblCount.Text = string.Format("{0} customers", Store.Db.Customers.Count);
        }
    }

    // -----------------------------------------------------------------
    //  Entry point
    // -----------------------------------------------------------------
    public static class Program
    {
        [DllImport("user32.dll")]
        private static extern bool SetProcessDPIAware();

        [STAThread]
        public static void Main(string[] args)
        {
            // Sharp text on high-DPI screens (e.g. a Windows VM on a Mac).
            try
            {
                if (Environment.OSVersion.Platform == PlatformID.Win32NT) SetProcessDPIAware();
            }
            catch
            {
            }

            // Visual styles deliberately NOT enabled: classic Windows 2000 look.
            Application.SetCompatibleTextRenderingDefault(false);

            bool reset = false;
            foreach (string a in args)
            {
                string s = a.ToLowerInvariant();
                if (s == "/reset" || s == "--reset" || s == "-reset") reset = true;
            }
            if (reset) Store.Reset(); else Store.Load();

            Application.Run(new MainForm());
        }
    }
}
