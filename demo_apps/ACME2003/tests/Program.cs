using System.Globalization;
using System.Text;
using FlaUI.Core.AutomationElements;
using FlaUI.Core.Definitions;
using Customer = AcmeBM2003.Customer;
using AcmeBM2003;
using Microsoft.VisualBasic.FileIO;

namespace UiTest;

// UiTest e2e   <exe> <dataDir>        enter the demo CSV through the real UI, compare with the answer key
// UiTest tree  <exe>                  dump the UI Automation tree of the New Customer card
// UiTest shots <exe> <outDir> [args]  screenshot every screen
// WARNING: e2e, tree and shots start the app with /reset, which restores the demo database.
public static class Program
{
    [MTAThread]
    public static int Main(string[] a)
    {
        Application.SetHighDpiMode(HighDpiMode.PerMonitorV2);   // real pixels in screenshots
        Console.OutputEncoding = Encoding.UTF8;
        if (a.Length >= 3 && a[0] == "e2e") return EndToEnd(a[1], a[2]);
        if (a.Length >= 2 && a[0] == "tree") return Tree(a[1]);
        if (a.Length >= 3 && a[0] == "shots") return Shots(a[1], a[2], string.Join(" ", a.Skip(3)));
        Console.WriteLine("Usage: UiTest e2e <exe> <dataDir> | tree <exe> | shots <exe> <outDir> [switches]");
        return 2;
    }

    // ---------------------------------------------------------------- end-to-end

    private static List<Dictionary<string, string>> ReadCsv(string file)
    {
        using var p = new TextFieldParser(file, Encoding.UTF8) { TextFieldType = FieldType.Delimited };
        p.SetDelimiters(",");
        string[] head = p.ReadFields();
        var rows = new List<Dictionary<string, string>>();
        while (!p.EndOfData) rows.Add(head.Zip(p.ReadFields()).ToDictionary(x => x.First, x => x.Second));
        return rows;
    }

    // What the agent has to catch before typing anything. Returns null when the row can be entered.
    private static string Precheck(Dictionary<string, string> r, out string country, out string terms, out string since)
    {
        terms = since = null;
        string code = r["Country"] == "Holland" ? "NL" : r["Country"];
        CountryInfo ci = Rules.Countries.FirstOrDefault(c => c.Prefix == code);
        country = ci?.Name;
        if (ci == null) return "country " + r["Country"];
        if (!ci.Pattern.IsMatch(Rules.NormalizeVat(r["VAT No"]))) return "VAT " + r["VAT No"];
        if (!DateTime.TryParseExact(r["Since"], "yyyy-MM-dd", CultureInfo.InvariantCulture, DateTimeStyles.None, out DateTime d)) return "date " + r["Since"];
        since = d.ToString("dd.MM.yyyy", CultureInfo.InvariantCulture);
        string key = r["Terms"] switch { "14 days" => "N14", "30 days" => "N30", "60 days" => "N60", "prepaid" => "PIA", _ => null };
        if (key == null) return "terms " + r["Terms"];
        terms = Rules.Terms.First(t => t.StartsWith(key));
        return null;
    }

    private static int EndToEnd(string exe, string dataDir)
    {
        var rows = ReadCsv(Path.Combine(dataDir, "acquired_customers.csv"));
        var expected = ReadCsv(Path.Combine(dataDir, "expected_results.csv")).ToDictionary(r => r["CustomerRef"]);
        int failed = 0, saved = 0, before = 0, popup = 0;

        using (var app = new App(exe, "/nologin /reset"))
        {
            app.WaitForMain();
            app.Menu("Customers", "New Customer...");
            AutomationElement card = app.Child("New Customer");
            foreach (Dictionary<string, string> r in rows)
            {
                string got, reason = Precheck(r, out string country, out string terms, out string since);
                if (reason != null) { got = "AGENT"; before++; }
                else
                {
                    Enter(card, r, country, terms, since);
                    (string no, reason) = Save(app, card);
                    got = no ?? "POPUP";
                    if (no != null) saved++; else popup++;
                }
                Dictionary<string, string> e = expected[r["CustomerRef"]];
                string want = e["Expected Cust. No."] != "" ? e["Expected Cust. No."] : e["Caught by"].StartsWith("Agent") ? "AGENT" : "POPUP";
                string code = want == "POPUP" ? e["Reason"].Contains("E-1023") ? "E-1023" : "W-0815" : "";
                bool ok = got == want && (reason ?? "").Contains(code);
                if (!ok) failed++;
                Console.WriteLine($"{(ok ? "ok  " : "FAIL")} {r["CustomerRef"]}  {got,-6} {reason?.ReplaceLineEndings(" ")}");
            }

            // Edit an existing customer. Its own VAT number must not count as a duplicate.
            app.Menu("Customers", "Customer List");
            AutomationElement list = app.Child("Customer List");
            App.Set(App.Field(list, "Search"), "meridian");
            AutomationElement grid = list.FindFirstDescendant(c => c.ByControlType(ControlType.DataGrid).Or(c.ByControlType(ControlType.Table)));
            App.DoubleClick(grid, App.Wait("row", () => grid.FindAllDescendants().FirstOrDefault(x => x.Properties.Name.ValueOrDefault?.Contains("Row 0") == true)));
            AutomationElement edit = app.Child("Customer 10417 - Meridian Office Supplies Ltd");
            App.Set(App.Field(edit, "Name 2"), "Goods In");
            App.Click(edit, "Save (F2)");
            App.Wait("edit saved", () => App.Find(edit, ControlType.Text, "Status: SAVED"));
        }

        // Read the database back and compare every stored field with the CSV.
        Store.Load();
        if (Store.Db.Customers.First(c => c.CustNo == 10417).Name2 != "Goods In" || Store.Db.Customers.Count != 23) { failed++; Console.WriteLine("FAIL edit of 10417"); }
        else Console.WriteLine("ok   edit of customer 10417");
        int checkedFields = 0;
        foreach (Dictionary<string, string> r in rows.Where(r => expected[r["CustomerRef"]]["Expected Cust. No."] != ""))
        {
            Precheck(r, out string country, out string terms, out string since);
            Customer c = Store.Db.Customers.First(x => x.CustNo == int.Parse(expected[r["CustomerRef"]]["Expected Cust. No."]));
            foreach ((string have, string want) in new[]
            {
                (c.Name1, r["Company"]), (c.Name2, r["Department"]), (c.VatId, r["VAT No"]), (c.Country, country), (c.Street, r["Street"]),
                (c.Zip, r["Postcode"]), (c.City, r["City"]), (c.Contact, r["Contact Name"]), (c.Email, r["Contact Email"]), (c.CustSince, since),
                (c.PaymentTerms, terms[..3]), (c.CreditLimit.ToString("0"), r["Credit Limit"]), (c.InvoiceVia, r["Invoice By"].ToUpperInvariant()),
                (c.TaxExempt ? "yes" : "no", r["Tax Exempt"])
            })
            {
                checkedFields++;
                if (have == want) continue;
                failed++;
                Console.WriteLine($"FAIL {r["CustomerRef"]}: stored '{have}', expected '{want}'");
            }
        }
        Console.WriteLine($"\n{saved} saved, {before} caught before entry, {popup} caught by app pop-ups; {checkedFields} stored fields compared; {failed} failure(s)");
        return failed == 0 && saved == 15 && before == 3 && popup == 2 ? 0 : 1;
    }

    private static void Enter(AutomationElement card, Dictionary<string, string> r, string country, string terms, string since)
    {
        App.Tab(card, "General");
        App.Set(App.Field(card, "Name 1"), r["Company"]);
        App.Set(App.Field(card, "Name 2"), r["Department"]);
        App.Set(App.Field(card, "Tax ID / VAT"), r["VAT No"]);
        App.Set(App.Field(card, "Ctry"), country);
        App.Set(App.Field(card, "Street"), r["Street"]);
        App.Set(App.Field(card, "ZIP/City"), r["Postcode"]);
        App.Set(App.Field(card, "ZIP/City", 1), r["City"]);
        App.Set(App.Field(card, "Contact"), r["Contact Name"]);
        App.Set(App.Field(card, "E-mail"), r["Contact Email"]);
        App.Set(App.Field(card, "Cust. since"), since);
        App.Tab(card, "Billing");
        App.Set(App.Field(card, "Pmt. Terms"), terms);
        App.Set(App.Field(card, "Cred. Lim."), r["Credit Limit"]);
        string via = r["Invoice By"] == "email" ? "E-mail" : "Post";
        App.Find(card, ControlType.RadioButton, via).Patterns.SelectionItem.Pattern.Select();
        var tax = App.Find(card, ControlType.CheckBox, "Tax exempt").Patterns.Toggle.Pattern;
        if ((tax.ToggleState.Value == ToggleState.On) != (r["Tax Exempt"] == "yes")) tax.Toggle();
    }

    // Returns the new customer number, or the text of the pop-up.
    private static (string No, string Error) Save(App app, AutomationElement card)
    {
        AutomationElement custNo = App.Field(card, "Cust. No.");
        App.Click(card, "Save (F2)");
        AutomationElement box = null;
        App.Wait("save result", () => (box = app.Dialog("ACME Business Manager")) ?? (App.Get(custNo) != "(new)" ? custNo : null));
        string no = null, error = null;
        if (box == null) no = App.Get(custNo);
        else
        {
            error = box.FindFirstDescendant(c => c.ByControlType(ControlType.Text)).Name;
            App.Click(box, "OK");
            App.Wait("pop-up closed", () => app.Dialog("ACME Business Manager") == null ? "" : null);
        }
        App.Wait("New enabled", () => App.Find(card, ControlType.Button, "New (F3)") is { IsEnabled: true } b ? b : null);
        App.Click(card, "New (F3)");
        App.Wait("form reset", () => App.Get(custNo) == "(new)" ? "" : null);
        return (no, error);
    }

    // ---------------------------------------------------------------- tree

    private static int Tree(string exe)
    {
        using var app = new App(exe, "/nologin /reset");
        app.WaitForMain();
        app.Menu("Customers", "New Customer...");
        AutomationElement card = app.Child("New Customer");
        foreach (string tab in new[] { "General", "Billing", "Contacts", "Notes" })
        {
            App.Tab(card, tab);
            Console.WriteLine($"\n===== tab {tab} =====");
            Dump(card, 0);
        }
        return 0;
    }

    private static void Dump(AutomationElement e, int depth)
    {
        System.Drawing.Rectangle r = e.Properties.BoundingRectangle.ValueOrDefault;
        ControlType type = e.Properties.ControlType.ValueOrDefault;
        Console.WriteLine($"{new string(' ', depth * 2)}{type} '{e.Properties.Name.ValueOrDefault}'  rect=({r.X},{r.Y},{r.Width}x{r.Height})");
        if (type is ControlType.ScrollBar or ControlType.TitleBar) return;
        foreach (AutomationElement k in e.FindAllChildren()) Dump(k, depth + 1);
    }

    // ---------------------------------------------------------------- screenshots

    private static int Shots(string exe, string dir, string args)
    {
        Directory.CreateDirectory(dir);
        int n = 0;
        string F(string name) => Path.Combine(dir, $"{++n:00}-{name}.png");

        if (args == "")
        {
            using var login = new App(exe, "/reset");
            AutomationElement splash = App.Wait("splash", () => login.Dialog("ACME Business Manager"));
            Thread.Sleep(900);
            App.Shot(splash, F("splash"));
            AutomationElement dlg = App.Wait("login", () => login.Dialog("Log On - ACME Business Manager"));
            Thread.Sleep(300);
            App.Shot(dlg, F("login"));
            App.Set(App.Field(dlg, "Password"), "demo");
            App.Click(dlg, "OK");
            login.WaitForMain();
            Thread.Sleep(500);
            App.Shot(login.Main, F("after-login"));
        }

        using var app = new App(exe, "/nologin /reset " + args);
        app.WaitForMain();
        Thread.Sleep(600);
        App.Shot(app.Main, F("main"));
        var transform = app.Main.Patterns.Transform.Pattern;
        var window = app.Main.Patterns.Window.Pattern;

        void Main(string name) { Thread.Sleep(350); App.Shot(app.Main, F(name)); }
        void CloseAll() { app.Menu("Window", "Close All"); Thread.Sleep(250); }

        // customer card: every tab, an error pop-up, list with the new customer
        app.Menu("Customers", "Customer List");
        app.Menu("Customers", "New Customer...");
        AutomationElement card = app.Child("New Customer");
        Main("new-customer-empty");
        Dictionary<string, string> r = ReadCsv(Path.Combine(AppContext.BaseDirectory, "acquired_customers.csv"))[0];
        Precheck(r, out string country, out string terms, out string since);
        Enter(card, r, country, terms, since);
        App.Shot(card, F("card-billing"));
        App.Tab(card, "General"); Thread.Sleep(150); App.Shot(card, F("card-general"));
        App.Tab(card, "Contacts"); Thread.Sleep(150); App.Shot(card, F("card-contacts"));
        App.Tab(card, "Notes"); Thread.Sleep(150); App.Shot(card, F("card-notes"));
        App.Click(card, "Save (F2)");
        App.Wait("saved", () => App.Find(card, ControlType.Text, "Status: SAVED"));
        Main("saved-and-list");
        App.Click(card, "New (F3)");
        Enter(card, r, country, terms, since);   // same VAT again
        App.Click(card, "Save (F2)");
        AutomationElement box = App.Wait("pop-up", () => app.Dialog("ACME Business Manager"));
        Thread.Sleep(300);
        App.Shot(box, F("error-dialog"));
        App.Click(box, "OK");
        Thread.Sleep(200);
        CloseAll();

        // modules: click each navigation button, open the first row's card
        foreach ((string module, string title) in new[]
        {
            ("Customers", "Customer List"), ("Vendors", "Vendor List"), ("Articles / Inventory", "Article List"), ("Sales Orders", "Sales Order List"),
            ("Invoices", "Invoice List"), ("Open Items", "Open Item List"), ("Administration", "User List")
        })
        {
            App.Click(app.Main, module);
            AutomationElement list = app.Child(title);
            AutomationElement grid = list.FindFirstDescendant(c => c.ByControlType(ControlType.DataGrid).Or(c.ByControlType(ControlType.Table)));
            Main("module-" + title.Replace(" ", "-").ToLowerInvariant());
            AutomationElement cell = grid.FindAllDescendants()
                .First(e => e.Name.Contains("Row 2"));
            App.DoubleClick(grid, cell);
            Main("detail-" + title.Replace(" ", "-").ToLowerInvariant());
            CloseAll();
        }
        App.Click(app.Main, "Reports");
        Main("report-revenue");
        CloseAll();
        app.Menu("Reports", "Inventory Valuation");
        Main("report-inventory");
        CloseAll();

        foreach ((string menu, string item, string title) in new[] { ("Administration", "Options...", "Options"), ("Help", "About ACME Business Manager...", "About ACME Business Manager") })
        {
            // Invoke blocks while the modal dialog is open, so run it on its own thread.
            var t = new Thread(() => { try { app.Menu(menu, item); } catch (Exception ex) { Console.WriteLine("menu: " + ex.Message); } }) { IsBackground = true };
            t.Start();
            AutomationElement d = App.Wait(title, () => app.Dialog(title));
            Thread.Sleep(300);
            App.Shot(d, F("dialog-" + title.Split(' ')[0].ToLowerInvariant()));
            App.Click(d, "OK");
            t.Join(3000);
        }

        // resizing
        app.Menu("Customers", "Customer List");
        app.Menu("Customers", "New Customer...");
        transform.Resize(500, 400);   // stops at the minimum size
        Main("resized-small");
        window.SetWindowVisualState(WindowVisualState.Maximized);
        Main("maximized");
        app.Child("New Customer").Patterns.Window.Pattern.SetWindowVisualState(WindowVisualState.Maximized);
        Main("maximized-child");
        return 0;
    }
}
