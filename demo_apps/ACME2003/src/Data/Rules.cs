using System.Globalization;
using System.Text.RegularExpressions;
using System.Xml.Serialization;

namespace AcmeBM2003
{
    // Ported unchanged from v1. The demo answer key depends on this logic.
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
}
