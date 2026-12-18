using System.Globalization;
using System.Text.RegularExpressions;
using System.Xml.Serialization;

namespace AcmeBM2003
{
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

        // New since the .NET 8 version. Left out of the XML when empty.
        public string Notes = "";
        public List<ContactPerson> Contacts = new List<ContactPerson>();
        public bool ShouldSerializeNotes() { return !string.IsNullOrEmpty(Notes); }
        public bool ShouldSerializeContacts() { return Contacts.Count > 0; }
    }

    public class ContactPerson
    {
        public string Name = "";
        public string Function = "";
        public string Phone = "";
        public string Email = "";
    }

    [XmlRoot("CustomerMaster")]
    public class CustomerDb
    {
        public int NextCustNo = 10423;
        [XmlElement("Customer")]
        public List<Customer> Customers = new List<Customer>();
    }
}
