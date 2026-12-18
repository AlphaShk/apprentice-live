using System.Globalization;

namespace AcmeBM2003;

// Customer card. Without a customer: "New Customer" (the automation contract, see README).
// With a customer: edit card for an existing record.
//
// No AccessibleName is set on purpose. Each label directly precedes its control in tab
// order, so automation can identify a field by the label next to it.
public class CustomerForm : AppForm
{
    private readonly Customer editing;   // null = new record
    private readonly TextBox txtCustNo, txtName1, txtName2, txtVat, txtStreet, txtZip, txtCity, txtContact, txtEmail, txtNotes;
    private readonly ComboBox cboCountry, cboTerms;
    private readonly MaskedTextBox mtbSince;
    private readonly NumericUpDown numCredit;
    private readonly RadioButton rbPost, rbEmail;
    private readonly CheckBox chkTaxExempt;
    private readonly DataGridView gridContacts;
    private readonly Button btnSave, btnNew, btnClose;
    private readonly TabControl tabs;
    private readonly TabPage tabGeneral, tabBilling, tabContacts, tabNotes;
    private readonly Label lblRecordStatus;
    private readonly System.Windows.Forms.Timer saveTimer = new();
    private readonly ToolTip tips = new();
    private readonly Random rnd = new();
    private bool busy, saved;
    private Customer pending;
    private string cleanState;
    private int tabIndex;

    public CustomerForm(Customer customer = null)
    {
        editing = customer;
        Module = "customers";
        Text = editing == null ? "New Customer" : CardTitle(editing);
        ClientSize = new Size(560, 420);
        MinimumSize = new Size(470, 400);
        KeyPreview = true;

        // ---- header
        TableLayoutPanel root = Ui.Rows(3, 1);
        root.Padding = new Padding(6);
        var head = new TableLayoutPanel { Dock = DockStyle.Fill, AutoSize = true, ColumnCount = 3, TabIndex = 0 };
        head.ColumnStyles.Add(Ui.Auto());
        head.ColumnStyles.Add(Ui.Px(100));
        head.ColumnStyles.Add(Ui.Pct(100));
        Add(head, Ui.Label("Cust. No."), 0, 0);
        txtCustNo = Ui.ReadOnlyBox("");
        txtCustNo.TabStop = false;
        Add(head, txtCustNo, 1, 0);
        lblRecordStatus = new Label { AutoSize = true, Anchor = AnchorStyles.Right };
        Add(head, lblRecordStatus, 2, 0);
        root.Controls.Add(head, 0, 0);

        tabs = new TabControl { Dock = DockStyle.Fill, TabIndex = 1 };
        tabGeneral = Page("General");
        tabBilling = Page("Billing");
        tabContacts = Page("Contacts");
        tabNotes = Page("Notes");
        root.Controls.Add(tabs, 0, 1);

        // ---- General: label | ZIP width | stretch | "Ctry" label | country
        TableLayoutPanel t = Ui.Fields(Ui.Auto(), Ui.Px(90), Ui.Pct(50), Ui.Auto(), Ui.Pct(50));
        t.MaximumSize = new Size(760, 0);
        txtName1 = Txt(t, "Name 1", 0, 35, 4);
        txtName2 = Txt(t, "Name 2", 1, 35, 4);
        txtVat = Txt(t, "Tax ID / VAT", 2, 20, 2);
        Add(t, Ui.Label("Ctry"), 3, 2);
        cboCountry = new ComboBox { DropDownStyle = ComboBoxStyle.DropDownList, Anchor = AnchorStyles.Left | AnchorStyles.Right, MaxDropDownItems = 13 };
        foreach (CountryInfo ci in Rules.Countries) cboCountry.Items.Add(ci.Name);
        Add(t, cboCountry, 4, 2);
        txtStreet = Txt(t, "Street", 3, 35, 4);
        txtZip = Txt(t, "ZIP/City", 4, 10, 1);
        txtCity = new TextBox { MaxLength = 30, Anchor = AnchorStyles.Left | AnchorStyles.Right };
        Add(t, txtCity, 2, 4, 3);
        txtContact = Txt(t, "Contact", 5, 35, 4);
        txtEmail = Txt(t, "E-mail", 6, 60, 4);
        Add(t, Ui.Label("Cust. since"), 0, 7);
        mtbSince = new MaskedTextBox(@"00\.00\.0000") { PromptChar = '_', Anchor = AnchorStyles.Left | AnchorStyles.Right };
        Add(t, mtbSince, 1, 7);
        Label hint = Ui.Label("(DD.MM.YYYY)");
        hint.ForeColor = SystemColors.GrayText;
        Add(t, hint, 2, 7, 3);
        tabGeneral.Controls.Add(t);

        // ---- Billing
        TableLayoutPanel b = Ui.Fields(Ui.Auto(), Ui.Px(130), Ui.Px(90), Ui.Pct(100));
        Add(b, Ui.Label("Pmt. Terms"), 0, 0);
        cboTerms = new ComboBox { DropDownStyle = ComboBoxStyle.DropDownList, Anchor = AnchorStyles.Left | AnchorStyles.Right };
        cboTerms.Items.AddRange(Rules.Terms);
        Add(b, cboTerms, 1, 0, 2);
        Add(b, Ui.Label("Cred. Lim."), 0, 1);
        numCredit = new NumericUpDown
        {
            Maximum = 9999999m, DecimalPlaces = 2, ThousandsSeparator = true, Increment = 1000m,
            TextAlign = HorizontalAlignment.Right, Anchor = AnchorStyles.Left | AnchorStyles.Right
        };
        Add(b, numCredit, 1, 1);
        Add(b, Ui.Label("EUR"), 2, 1);
        var grp = new FlowGroupBox
        {
            Text = "Inv. via", AutoSize = true, AutoSizeMode = AutoSizeMode.GrowAndShrink,
            Padding = new Padding(10, 6, 10, 6), Margin = new Padding(3, 8, 3, 8), Anchor = AnchorStyles.Left
        };
        rbPost = new RadioButton { Text = "Post", AutoSize = true, TabIndex = 0, Margin = new Padding(3, 3, 16, 3) };
        rbEmail = new RadioButton { Text = "E-mail", AutoSize = true, TabIndex = 1 };
        grp.Controls.Add(rbPost);
        grp.Controls.Add(rbEmail);
        Add(b, grp, 0, 2, 4);
        chkTaxExempt = new CheckBox { Text = "Tax exempt", AutoSize = true, Margin = new Padding(6, 3, 3, 3) };
        Add(b, chkTaxExempt, 0, 3, 4);
        tabBilling.Controls.Add(b);

        // ---- Contacts
        gridContacts = new DataGridView();
        Ui.StyleGrid(gridContacts);
        gridContacts.RowHeadersWidth = 24;
        gridContacts.AutoSizeColumnsMode = DataGridViewAutoSizeColumnsMode.Fill;
        foreach (string h in new[] { "Name", "Function", "Phone", "E-mail" }) gridContacts.Columns.Add("c" + h, h);
        tabContacts.Padding = new Padding(8);
        tabContacts.Controls.Add(gridContacts);

        // ---- Notes
        TableLayoutPanel n = Ui.Rows(2, 1);
        n.Padding = new Padding(5);
        Add(n, Ui.Label("Internal notes (not printed on documents)"), 0, 0);
        txtNotes = new TextBox { Multiline = true, AcceptsReturn = true, ScrollBars = ScrollBars.Vertical, Dock = DockStyle.Fill, MaxLength = 2000 };
        Add(n, txtNotes, 0, 1);
        tabNotes.Controls.Add(n);

        // ---- buttons
        btnSave = Ui.Button("&Save (F2)", (_, _) => DoSave());
        btnNew = Ui.Button("&New (F3)", (_, _) => OnNew());
        btnClose = Ui.Button("&Close", (_, _) => Close());
        TableLayoutPanel buttons = Ui.ButtonRow(btnSave, btnNew, btnClose);
        buttons.TabIndex = 2;
        root.Controls.Add(buttons, 0, 2);
        CancelButton = btnClose;
        Controls.Add(root);

        tips.SetToolTip(txtVat, "VAT registration number incl. country prefix, e.g. DE123456789");
        tips.SetToolTip(numCredit, "Up to 50,000 EUR without supervisor approval");
        tips.SetToolTip(btnSave, "Save record (F2)");
        tips.SetToolTip(btnNew, "Clear the form for the next record (F3)");
        tips.SetToolTip(btnClose, "Close window (Esc)");

        saveTimer.Tick += SaveTimer_Tick;
        KeyDown += (_, e) =>
        {
            if (e.KeyCode == Keys.F2) { DoSave(); e.Handled = true; }
            else if (e.KeyCode == Keys.F3) { OnNew(); e.Handled = true; }
        };
        Shown += (_, _) => txtName1.Focus();
        FormClosing += OnClosing;
        FormClosed += (_, _) => { saveTimer.Dispose(); tips.Dispose(); };
        EndInit();

        if (editing == null) NewRecord(); else ShowRecord(editing);
    }

    public int EditingNo => editing?.CustNo ?? 0;

    private static string CardTitle(Customer c) => $"Customer {c.CustNo} - {c.Name1}";

    private TabPage Page(string text)
    {
        var p = new TabPage(text) { AutoScroll = true };
        tabs.TabPages.Add(p);
        return p;
    }

    // Adds in reading order, so tab order is always label -> control.
    private void Add(TableLayoutPanel t, Control c, int col, int row, int span = 1)
    {
        c.TabIndex = tabIndex++;
        t.Controls.Add(c, col, row);
        if (span > 1) t.SetColumnSpan(c, span);
    }

    private TextBox Txt(TableLayoutPanel t, string label, int row, int maxLen, int span)
    {
        Add(t, Ui.Label(label), 0, row);
        var box = new TextBox { MaxLength = maxLen, Anchor = AnchorStyles.Left | AnchorStyles.Right };
        Add(t, box, 1, row, span);
        return box;
    }

    private void OnNew()
    {
        if (editing == null) NewRecord(); else MainForm.Instance.OpenNewCustomer();
    }

    public void NewRecord()
    {
        if (busy) return;
        FillFields(new Customer());
        txtCustNo.Text = "(new)";
        lblRecordStatus.Text = "Status: NEW";
        saved = false;
        tabs.Enabled = true;
        btnSave.Enabled = true;
        tabs.SelectedTab = tabGeneral;
        txtName1.Focus();
        MainForm.Instance?.SetStatus("Ready");
    }

    private void ShowRecord(Customer c)
    {
        FillFields(c);
        Text = CardTitle(c);
        txtCustNo.Text = c.CustNo.ToString(CultureInfo.InvariantCulture);
        lblRecordStatus.Text = $"Created: {c.CreatedAt} by {c.CreatedBy}";
        cleanState = State();
    }

    private void FillFields(Customer c)
    {
        txtName1.Text = c.Name1;
        txtName2.Text = c.Name2;
        txtVat.Text = c.VatId;
        cboCountry.SelectedIndex = cboCountry.Items.IndexOf(c.Country);
        txtStreet.Text = c.Street;
        txtZip.Text = c.Zip;
        txtCity.Text = c.City;
        txtContact.Text = c.Contact;
        txtEmail.Text = c.Email;
        mtbSince.Text = c.CustSince;
        cboTerms.SelectedIndex = c.PaymentTerms == "" ? -1 : Array.FindIndex(Rules.Terms, x => x.StartsWith(c.PaymentTerms));
        numCredit.Value = c.CreditLimit;
        rbEmail.Checked = c.InvoiceVia == "EMAIL";
        rbPost.Checked = !rbEmail.Checked;
        chkTaxExempt.Checked = c.TaxExempt;
        txtNotes.Text = c.Notes;
        gridContacts.CancelEdit();
        gridContacts.Rows.Clear();
        foreach (ContactPerson p in c.Contacts) gridContacts.Rows.Add(p.Name, p.Function, p.Phone, p.Email);
    }

    private Customer ReadForm()
    {
        var c = new Customer
        {
            Name1 = txtName1.Text.Trim(),
            Name2 = txtName2.Text.Trim(),
            VatId = txtVat.Text.Trim(),
            Country = cboCountry.SelectedItem?.ToString() ?? "",
            Street = txtStreet.Text.Trim(),
            Zip = txtZip.Text.Trim(),
            City = txtCity.Text.Trim(),
            Contact = txtContact.Text.Trim(),
            Email = txtEmail.Text.Trim(),
            // "??" = partly filled, which fails the date check with Error 3021
            CustSince = mtbSince.MaskCompleted ? mtbSince.Text : mtbSince.Text.Any(char.IsDigit) ? "??" : "",
            PaymentTerms = cboTerms.SelectedItem?.ToString()[..3] ?? "",
            CreditLimit = numCredit.Value,
            InvoiceVia = rbEmail.Checked ? "EMAIL" : "POST",
            TaxExempt = chkTaxExempt.Checked,
            Notes = txtNotes.Text.Trim(),
            CreatedAt = DateTime.Now.ToString("dd.MM.yyyy HH:mm", CultureInfo.InvariantCulture)
        };
        gridContacts.EndEdit();
        foreach (DataGridViewRow r in gridContacts.Rows)
        {
            string[] v = r.Cells.Cast<DataGridViewCell>().Select(x => (x.Value?.ToString() ?? "").Trim()).ToArray();
            if (v.Any(x => x != "")) c.Contacts.Add(new ContactPerson { Name = v[0], Function = v[1], Phone = v[2], Email = v[3] });
        }
        return c;
    }

    // Everything the user can change, as one string: used to detect unsaved edits.
    private string State()
    {
        Customer c = ReadForm();
        return string.Join("\n", c.Name1, c.Name2, c.VatId, c.Country, c.Street, c.Zip, c.City, c.Contact, c.Email,
            c.CustSince, c.PaymentTerms, c.CreditLimit, c.InvoiceVia, c.TaxExempt, c.Notes,
            string.Join("\n", c.Contacts.Select(p => p.Name + "\t" + p.Function + "\t" + p.Phone + "\t" + p.Email)));
    }

    // Like a real old app: hourglass first, then either an error box or success.
    private void DoSave()
    {
        if (busy || saved) return;
        numCredit.Validate();
        pending = ReadForm();
        busy = true;
        tabs.Enabled = btnSave.Enabled = btnNew.Enabled = false;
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
        // The duplicate check runs last. When editing, a record is not a duplicate of itself.
        if (editing != null && err?.Code == "E-1023" && Store.FindByVat(pending.VatId) == editing) err = null;
        if (err != null)
        {
            tabs.Enabled = btnSave.Enabled = true;
            MainForm.Instance.SetStatus(err.IsWarning ? "Approval required." : "Error " + err.Code);
            MessageBox.Show(this, err.Message, Ui.MsgTitle, MessageBoxButtons.OK,
                err.IsWarning ? MessageBoxIcon.Warning : MessageBoxIcon.Error);
            FocusField(err.Field);
            return;
        }

        if (editing == null) SaveNew(); else SaveChanges();
        MainForm.Instance.SetStatus($"Customer {txtCustNo.Text} saved.");
    }

    private void SaveNew()
    {
        pending.CustNo = Store.Db.NextCustNo;
        Store.Db.NextCustNo++;
        Store.Db.Customers.Add(pending);
        CustomerListForm.Highlight = pending.CustNo;
        Store.Save();
        txtCustNo.Text = pending.CustNo.ToString(CultureInfo.InvariantCulture);
        lblRecordStatus.Text = "Status: SAVED";
        saved = true;   // locked until New
        btnNew.Focus();
    }

    private void SaveChanges()
    {
        Customer c = editing;
        c.Name1 = pending.Name1; c.Name2 = pending.Name2; c.VatId = pending.VatId; c.Country = pending.Country;
        c.Street = pending.Street; c.Zip = pending.Zip; c.City = pending.City; c.Contact = pending.Contact;
        c.Email = pending.Email; c.CustSince = pending.CustSince; c.PaymentTerms = pending.PaymentTerms;
        c.CreditLimit = pending.CreditLimit; c.InvoiceVia = pending.InvoiceVia; c.TaxExempt = pending.TaxExempt;
        c.Notes = pending.Notes; c.Contacts = pending.Contacts;
        Store.Save();
        ShowRecord(c);
        lblRecordStatus.Text = "Status: SAVED";
        tabs.Enabled = btnSave.Enabled = true;
    }

    private void OnClosing(object sender, FormClosingEventArgs e)
    {
        if (busy) { e.Cancel = true; return; }   // wait for the running save
        if (editing == null || State() == cleanState) return;
        e.Cancel = MessageBox.Show(this, "Discard the changes to this customer?", Ui.MsgTitle,
            MessageBoxButtons.YesNo, MessageBoxIcon.Question) != DialogResult.Yes;
    }

    private void FocusField(string field)
    {
        (Control c, TabPage page) = field switch
        {
            "Name1" => (txtName1, tabGeneral),
            "VatId" => (txtVat, tabGeneral),
            "Country" => (cboCountry, tabGeneral),
            "Street" => (txtStreet, tabGeneral),
            "Zip" => (txtZip, tabGeneral),
            "City" => (txtCity, tabGeneral),
            "Email" => (txtEmail, tabGeneral),
            "CustSince" => (mtbSince, tabGeneral),
            "PaymentTerms" => (cboTerms, tabBilling),
            "CreditLimit" => ((Control)numCredit, tabBilling),
            _ => (null, null)
        };
        if (c == null) return;
        tabs.SelectedTab = page;
        c.Focus();
    }
}
