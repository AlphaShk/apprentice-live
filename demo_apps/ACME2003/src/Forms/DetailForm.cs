using System.Data;

namespace AcmeBM2003;

// Read-only card for the fake modules: groups of label/value pairs, optionally with a line item grid.
public class DetailForm : AppForm
{
    public record Group(string Title, params (string Label, string Value)[] Fields);

    public DetailForm(string title, string module, Group[] groups, DataTable lines = null)
    {
        Text = title;
        Module = module;
        ClientSize = new Size(600, lines == null ? 330 : 460);
        MinimumSize = new Size(420, 260);

        TableLayoutPanel root = Ui.Rows(groups.Length + 2, groups.Length);
        root.Padding = new Padding(6);
        int row = 0;
        foreach (Group g in groups)
        {
            var box = new GroupBox { Text = g.Title, Dock = DockStyle.Fill, AutoSize = true, AutoSizeMode = AutoSizeMode.GrowAndShrink };
            TableLayoutPanel t = Ui.Fields(Ui.Px(95), Ui.Pct(50), Ui.Px(95), Ui.Pct(50));
            t.Padding = new Padding(3);
            for (int i = 0; i < g.Fields.Length; i++)
            {
                t.Controls.Add(Ui.Label(g.Fields[i].Label), i % 2 * 2, i / 2);
                t.Controls.Add(Ui.ReadOnlyBox(g.Fields[i].Value), i % 2 * 2 + 1, i / 2);
            }
            box.Controls.Add(t);
            root.Controls.Add(box, 0, row++);
        }

        if (lines != null)
        {
            var grid = new DataGridView { AutoSizeColumnsMode = DataGridViewAutoSizeColumnsMode.Fill, DataSource = lines };
            Ui.MakeReadOnlyList(grid);
            grid.DataBindingComplete += (_, _) =>
            {
                foreach (DataGridViewColumn c in grid.Columns)
                {
                    DataColumn d = lines.Columns[c.DataPropertyName];
                    c.FillWeight = (int)d.ExtendedProperties["w"];
                    if (d.DataType == typeof(string)) continue;
                    c.DefaultCellStyle.Alignment = DataGridViewContentAlignment.MiddleRight;
                    if (d.DataType == typeof(decimal)) c.DefaultCellStyle.Format = "N2";
                }
            };
            root.Controls.Add(grid, 0, row);
        }
        Button close = Ui.Button("&Close", (_, _) => Close());
        root.Controls.Add(Ui.ButtonRow(close), 0, groups.Length + 1);
        CancelButton = close;
        Controls.Add(root);
        EndInit();
        Shown += (_, _) => close.Focus();
    }

    private static string D(DateTime d) => d.ToString("dd.MM.yyyy");
    private static string M(decimal m) => m.ToString("N2") + " EUR";

    public static Form ForVendor(int no)
    {
        Vendor v = FakeData.Vendors.First(x => x.No == no);
        var t = FakeData.Table("Art. No.:string:60", "Description:string:220", "Stock:int:50", "Cost EUR:decimal:60");
        foreach (Article a in FakeData.Articles.Where(a => a.Vendor == v)) t.Rows.Add(a.No, a.Name, a.Stock, a.Cost);
        return new DetailForm($"Vendor {v.No} - {v.Name}", "vendors", new[]
        {
            new Group("General", ("Vendor No.", $"{v.No}"), ("Status", v.Status), ("Name", v.Name), ("Category", v.Category),
                ("City", v.City), ("Ctry", v.Country), ("Contact", v.Contact), ("Language", v.Country is "Germany" or "Austria" ? "German" : "English")),
            new Group("Purchasing", ("Pmt. Terms", Rules.Terms.First(x => x.StartsWith(v.Terms))), ("Balance", M(v.Balance)),
                ("Incoterms", v.Country == "Germany" ? "DAP" : "FCA"), ("Our cust. no.", $"{v.No * 7 % 90000 + 10000}"))
        }, t);
    }

    public static Form ForArticle(string no)
    {
        Article a = FakeData.Articles.First(x => x.No == no);
        var t = FakeData.Table("Order No.:int:60", "Date:string:70", "Customer:string:200", "Qty:int:50", "Net EUR:decimal:70");
        foreach (Order o in Enumerable.Reverse(FakeData.Orders))
            foreach (OrderLine l in o.Lines.Where(l => l.Article == a)) t.Rows.Add(o.No, D(o.Date), o.Customer.Name1, l.Qty, l.Net);
        return new DetailForm($"Article {a.No} - {a.Name}", "articles", new[]
        {
            new Group("Article", ("Art. No.", a.No), ("Group", a.Group), ("Description", a.Name), ("Unit", a.Unit)),
            new Group("Stock and prices", ("On stock", $"{a.Stock}"), ("Bin", a.Bin), ("Min. stock", $"{a.MinStock}"), ("Status", a.Status),
                ("Cost", M(a.Cost)), ("Sales price", M(a.Price)), ("Vendor", a.Vendor.Name), ("Stock value", M(a.Stock * a.Cost)))
        }, t);
    }

    private static DataTable Lines(Order o)
    {
        var t = FakeData.Table("Pos.:int:35", "Art. No.:string:60", "Description:string:220", "Qty:int:45", "Unit:string:40", "Price EUR:decimal:65", "Net EUR:decimal:70");
        int pos = 0;
        foreach (OrderLine l in o.Lines) t.Rows.Add(pos += 10, l.Article.No, l.Article.Name, l.Qty, l.Article.Unit, l.Article.Price, l.Net);
        return t;
    }

    public static Form ForOrder(int no)
    {
        Order o = FakeData.Orders.First(x => x.No == no);
        return new DetailForm($"Sales Order {o.No}", "orders", new[]
        {
            new Group("Order", ("Order No.", $"{o.No}"), ("Status", o.Status), ("Customer", $"{o.Customer.CustNo} {o.Customer.Name1}"), ("Customer PO", o.CustomerPo),
                ("Order date", D(o.Date)), ("Delivery", D(o.Delivery)), ("Sales rep.", o.Rep), ("Net total", M(o.Net)))
        }, Lines(o));
    }

    public static Form ForInvoice(int no, string module)
    {
        Invoice i = FakeData.Invoices.First(x => x.No == no);
        return new DetailForm($"Invoice {i.No}", module, new[]
        {
            new Group("Invoice", ("Invoice No.", $"{i.No}"), ("Status", i.Status), ("Customer", $"{i.Customer.CustNo} {i.Customer.Name1}"), ("Order No.", $"{i.Order.No}"),
                ("Invoice date", D(i.Date)), ("Due date", D(i.Due)), ("Pmt. Terms", Rules.Terms.First(x => x.StartsWith(i.Customer.PaymentTerms))), ("Days overdue", $"{i.DaysOverdue}")),
            new Group("Amounts", ("Net", M(i.Net)), ("VAT", M(i.Vat)), ("Gross", M(i.Gross)), ("Open", M(i.Paid ? 0 : i.Gross)))
        }, Lines(i.Order));
    }

    // Any row without a richer card (users, number ranges).
    public static Form ForRow(string title, DataRow r) => new DetailForm(title, "admin", new[]
    {
        new Group("Details", r.Table.Columns.Cast<DataColumn>().Select(c => (c.ColumnName, r[c].ToString())).ToArray())
    });
}
