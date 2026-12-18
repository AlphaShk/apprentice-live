using System.Drawing.Drawing2D;

namespace AcmeBM2003;

public record ReportColumn(string Title, float Weight, bool Right = false);
public record Report(string Title, string Selection, ReportColumn[] Columns, List<string[]> Rows, string[] Total);

public static class Reports
{
    public static readonly (string Name, Func<Report> Build)[] All =
    {
        ("Revenue by Customer", Revenue), ("Open Items Aging", Aging), ("Inventory Valuation", Inventory),
        ("Credit Limit Utilization", Credit), ("Customer Master List", Master)
    };

    private static string N(decimal d) => d.ToString("N2");
    private static string P(decimal part, decimal whole) => whole == 0 ? "-" : (part / whole).ToString("0.0 %");

    private static Report Revenue()
    {
        decimal total = FakeData.Invoices.Sum(i => i.Net);
        var rows = FakeData.Invoices.GroupBy(i => i.Customer).OrderByDescending(g => g.Sum(i => i.Net))
            .Select(g => new[] { $"{g.Key.CustNo}", g.Key.Name1, g.Key.Country, $"{g.Count()}", N(g.Sum(i => i.Net)), P(g.Sum(i => i.Net), total) }).ToList();
        return new Report("Revenue by Customer",
            $"Invoice date {FakeData.Invoices.Min(i => i.Date):dd.MM.yyyy} - {FakeData.Invoices.Max(i => i.Date):dd.MM.yyyy}, net values in EUR",
            new ReportColumn[] { new("Cust. No.", 10), new("Name", 34), new("Country", 17), new("Invoices", 10, true), new("Revenue", 17, true), new("Share", 12, true) },
            rows, new[] { "", "Total", "", $"{FakeData.Invoices.Count}", N(total), "100.0 %".Replace(".", System.Globalization.CultureInfo.CurrentCulture.NumberFormat.NumberDecimalSeparator) });
    }

    private static Report Aging()
    {
        decimal Sum(IEnumerable<Invoice> s, int from, int to) => s.Where(i => i.DaysOverdue >= from && i.DaysOverdue <= to).Sum(i => i.Gross);
        string[] Line(string no, string name, List<Invoice> s) =>
            new[] { no, name, N(Sum(s, 0, 0)), N(Sum(s, 1, 30)), N(Sum(s, 31, 60)), N(Sum(s, 61, 9999)), N(s.Sum(i => i.Gross)) };
        List<Invoice> open = FakeData.OpenItems.ToList();
        return new Report("Open Items Aging", $"Key date {DateTime.Today:dd.MM.yyyy}, days overdue, gross values in EUR",
            new ReportColumn[] { new("Cust. No.", 10), new("Name", 30), new("Not due", 12, true), new("1-30", 12, true), new("31-60", 12, true), new("> 60", 12, true), new("Total", 12, true) },
            open.GroupBy(i => i.Customer).OrderBy(g => g.Key.CustNo).Select(g => Line($"{g.Key.CustNo}", g.Key.Name1, g.ToList())).ToList(),
            Line("", "Total", open));
    }

    private static Report Inventory() => new("Inventory Valuation", $"Key date {DateTime.Today:dd.MM.yyyy}, all bins, cost values in EUR",
        new ReportColumn[] { new("Art. No.", 10), new("Description", 42), new("Unit", 7), new("Stock", 11, true), new("Cost", 12, true), new("Value", 18, true) },
        FakeData.Articles.Select(a => new[] { a.No, a.Name, a.Unit, $"{a.Stock}", N(a.Cost), N(a.Stock * a.Cost) }).ToList(),
        new[] { "", "Total", "", "", "", N(FakeData.Articles.Sum(a => a.Stock * a.Cost)) });

    // These two read the live customer table, so newly entered customers show up.
    private static Report Credit()
    {
        decimal Open(Customer c) => FakeData.OpenItems.Where(i => i.Customer.CustNo == c.CustNo).Sum(i => i.Gross);
        return new Report("Credit Limit Utilization", $"Key date {DateTime.Today:dd.MM.yyyy}, values in EUR",
            new ReportColumn[] { new("Cust. No.", 10), new("Name", 40), new("Credit limit", 17, true), new("Open items", 17, true), new("Used", 16, true) },
            Store.Db.Customers.Select(c => new[] { $"{c.CustNo}", c.Name1, N(c.CreditLimit), N(Open(c)), P(Open(c), c.CreditLimit) }).ToList(),
            new[] { "", "Total", N(Store.Db.Customers.Sum(c => c.CreditLimit)), N(Store.Db.Customers.Sum(Open)), "" });
    }

    private static Report Master() => new("Customer Master List", "All customers, sorted by customer number",
        new ReportColumn[] { new("Cust. No.", 10), new("Name", 34), new("Tax ID / VAT", 18), new("ZIP", 10), new("City", 18), new("Pmt.", 8) },
        Store.Db.Customers.Select(c => new[] { $"{c.CustNo}", c.Name1, Rules.NormalizeVat(c.VatId), c.Zip, c.City, c.PaymentTerms }).ToList(),
        new[] { "", $"{Store.Db.Customers.Count} customers", "", "", "", "" });
}

// Print preview window.
public class ReportForm : AppForm
{
    private readonly ReportView view;
    private readonly ToolStripLabel lblPage = new();
    private readonly ToolStripButton btnPrev, btnNext;

    public ReportForm(Report report)
    {
        Text = "Report: " + report.Title;
        Module = "reports";
        ClientSize = new Size(800, 560);
        MinimumSize = new Size(420, 280);

        view = new ReportView(report) { Dock = DockStyle.Fill };
        var strip = new ToolStrip { GripStyle = ToolStripGripStyle.Hidden, Font = Ui.Font, ImageScalingSize = new Size(Ui.S(this, 16), Ui.S(this, 16)) };
        strip.Items.Add(new ToolStripButton("Print", Icons.Get("print", strip.ImageScalingSize.Width)) { Enabled = false, ToolTipText = "No printer assigned to this workstation" });
        strip.Items.Add(new ToolStripSeparator());
        btnPrev = new ToolStripButton("< Previous", null, (_, _) => Go(-1));
        btnNext = new ToolStripButton("Next >", null, (_, _) => Go(1));
        strip.Items.AddRange(new ToolStripItem[] { btnPrev, lblPage, btnNext, new ToolStripSeparator(), new ToolStripLabel("Zoom") });
        var zoom = new ToolStripComboBox { DropDownStyle = ComboBoxStyle.DropDownList, AutoSize = false, Width = Ui.S(this, 70), FlatStyle = FlatStyle.System };
        zoom.Items.AddRange(new object[] { "75%", "100%", "125%", "150%" });
        zoom.SelectedIndex = 1;
        zoom.SelectedIndexChanged += (_, _) => view.SetZoom(int.Parse(zoom.Text.TrimEnd('%')) / 100f);
        strip.Items.Add(zoom);
        strip.Items.Add(new ToolStripSeparator());
        strip.Items.Add(new ToolStripButton("Close", null, (_, _) => Close()));

        Controls.Add(view);
        Controls.Add(strip);
        EndInit();
        Go(0);
    }

    private void Go(int step)
    {
        view.Page += step;
        lblPage.Text = $"Page {view.Page + 1} of {view.PageCount}";
        btnPrev.Enabled = view.Page > 0;
        btnNext.Enabled = view.Page < view.PageCount - 1;
    }
}

// Draws one A4 page of a report on a gray desk. Page units are 1/96 inch.
public class ReportView : ScrollableControl
{
    private const int PageW = 794, PageH = 1123, Left0 = 60, Right0 = 734, Top0 = 190, RowH = 20, PerPage = 40;
    private readonly Report report;
    private readonly string printed = DateTime.Now.ToString("dd.MM.yyyy HH:mm");
    private float zoom = 1f;
    private int page;

    public ReportView(Report r)
    {
        report = r;
        DoubleBuffered = ResizeRedraw = true;
        AutoScroll = true;
        BackColor = Color.FromArgb(150, 150, 150);
    }

    public int PageCount => Math.Max(1, (report.Rows.Count + PerPage - 1) / PerPage);

    public int Page
    {
        get => page;
        set { page = Math.Clamp(value, 0, PageCount - 1); AutoScrollPosition = Point.Empty; UpdateSize(); }
    }

    public void SetZoom(float z) { zoom = z; UpdateSize(); }

    private float K => zoom * Ui.Zoom * DeviceDpi / 96f;

    private void UpdateSize()
    {
        AutoScrollMinSize = new Size((int)((PageW + 40) * K), (int)((PageH + 40) * K));
        Invalidate();
    }

    protected override void OnHandleCreated(EventArgs e) { base.OnHandleCreated(e); UpdateSize(); }
    protected override void OnScroll(ScrollEventArgs se) { base.OnScroll(se); Invalidate(); }
    protected override void OnMouseWheel(MouseEventArgs e) { base.OnMouseWheel(e); Invalidate(); }
    protected override void OnMouseDown(MouseEventArgs e) { base.OnMouseDown(e); Focus(); }

    protected override void OnPaint(PaintEventArgs e)
    {
        Graphics g = e.Graphics;
        g.SmoothingMode = SmoothingMode.AntiAlias;
        g.TextRenderingHint = System.Drawing.Text.TextRenderingHint.AntiAliasGridFit;
        float x = Math.Max(20 * K, (ClientSize.Width - PageW * K) / 2);
        g.TranslateTransform(AutoScrollPosition.X + x, AutoScrollPosition.Y + 20 * K);
        g.ScaleTransform(K, K);

        g.FillRectangle(Brushes.DimGray, 4, 4, PageW, PageH);
        g.FillRectangle(Brushes.White, 0, 0, PageW, PageH);
        g.DrawRectangle(Pens.Black, 0, 0, PageW, PageH);

        using var body = new Font("Arial", 11, GraphicsUnit.Pixel);
        using var bold = new Font("Arial", 11, FontStyle.Bold, GraphicsUnit.Pixel);
        using var title = new Font("Times New Roman", 25, FontStyle.Bold, GraphicsUnit.Pixel);
        using var line = new Pen(Color.Black, 1.4f);
        using var thin = new Pen(Color.Silver, 0.7f);
        using var shade = new SolidBrush(Color.FromArgb(228, 228, 228));
        using var right = new StringFormat { Alignment = StringAlignment.Far };

        g.DrawString("ACME Distribution GmbH", bold, Brushes.Black, Left0, 48);
        g.DrawString("Client 100 / ACME_PROD", body, Brushes.Black, Left0, 64);
        g.DrawString("Printed: " + printed, body, Brushes.Black, Right0, 48, right);
        g.DrawString("User: ADMIN", body, Brushes.Black, Right0, 64, right);
        g.DrawLine(line, Left0, 86, Right0, 86);
        g.DrawString(report.Title, title, Brushes.Black, Left0 - 4, 98);
        g.DrawString("Selection: " + report.Selection, body, Brushes.Black, Left0, 134);

        float y = Top0 - 26;
        g.FillRectangle(shade, Left0, y, Right0 - Left0, 22);
        g.DrawLine(line, Left0, y + 22, Right0, y + 22);
        Row(g, report.Columns.Select(c => c.Title).ToArray(), bold, y + 4);
        y = Top0 + 2;
        foreach (string[] r in report.Rows.Skip(page * PerPage).Take(PerPage))
        {
            Row(g, r, body, y + 3);
            g.DrawLine(thin, Left0, y + RowH, Right0, y + RowH);
            y += RowH;
        }
        if (page == PageCount - 1)
        {
            g.DrawLine(line, Left0, y + 3, Right0, y + 3);
            Row(g, report.Total, bold, y + 8);
            g.DrawLine(line, Left0, y + 26, Right0, y + 26);
            g.DrawLine(line, Left0, y + 29, Right0, y + 29);
        }
        g.DrawString("ACME Business Manager 2003, v" + Ui.Version, body, Brushes.Gray, Left0, PageH - 60);
        g.DrawString($"Page {page + 1} of {PageCount}", body, Brushes.Gray, Right0, PageH - 60, right);
    }

    private void Row(Graphics g, string[] cells, Font f, float y)
    {
        float sum = report.Columns.Sum(c => c.Weight), x = Left0;
        for (int i = 0; i < cells.Length; i++)
        {
            float w = report.Columns[i].Weight / sum * (Right0 - Left0);
            using var sf = new StringFormat
            {
                Alignment = report.Columns[i].Right ? StringAlignment.Far : StringAlignment.Near,
                Trimming = StringTrimming.EllipsisCharacter, FormatFlags = StringFormatFlags.NoWrap
            };
            g.DrawString(cells[i], f, Brushes.Black, new RectangleF(x, y, w, 16), sf);
            x += w;
        }
    }
}
