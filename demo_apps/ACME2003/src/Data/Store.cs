using System.Globalization;
using System.Text.RegularExpressions;
using System.Xml.Serialization;

namespace AcmeBM2003
{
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
}
