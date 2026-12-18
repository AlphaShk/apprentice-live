using System.Data;

namespace AcmeBM2003;

// List screen used by every module: search box, filters, sortable grid, double-click opens a card.
public class ListForm : AppForm
{
    private const string All = "(all)";

    protected readonly DataGridView Grid = new();
    private readonly Func<DataTable> load;
    private readonly Func<DataRow, Form> openCard;
    private readonly TextBox txtSearch = new() { Width = 170, Anchor = AnchorStyles.Left, Margin = new Padding(3, 3, 12, 3) };
    private readonly List<(string Column, ComboBox Box)> filters = new();
    private readonly Label lblCount = new() { AutoSize = true, Anchor = AnchorStyles.Left, Margin = new Padding(9, 3, 3, 3) };
    private readonly string itemName;
    private DataTable data;
    private bool filling;

    // Column widths (96 dpi) come from DataColumn.ExtendedProperties["w"], see FakeData.Table.
    public ListForm(string title, string module, string itemName, Func<DataTable> load,
        Func<DataRow, Form> openCard, params string[] filterColumns)
    {
        Text = title;
        Module = module;
        this.itemName = itemName;
        this.load = load;
        this.openCard = openCard;
        data = load();
        int columns = data.Columns.Cast<DataColumn>().Sum(c => (int)c.ExtendedProperties["w"]);
        ClientSize = new Size(Math.Max(620, columns + 34), 460);   // all columns visible
        MinimumSize = new Size(380, 240);

        TableLayoutPanel root = Ui.Rows(2, 1);
        var bar = new FlowLayoutPanel { Dock = DockStyle.Fill, AutoSize = true, AutoSizeMode = AutoSizeMode.GrowAndShrink, Padding = new Padding(3) };
        bar.Controls.Add(Ui.Label("Search"));
        bar.Controls.Add(txtSearch);
        foreach (string col in filterColumns)
        {
            var box = new ComboBox { DropDownStyle = ComboBoxStyle.DropDownList, Width = 120, Anchor = AnchorStyles.Left, Margin = new Padding(3, 3, 12, 3) };
            box.SelectedIndexChanged += (_, _) => ApplyFilter();
            filters.Add((col, box));
            bar.Controls.Add(Ui.Label(col));
            bar.Controls.Add(box);
        }
        bar.Controls.Add(Ui.Button("&Refresh", (_, _) => Reload()));
        bar.Controls.Add(lblCount);
        root.Controls.Add(bar, 0, 0);

        Ui.MakeReadOnlyList(Grid);
        Grid.Margin = new Padding(3, 0, 3, 3);
        root.Controls.Add(Grid, 0, 1);
        Controls.Add(root);

        txtSearch.TextChanged += (_, _) => ApplyFilter();
        Grid.CellDoubleClick += (_, e) => { if (e.RowIndex >= 0) OpenSelected(); };
        Grid.KeyDown += (_, e) => { if (e.KeyCode == Keys.Enter) { OpenSelected(); e.Handled = true; } };
        Grid.CellFormatting += FormatCell;
        EndInit();
        Load += (_, _) => Reload();
    }

    public void FocusSearch()
    {
        Activate();
        txtSearch.Focus();
        txtSearch.SelectAll();
    }

    public void ClearFilters()
    {
        txtSearch.Text = "";
        foreach (var f in filters) if (f.Box.Items.Count > 0) f.Box.SelectedIndex = 0;
    }

    public void Reload()
    {
        string key = Grid.CurrentRow?.Cells[0].Value?.ToString();
        bool first = Grid.DataSource == null;
        string sort = data.DefaultView.Sort;
        data = load();
        data.DefaultView.Sort = sort;

        filling = true;
        foreach ((string column, ComboBox box) in filters)
        {
            string old = box.SelectedItem as string;
            box.Items.Clear();
            box.Items.Add(All);
            foreach (string v in data.Rows.Cast<DataRow>().Select(r => r[column].ToString()).Distinct().Order()) box.Items.Add(v);
            box.SelectedIndex = Math.Max(0, box.Items.IndexOf(old ?? All));
        }
        filling = false;

        Grid.DataSource = data.DefaultView;
        if (first) SetUpColumns();
        ApplyFilter();
        if (key != null) SelectRow(key);
    }

    private void SetUpColumns()
    {
        foreach (DataGridViewColumn c in Grid.Columns)
        {
            DataColumn d = data.Columns[c.DataPropertyName];
            c.Width = Ui.S(this, d.ExtendedProperties["w"] as int? ?? 90);
            if (d.DataType == typeof(decimal)) c.DefaultCellStyle.Format = "N2";
            if (d.DataType == typeof(DateTime)) c.DefaultCellStyle.Format = "dd.MM.yyyy";
            if (d.DataType == typeof(decimal) || d.DataType == typeof(int) && c.Index > 0)
                c.DefaultCellStyle.Alignment = DataGridViewContentAlignment.MiddleRight;
        }
    }

    private void ApplyFilter()
    {
        if (filling || Grid.DataSource == null) return;
        var parts = new List<string>();
        foreach ((string column, ComboBox box) in filters)
            if (box.SelectedIndex > 0) parts.Add($"[{column}] = '{((string)box.SelectedItem).Replace("'", "''")}'");
        string q = txtSearch.Text.Trim();
        if (q != "")
        {
            string like = string.Concat(q.Select(ch => ch switch { '\'' => "''", '*' or '%' or '[' or ']' => $"[{ch}]", _ => ch.ToString() }));
            parts.Add("(" + string.Join(" OR ", data.Columns.Cast<DataColumn>()
                .Where(c => c.DataType == typeof(string) || c.DataType == typeof(int))
                .Select(c => $"Convert([{c.ColumnName}], 'System.String') LIKE '%{like}%'")) + ")");
        }
        data.DefaultView.RowFilter = string.Join(" AND ", parts);
        int shown = data.DefaultView.Count, total = data.Rows.Count;
        lblCount.Text = shown == total ? $"{total} {itemName}" : $"{shown} of {total} {itemName}";
    }

    protected void SelectRow(string key)
    {
        foreach (DataGridViewRow r in Grid.Rows)
        {
            if (r.Cells[0].Value?.ToString() != key) continue;
            Grid.CurrentCell = r.Cells[0];   // also scrolls it into view
            return;
        }
    }

    private void OpenSelected()
    {
        if (Grid.CurrentRow?.DataBoundItem is DataRowView v && openCard != null)
            MainForm.Instance.ShowCard(openCard(v.Row));
    }

    protected virtual void FormatCell(object sender, DataGridViewCellFormattingEventArgs e)
    {
        if (e.Value is string and ("Overdue" or "Blocked" or "Cancelled" or "Out of stock" or "Locked"))
            e.CellStyle.ForeColor = Color.Firebrick;
    }
}

// The real list: live customer master data.
public class CustomerListForm : ListForm
{
    // Customer saved most recently in this session: shown in yellow.
    public static int Highlight;

    public CustomerListForm() : base("Customer List", "customers", "customers", LoadData, OpenCard, "Ctry", "Pmt.")
    {
        Store.Changed += OnStoreChanged;
        FormClosed += (_, _) => Store.Changed -= OnStoreChanged;
        Shown += (_, _) => SelectRow(Store.Db.Customers.Max(c => c.CustNo).ToString());
    }

    private void OnStoreChanged(object sender, EventArgs e)
    {
        if (Highlight > 0) ClearFilters();
        Reload();
        if (Highlight > 0) SelectRow(Highlight.ToString());
    }

    private static Form OpenCard(System.Data.DataRow r) =>
        new CustomerForm(Store.Db.Customers.First(c => c.CustNo == (int)r["Cust. No."]));

    private static DataTable LoadData()
    {
        DataTable t = FakeData.Table("Cust. No.:int:70", "Name 1:string:210", "Ctry:string:100", "Tax ID / VAT:string:120",
            "City:string:110", "Pmt.:string:50", "Cred. Lim.:decimal:85", "Cust. since:date:80", "Created by:string:80");
        foreach (Customer c in Store.Db.Customers)
            t.Rows.Add(c.CustNo, c.Name1, c.Country, c.VatId, c.City, c.PaymentTerms, c.CreditLimit,
                DateTime.ParseExact(c.CustSince, "dd.MM.yyyy", null), c.CreatedBy);
        return t;
    }

    protected override void FormatCell(object sender, DataGridViewCellFormattingEventArgs e)
    {
        base.FormatCell(sender, e);
        if (Highlight > 0 && e.RowIndex >= 0 && Grid.Rows[e.RowIndex].Cells[0].Value is int no && no == Highlight)
        {
            e.CellStyle.BackColor = Theme.NewRow;
            e.CellStyle.SelectionBackColor = Color.FromArgb(255, 200, 60);
            e.CellStyle.SelectionForeColor = Color.Black;
        }
    }
}
