using System.Data;

namespace AcmeBM2003;

public record Vendor(int No, string Name, string Country, string City, string Category, string Contact, string Terms, decimal Balance, string Status);
public record Article(string No, string Name, string Group, string Unit, int Stock, int MinStock, string Bin, decimal Cost, decimal Price, Vendor Vendor)
{
    public string Status => Stock == 0 ? "Out of stock" : Stock < MinStock ? "Reorder" : "OK";
}
public record OrderLine(Article Article, int Qty)
{
    public decimal Net => Qty * Article.Price;
}
public record Order(int No, DateTime Date, Customer Customer, string CustomerPo, List<OrderLine> Lines, DateTime Delivery, string Rep, string Status)
{
    public decimal Net => Lines.Sum(l => l.Net);
}
public record Invoice(int No, Order Order, DateTime Date, DateTime Due, bool Paid)
{
    public Customer Customer => Order.Customer;
    public decimal Net => Order.Net;
    public decimal Vat => Customer.Country == "Germany" ? Math.Round(Net * 0.19m, 2) : 0m;   // intra-EU / export: 0 %
    public decimal Gross => Net + Vat;
    public int DaysOverdue => Paid ? 0 : Math.Max(0, (DateTime.Today - Due).Days);
    public string Status => Paid ? "Paid" : DaysOverdue > 0 ? "Overdue" : "Open";
}

// Read-only demo data for every module except Customers. Generated with a fixed seed, so it
// is the same on every start; dates are relative to today so it never looks stale.
// Invoices are derived from orders and open items from invoices, so the numbers agree.
public static class FakeData
{
    public static readonly List<Vendor> Vendors = new();
    public static readonly List<Article> Articles = new();
    public static readonly List<Order> Orders = new();
    public static readonly List<Invoice> Invoices = new();
    public static IEnumerable<Invoice> OpenItems => Invoices.Where(i => !i.Paid);

    private static readonly string[] VendorRows =
    {
        "Hartmann Verpackung GmbH|Germany|Kassel|Packaging|Ute Hartmann", "Nordlicht Papier AG|Germany|Flensburg|Paper|Jens Petersen",
        "Schraubenwerk Lippe GmbH|Germany|Detmold|Fasteners|Frank Möller", "Elbtal Werkzeuge KG|Germany|Dresden|Tools|Heike Richter",
        "Rheinland Lagertechnik GmbH|Germany|Duisburg|Warehouse|Uwe Schmitz", "Büro Kontor Franken OHG|Germany|Bamberg|Office|Anja Vogel",
        "Isartal Klebstoffe GmbH|Germany|Landshut|Adhesives|Markus Lechner", "Saar Arbeitsschutz GmbH|Germany|Saarlouis|Safety|Nicole Braun",
        "Donau Kunststoff GmbH|Austria|Krems|Packaging|Franz Gruber", "Tauern Stahlwaren GmbH|Austria|Villach|Tools|Elisabeth Moser",
        "Papeterie du Rhône SA|France|Valence|Paper|Luc Garnier", "Outillage Bressan SARL|France|Bourg-en-Bresse|Tools|Sophie Perrin",
        "Cartonnages Vosgiens SAS|France|Épinal|Packaging|Denis Claudel", "Imballaggi Padani S.p.A.|Italy|Piacenza|Packaging|Paolo Conti",
        "Viteria Brianza S.r.l.|Italy|Monza|Fasteners|Chiara Galli", "Colle Adriatiche S.r.l.|Italy|Rimini|Adhesives|Davide Serra",
        "Maas Magazijninrichting B.V.|Netherlands|Venlo|Warehouse|Joost Peeters", "Waddenzee Safety B.V.|Netherlands|Harlingen|Safety|Femke Visser",
        "Schelde Kantoor NV|Belgium|Antwerpen|Office|Wim Claes", "Ardennes Outils SPRL|Belgium|Bastogne|Tools|Julie Lambert",
        "Vistula Opakowania Sp. z o.o.|Poland|Toruń|Packaging|Marek Zieliński", "Tatra Śruby S.A.|Poland|Nowy Targ|Fasteners|Ewa Krawczyk",
        "Odra Papier Sp. z o.o.|Poland|Opole|Paper|Piotr Mazur", "Morava Nástroje s.r.o.|Czech Republic|Olomouc|Tools|Petr Svoboda",
        "Bohemia Regály a.s.|Czech Republic|Plzeň|Warehouse|Lenka Dvorská", "Ebro Cintas S.L.|Spain|Zaragoza|Adhesives|Raúl Navarro",
        "Seguridad Cantábrica S.A.|Spain|Santander|Safety|Marta Ibáñez", "Pennine Fasteners Ltd|United Kingdom|Huddersfield|Fasteners|Simon Hartley",
        "Severn Valley Paper Ltd|United Kingdom|Worcester|Paper|Helen Price", "Shannon Workwear Ltd|Ireland|Limerick|Safety|Conor Walsh",
        "Öresund Emballage AB|Sweden|Helsingborg|Packaging|Anders Holm", "Dalarna Verktyg AB|Sweden|Falun|Tools|Maria Ek",
        "Limfjord Lagerteknik A/S|Denmark|Aalborg|Warehouse|Søren Krogh", "Fyn Kontorartikler ApS|Denmark|Odense|Office|Lise Madsen",
        "Harz Etiketten GmbH|Germany|Goslar|Office|Torsten Brandt", "Küsten Spedition Janssen KG|Germany|Emden|Freight|Hinrich Janssen"
    };

    // group | unit | base cost | product | variants
    private static readonly string[] ArticleRows =
    {
        "Packaging|PC|0.42|Shipping carton 1-wall|200x150x100,300x200x150,400x300x200,600x400x300", "Packaging|PC|1.15|Shipping carton 2-wall|400x300x300,600x400x400,800x600x500",
        "Packaging|ROL|8.90|Stretch film 23 my|transparent,black", "Packaging|ROL|14.60|Bubble wrap 100 m|50 cm,100 cm,150 cm", "Packaging|BAG|11.20|Packing chips 400 l|standard,organic",
        "Adhesives|ROL|1.35|Packing tape PP 66 m|brown,transparent,\"FRAGILE\"", "Adhesives|ROL|4.80|Double-sided tape 25 m|19 mm,38 mm", "Adhesives|PC|3.60|Construction adhesive 310 ml|white,grey",
        "Paper|PAK|2.95|Copy paper 80 g, 500 sheets|A4 white,A3 white,A4 yellow,A4 blue", "Paper|ROL|0.85|Thermal roll 80x80|12 m core,17 m core", "Paper|ROL|21.50|Kraft paper 70 g, 250 m|50 cm,75 cm",
        "Office|PC|1.90|Lever arch file A4, 80 mm|blue,black,red,green", "Office|BOX|3.40|Ballpoint pens, 50 pcs|blue,black", "Office|ROL|9.80|Address labels 99x199|500 pcs,1000 pcs",
        "Fasteners|BOX|6.70|Hex bolt DIN 933 M8, 200 pcs|x20,x30,x40,x60", "Fasteners|BOX|4.10|Hex nut DIN 934, 500 pcs|M6,M8,M10", "Fasteners|BOX|7.25|Chipboard screw, 500 pcs|4x30,4x50,5x70",
        "Tools|PC|12.40|Combination pliers|160 mm,180 mm,200 mm", "Tools|SET|28.90|Screwdriver set|6 pcs,12 pcs", "Tools|PC|4.95|Safety cutter|standard,auto-retract", "Tools|PC|39.00|Tape dispenser, bench type|50 mm,75 mm",
        "Safety|PAA|1.75|Work gloves nitrile|size 8,size 9,size 10,size 11", "Safety|PC|6.30|Safety helmet EN 397|white,yellow", "Safety|PC|3.15|High-vis vest class 2|M/L,XL/XXL", "Safety|PC|22.80|First aid kit DIN 13157|case,wall cabinet",
        "Warehouse|PC|9.60|Euro container 600x400|H 120,H 220,H 320", "Warehouse|PC|148.00|Boltless shelving 1800x900|5 shelves,6 shelves", "Warehouse|PC|219.00|Hand pallet truck 2500 kg|standard,quicklift"
    };

    static FakeData()
    {
        var rnd = new Random(2003);
        DateTime today = DateTime.Today;
        string[] terms = { "N14", "N30", "N30", "N30", "N60" };

        int no = 70010;
        foreach (string[] v in VendorRows.Select(r => r.Split('|')))
            Vendors.Add(new Vendor(no += rnd.Next(1, 8), v[0], v[1], v[2], v[3], v[4], terms[rnd.Next(5)],
                rnd.Next(4) == 0 ? 0m : rnd.Next(18000, 2450000) / 100m, rnd.Next(14) == 0 ? "Blocked" : "Active"));

        int group = 10;
        foreach (string[] a in ArticleRows.Select(r => r.Split('|')))
        {
            List<Vendor> sources = Vendors.Where(v => v.Category == a[0]).ToList();
            Vendor source = sources[rnd.Next(sources.Count)];
            decimal cost = decimal.Parse(a[2], System.Globalization.CultureInfo.InvariantCulture);
            int variant = 0;
            foreach (string x in a[4].Split(','))
            {
                int min = rnd.Next(2, 12) * (cost > 30 ? 2 : 25);
                int roll = rnd.Next(12);
                int stock = roll == 0 ? 0 : roll == 1 ? rnd.Next(1, min) : min + rnd.Next(min * 5);
                decimal c = Math.Round(cost * (1 + 0.28m * variant), 2);
                Articles.Add(new Article($"{group}-{100 + variant * 10}", $"{a[3]}, {x}", a[0], a[1], stock, min,
                    $"{(char)('A' + rnd.Next(6))}{rnd.Next(1, 25):00}-{rnd.Next(1, 6)}", c, Math.Round(c * 1.62m, 1), source));
                variant++;
            }
            group++;
        }

        List<Customer> customers = Store.Seed();
        string[] reps = { "MBAUER", "SKLEIN", "TJANSEN", "PWOLF" };
        int orderNo = 2400310, invoiceNo = 900482;
        const int count = 100;
        for (int i = 0; i < count; i++)
        {
            DateTime date = Workday(today.AddDays(-220 + i * 220 / count));
            Customer c = customers[(int)(Math.Pow(rnd.NextDouble(), 1.15) * customers.Count)];
            var lines = new List<OrderLine>();
            foreach (Article a in Articles.OrderBy(_ => rnd.Next()).Take(rnd.Next(2, 7)).ToList())
                lines.Add(new OrderLine(a, a.Price > 60 ? rnd.Next(1, 5) : rnd.Next(1, 10) * 10));
            DateTime delivery = Workday(date.AddDays(rnd.Next(4, 11)));
            // Draw every random number each time, so the data does not change from day to day.
            bool cancelled = rnd.Next(25) == 0, latePayer = rnd.Next(5) < 2;
            int invoiceStep = rnd.Next(1, 3);
            string status = delivery < today ? cancelled ? "Cancelled" : "Invoiced"
                : (today - date).Days > 4 ? "Picking" : "Open";
            var order = new Order(orderNo += rnd.Next(1, 4), date, c, $"{"PO,B,EK,REQ".Split(',')[rnd.Next(4)]}-{rnd.Next(10000, 99999)}",
                lines, delivery, reps[rnd.Next(reps.Length)], status);
            Orders.Add(order);
            if (status != "Invoiced") continue;

            int days = c.PaymentTerms switch { "N14" => 14, "N60" => 60, "PIA" => 0, _ => 30 };
            DateTime due = delivery.AddDays(days);
            bool paid = c.PaymentTerms == "PIA" || due < today.AddDays(latePayer ? -120 : 0);
            Invoices.Add(new Invoice(invoiceNo += invoiceStep, order, delivery, due, paid));
        }
    }

    private static DateTime Workday(DateTime d) =>
        d.DayOfWeek == DayOfWeek.Saturday ? d.AddDays(2) : d.DayOfWeek == DayOfWeek.Sunday ? d.AddDays(1) : d;

    // "Header:type:width" per column.
    public static DataTable Table(params string[] columns)
    {
        var t = new DataTable();
        foreach (string[] p in columns.Select(c => c.Split(':')))
        {
            Type type = p[1] switch { "int" => typeof(int), "decimal" => typeof(decimal), "date" => typeof(DateTime), _ => typeof(string) };
            t.Columns.Add(p[0], type).ExtendedProperties["w"] = int.Parse(p[2]);
        }
        return t;
    }

    public static DataTable VendorTable()
    {
        DataTable t = Table("Vendor No.:int:75", "Name:string:210", "Ctry:string:100", "City:string:110", "Category:string:85",
            "Contact:string:120", "Pmt.:string:45", "Balance EUR:decimal:85", "Status:string:65");
        foreach (Vendor v in Vendors) t.Rows.Add(v.No, v.Name, v.Country, v.City, v.Category, v.Contact, v.Terms, v.Balance, v.Status);
        return t;
    }

    public static DataTable ArticleTable()
    {
        DataTable t = Table("Art. No.:string:70", "Description:string:240", "Group:string:80", "Unit:string:45", "Stock:int:60",
            "Min. Stock:int:70", "Bin:string:60", "Cost EUR:decimal:70", "Price EUR:decimal:70", "Status:string:85");
        foreach (Article a in Articles) t.Rows.Add(a.No, a.Name, a.Group, a.Unit, a.Stock, a.MinStock, a.Bin, a.Cost, a.Price, a.Status);
        return t;
    }

    public static DataTable OrderTable()
    {
        DataTable t = Table("Order No.:int:75", "Date:date:75", "Cust. No.:int:65", "Customer:string:200", "Customer PO:string:85",
            "Items:int:45", "Net EUR:decimal:80", "Delivery:date:75", "Sales Rep.:string:75", "Status:string:75");
        foreach (Order o in Enumerable.Reverse(Orders))
            t.Rows.Add(o.No, o.Date, o.Customer.CustNo, o.Customer.Name1, o.CustomerPo, o.Lines.Count, o.Net, o.Delivery, o.Rep, o.Status);
        return t;
    }

    public static DataTable InvoiceTable()
    {
        DataTable t = Table("Invoice No.:int:75", "Date:date:75", "Cust. No.:int:65", "Customer:string:200", "Order No.:int:75",
            "Net EUR:decimal:80", "VAT EUR:decimal:75", "Gross EUR:decimal:80", "Due:date:75", "Status:string:70");
        foreach (Invoice i in Enumerable.Reverse(Invoices))
            t.Rows.Add(i.No, i.Date, i.Customer.CustNo, i.Customer.Name1, i.Order.No, i.Net, i.Vat, i.Gross, i.Due, i.Status);
        return t;
    }

    public static DataTable OpenItemTable()
    {
        DataTable t = Table("Invoice No.:int:75", "Cust. No.:int:65", "Customer:string:210", "Date:date:75", "Due:date:75",
            "Days overdue:int:80", "Open EUR:decimal:85", "Dunning level:int:85", "Status:string:75");
        foreach (Invoice i in OpenItems.OrderBy(i => i.Due))
            t.Rows.Add(i.No, i.Customer.CustNo, i.Customer.Name1, i.Date, i.Due, i.DaysOverdue, i.Gross, Math.Min(3, i.DaysOverdue / 14), i.Status);
        return t;
    }

    public static DataTable UserTable()
    {
        DataTable t = Table("User:string:80", "Full name:string:150", "Department:string:110", "Role:string:130", "Last login:string:120", "Workstation:string:90", "Status:string:65");
        string At(int daysAgo, string time) => DateTime.Today.AddDays(-daysAgo).ToString("dd.MM.yyyy ") + time;
        t.Rows.Add("ADMIN", "System Administrator", "IT", "Administrator", At(1, "17:42"), "WS-0142", "Active");
        t.Rows.Add("MBAUER", "Martina Bauer", "Sales", "Sales clerk", At(0, "07:58"), "WS-0117", "Active");
        t.Rows.Add("SKLEIN", "Stefan Klein", "Sales", "Sales clerk", At(0, "08:14"), "WS-0118", "Active");
        t.Rows.Add("TJANSEN", "Tobias Jansen", "Sales", "Sales manager", At(2, "16:20"), "WS-0121", "Active");
        t.Rows.Add("PWOLF", "Petra Wolf", "Sales", "Sales clerk", At(1, "15:03"), "WS-0119", "Active");
        t.Rows.Add("GHOFFMANN", "Gerd Hoffmann", "Finance", "Credit supervisor", At(0, "08:31"), "WS-0130", "Active");
        t.Rows.Add("IKOCH", "Ingrid Koch", "Finance", "Accountant", At(0, "07:45"), "WS-0131", "Active");
        t.Rows.Add("RSCHULZ", "Rainer Schulz", "Warehouse", "Warehouse clerk", At(6, "14:11"), "WH-0007", "Active");
        t.Rows.Add("BLANG", "Birgit Lang", "Purchasing", "Purchaser", At(1, "12:26"), "WS-0125", "Active");
        t.Rows.Add("HNEUMANN", "Horst Neumann", "Finance", "Accountant", "30.09.2011 16:55", "PC-NEUMANN", "Locked");
        t.Rows.Add("MIGRATION", "Data migration (batch)", "IT", "Batch user", "02.01.2004 08:00", "SRV01", "Locked");
        t.Rows.Add("BACKUP", "Nightly backup (batch)", "IT", "Batch user", At(0, "02:00"), "SRV01", "Active");
        return t;
    }

    public static DataTable NumberRangeTable()
    {
        DataTable t = Table("Object:string:130", "Range:string:50", "From:int:80", "To:int:80", "Last used:int:80", "Warning at:string:80", "Assignment:string:90");
        t.Rows.Add("Customers", "01", 10000, 19999, Store.Db.NextCustNo - 1, "90 %", "Internal");
        t.Rows.Add("Vendors", "01", 70000, 79999, Vendors[^1].No, "90 %", "Internal");
        t.Rows.Add("Sales orders", "24", 2400000, 2499999, Orders[^1].No, "95 %", "Internal");
        t.Rows.Add("Invoices", "01", 900000, 999999, Invoices[^1].No, "95 %", "Internal");
        t.Rows.Add("Credit notes", "01", 800000, 899999, 800117, "95 %", "Internal");
        t.Rows.Add("Purchase orders", "45", 4500000, 4599999, 4508812, "95 %", "Internal");
        t.Rows.Add("Delivery notes", "80", 8000000, 8099999, 8031145, "95 %", "Internal");
        t.Rows.Add("Accounting documents", "01", 100000, 199999, 187204, "85 %", "Internal");
        return t;
    }
}
