// FIBU-EINGANG 2.3. One screen, checks only when booking, one flat file.
// Exact strings and order: docs/knowledge/DEMO_APP.md.
using System;
using System.Collections.Generic;
using System.Drawing;
using System.Globalization;
using System.IO;
using System.Text;
using System.Text.RegularExpressions;
using System.Windows.Forms;

namespace FibuEingang
{
    internal static class Program
    {
        [STAThread]
        private static void Main(string[] args)
        {
            bool reset = false;
            foreach (string arg in args)
            {
                if (string.Equals(arg, "/reset", StringComparison.OrdinalIgnoreCase)) reset = true;
            }
            // Classic grey 3D controls: visual styles stay off on purpose.
            Application.SetCompatibleTextRenderingDefault(false);
            Application.Run(new MainForm(reset));
        }
    }

    internal sealed class Supplier
    {
        public readonly string Name;
        public readonly bool Blocked;

        public Supplier(string name, bool blocked)
        {
            Name = name;
            Blocked = blocked;
        }
    }

    internal sealed class MainForm : Form
    {
        private const decimal ApprovalLimit = 10000m;

        // Pinned so 1.234,56 and dd.MM.yyyy do not follow whatever "German (Austria)"
        // the machine happens to have installed.
        private static readonly CultureInfo De = FixedGerman();

        private static readonly Regex AmountPattern = new Regex(
            @"^(\d{1,3}(\.\d{3})+|\d+)(,\d{1,2})?$", RegexOptions.Compiled);

        private static readonly HashSet<string> CostCenters =
            new HashSet<string> { "1000", "2000", "3100", "4200" };

        private readonly Dictionary<string, Supplier> suppliers = new Dictionary<string, Supplier>();
        private readonly HashSet<string> booked = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        private readonly string dataFile;
        private int nextNumber = 1;
        private bool editing;

        private GroupBox Frame1;
        private TextBox Text1, Text2, Text3, Text4, Text5, Text6, Text7, Text8, Text9;
        private ComboBox Combo1, Combo2;
        private CheckBox Check1;
        private Button Command1, Command2, Command3;
        private ListView ListView1;
        private StatusBar StatusBar1;

        public MainForm(bool reset)
        {
            AddSupplier("4711", "Holzbau Maier GmbH", false);
            AddSupplier("4712", "Elektro Novak KG", false);
            AddSupplier("4720", "Papier & Druck Wien", false);
            AddSupplier("4733", "Alpen Logistik AG", false);
            AddSupplier("4750", "Bäckerei Schuster", false);
            AddSupplier("4799", "Müller Reinigung e.U.", true);
            AddSupplier("5001", "Donau IT Services GmbH", false);
            AddSupplier("5002", "Steirische Obst eGen", false);

            string dir = Path.Combine(
                Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
                "FibuEingang");
            Directory.CreateDirectory(dir);
            dataFile = Path.Combine(dir, "belege.dat");
            if (reset && File.Exists(dataFile)) File.Delete(dataFile);

            BuildUi();
            LoadData();
            SetEditing(false);
            SetStatus("Bereit.  F2 = Neuer Beleg");
        }

        private static CultureInfo FixedGerman()
        {
            CultureInfo culture = (CultureInfo)CultureInfo.GetCultureInfo("de-AT").Clone();
            culture.NumberFormat.NumberDecimalSeparator = ",";
            culture.NumberFormat.NumberGroupSeparator = ".";
            culture.DateTimeFormat.DateSeparator = ".";
            return culture;
        }

        private void AddSupplier(string nr, string name, bool blocked)
        {
            suppliers[nr] = new Supplier(name, blocked);
        }

        private void BuildUi()
        {
            Name = "Form1";
            Text = "FIBU-EINGANG 2.3 - Mandant 001";
            Font = new Font("Microsoft Sans Serif", 8.25f);
            FormBorderStyle = FormBorderStyle.FixedSingle;
            MaximizeBox = false;
            StartPosition = FormStartPosition.Manual;
            Location = new Point(60, 40);
            ClientSize = new Size(640, 560);
            KeyPreview = true;
            KeyDown += OnFormKeyDown;
            AcceptButton = null;
            CancelButton = null;

            MainMenu menu = new MainMenu();
            MenuItem datei = menu.MenuItems.Add("&Datei");
            datei.MenuItems.Add("&Beenden", delegate { Close(); });
            MenuItem beleg = menu.MenuItems.Add("&Beleg");
            beleg.MenuItems.Add("&Neu\tF2", delegate { NewDocument(); });
            beleg.MenuItems.Add("B&uchen\tF10", delegate { Book(); });
            beleg.MenuItems.Add("&Abbruch\tEsc", delegate { Cancel(); });
            MenuItem hilfe = menu.MenuItems.Add("&?");
            hilfe.MenuItems.Add("&Info...", delegate
            {
                MessageBox.Show(
                    this,
                    "FIBU-EINGANG 2.3\r\n(c) 1998 ALPHA Software Ges.m.b.H.",
                    "Info",
                    MessageBoxButtons.OK,
                    MessageBoxIcon.Information);
            });
            Menu = menu;

            Frame1 = new GroupBox();
            Frame1.Name = "Frame1";
            Frame1.Text = "Eingangsrechnung erfassen";
            Frame1.Location = new Point(8, 6);
            Frame1.Size = new Size(624, 318);
            Controls.Add(Frame1);

            int tab = 0;
            int y = 24;
            const int step = 26;

            AddLabel("Label1", "LiefNr:", y, ref tab);
            Text1 = AddText("Text1", 96, y, 64, ref tab);
            Text1.MaxLength = 6;
            Text1.Leave += delegate { LookupSupplier(); };
            Text2 = AddText("Text2", 166, y, 300, ref tab);
            Text2.ReadOnly = true;
            Text2.TabStop = false;
            y += step;

            AddLabel("Label2", "BelegNr:", y, ref tab);
            Text3 = AddText("Text3", 96, y, 150, ref tab);
            y += step;

            AddLabel("Label3", "BelDat:", y, ref tab);
            Text4 = AddText("Text4", 96, y, 80, ref tab);
            y += step;

            AddLabel("Label4", "Netto:", y, ref tab);
            Text5 = AddText("Text5", 96, y, 100, ref tab);
            Text5.TextAlign = HorizontalAlignment.Right;
            Text5.Leave += delegate { Recalculate(); };
            y += step;

            AddLabel("Label5", "USt:", y, ref tab);
            Combo1 = AddCombo("Combo1", 96, y, 170, ref tab,
                "20 % Normalsatz", "13 % ermäßigt", "10 % ermäßigt", "0 % steuerfrei");
            Combo1.SelectedIndexChanged += delegate { Recalculate(); };
            y += step;

            AddLabel("Label6", "Brutto:", y, ref tab);
            Text6 = AddText("Text6", 96, y, 100, ref tab);
            Text6.ReadOnly = true;
            Text6.TabStop = false;
            Text6.TextAlign = HorizontalAlignment.Right;
            y += step;

            AddLabel("Label7", "ZlgBed:", y, ref tab);
            Combo2 = AddCombo("Combo2", 96, y, 190, ref tab,
                "sofort netto", "14 Tage netto", "30 Tage netto", "14 Tage 2 % Skonto");
            y += step;

            AddLabel("Label8", "KSt:", y, ref tab);
            Text7 = AddText("Text7", 96, y, 50, ref tab);
            Text7.MaxLength = 4;
            y += step;

            AddLabel("Label9", "IBAN:", y, ref tab);
            Text8 = AddText("Text8", 96, y, 230, ref tab);
            y += step;

            AddLabel("Label10", "Text:", y, ref tab);
            Text9 = AddText("Text9", 96, y, 370, ref tab);
            y += step;

            Check1 = new CheckBox();
            Check1.Name = "Check1";
            Check1.Text = "Zlg.sperre";
            Check1.Location = new Point(96, y);
            Check1.Size = new Size(140, 20);
            Check1.TabIndex = tab++;
            Frame1.Controls.Add(Check1);

            Command1 = AddButton("Command1", "&Neu   F2", 8, 332, ref tab);
            Command1.Click += delegate { NewDocument(); };
            Command2 = AddButton("Command2", "&Buchen   F10", 124, 332, ref tab);
            Command2.Click += delegate { Book(); };
            Command3 = AddButton("Command3", "&Abbruch   Esc", 240, 332, ref tab);
            Command3.Click += delegate { Cancel(); };

            ListView1 = new ListView();
            ListView1.Name = "ListView1";
            ListView1.View = View.Details;
            ListView1.FullRowSelect = true;
            ListView1.GridLines = true;
            ListView1.TabStop = false;
            ListView1.Location = new Point(8, 366);
            ListView1.Size = new Size(624, 166);
            ListView1.Columns.Add("Nr", 96);
            ListView1.Columns.Add("LiefNr", 54);
            ListView1.Columns.Add("BelegNr", 124);
            ListView1.Columns.Add("BelDat", 74);
            ListView1.Columns.Add("Brutto", 86, HorizontalAlignment.Right);
            ListView1.Columns.Add("KSt", 44);
            ListView1.Columns.Add("Text", 140);
            Controls.Add(ListView1);

            StatusBar1 = new StatusBar();
            StatusBar1.Name = "StatusBar1";
            StatusBar1.SizingGrip = false;
            StatusBar1.Dock = DockStyle.Bottom;
            Controls.Add(StatusBar1);
        }

        private void AddLabel(string name, string text, int y, ref int tab)
        {
            Label label = new Label();
            label.Name = name;
            label.Text = text;
            label.AutoSize = false;
            label.Location = new Point(14, y + 3);
            label.Size = new Size(78, 16);
            label.TabIndex = tab++;
            Frame1.Controls.Add(label);
        }

        private TextBox AddText(string name, int x, int y, int width, ref int tab)
        {
            TextBox box = new TextBox();
            box.Name = name;
            box.Location = new Point(x, y);
            box.Size = new Size(width, 20);
            box.TabIndex = tab++;
            Frame1.Controls.Add(box);
            return box;
        }

        private ComboBox AddCombo(string name, int x, int y, int width, ref int tab, params string[] items)
        {
            ComboBox combo = new ComboBox();
            combo.Name = name;
            combo.DropDownStyle = ComboBoxStyle.DropDownList;
            combo.Location = new Point(x, y);
            combo.Size = new Size(width, 21);
            combo.TabIndex = tab++;
            foreach (string item in items) combo.Items.Add(item);
            Frame1.Controls.Add(combo);
            return combo;
        }

        private Button AddButton(string name, string text, int x, int y, ref int tab)
        {
            Button button = new Button();
            button.Name = name;
            button.Text = text;
            button.Location = new Point(x, y);
            button.Size = new Size(110, 26);
            button.TabIndex = tab++;
            Controls.Add(button);
            return button;
        }

        // F10 is taken before the control sees it. Otherwise Windows opens the menu bar
        // and the booking never starts.
        protected override bool ProcessCmdKey(ref Message msg, Keys keyData)
        {
            if (keyData == Keys.F10)
            {
                Book();
                return true;
            }
            return base.ProcessCmdKey(ref msg, keyData);
        }

        private void OnFormKeyDown(object sender, KeyEventArgs e)
        {
            if (e.KeyCode == Keys.F2)
            {
                e.Handled = true;
                e.SuppressKeyPress = true;
                NewDocument();
            }
            else if (e.KeyCode == Keys.Escape)
            {
                e.Handled = true;
                e.SuppressKeyPress = true;
                Cancel();
            }
        }

        private void SetStatus(string text)
        {
            StatusBar1.Text = text;
            // UI Automation reads the status bar's Name, not a separate value.
            StatusBar1.AccessibleName = text;
        }

        private void SetEditing(bool on)
        {
            editing = on;
            Frame1.Enabled = on;
            Command2.Enabled = on;
            Command3.Enabled = on;
        }

        private void ClearFields()
        {
            Text1.Text = "";
            Text2.Text = "";
            Text3.Text = "";
            Text4.Text = "";
            Text5.Text = "";
            Text6.Text = "";
            Text7.Text = "";
            Text8.Text = "";
            Text9.Text = "";
            Combo1.SelectedIndex = -1;
            Combo2.SelectedIndex = -1;
            Check1.Checked = false;
        }

        private void NewDocument()
        {
            ClearFields();
            SetEditing(true);
            SetStatus("Neuer Beleg.  F10 = Buchen, Esc = Abbruch");
            Text1.Focus();
        }

        private void Cancel()
        {
            if (!editing) return;
            ClearFields();
            SetEditing(false);
            SetStatus("Erfassung abgebrochen.");
            Command1.Focus();
        }

        private void LookupSupplier()
        {
            string nr = Text1.Text.Trim();
            if (nr.Length == 0)
            {
                Text2.Text = "";
                return;
            }
            Supplier supplier;
            if (!suppliers.TryGetValue(nr, out supplier))
            {
                Text2.Text = "???";
                return;
            }
            Text2.Text = supplier.Blocked ? supplier.Name + "  *** GESPERRT ***" : supplier.Name;
        }

        private static bool TryParseAmount(string raw, out decimal value)
        {
            value = 0m;
            string text = (raw ?? "").Trim();
            if (!AmountPattern.IsMatch(text)) return false;
            return decimal.TryParse(
                text,
                NumberStyles.AllowDecimalPoint | NumberStyles.AllowThousands,
                De,
                out value);
        }

        private static decimal RateOf(int index)
        {
            switch (index)
            {
                case 0: return 0.20m;
                case 1: return 0.13m;
                case 2: return 0.10m;
                default: return 0m;
            }
        }

        private void Recalculate()
        {
            decimal net;
            if (Combo1.SelectedIndex < 0 || !TryParseAmount(Text5.Text, out net))
            {
                Text6.Text = "";
                return;
            }
            decimal gross = Math.Round(
                net * (1m + RateOf(Combo1.SelectedIndex)), 2, MidpointRounding.AwayFromZero);
            Text6.Text = gross.ToString("N2", De);
        }

        private static bool IbanValid(string raw)
        {
            string text = (raw ?? "").Replace(" ", "").ToUpperInvariant();
            if (text.Length < 15 || text.Length > 34) return false;
            if (!Regex.IsMatch(text, "^[A-Z]{2}[0-9]{2}[A-Z0-9]+$")) return false;
            string moved = text.Substring(4) + text.Substring(0, 4);
            int rem = 0;
            foreach (char c in moved)
            {
                int value = char.IsDigit(c) ? c - '0' : c - 'A' + 10;
                rem = value > 9 ? (rem * 100 + value) % 97 : (rem * 10 + value) % 97;
            }
            return rem == 1;
        }

        // Status is set before the box so it is still "Fehler E0xx" after OK.
        private void Fail(string code, string message, Control focus)
        {
            SetStatus("Fehler " + code);
            MessageBox.Show(
                this,
                "Fehler " + code + ": " + message,
                "FIBU-EINGANG",
                MessageBoxButtons.OK,
                MessageBoxIcon.Error);
            if (focus != null && focus.CanFocus) focus.Focus();
        }

        private void Book()
        {
            if (!editing) return;
            LookupSupplier();
            Recalculate();

            string liefNr = Text1.Text.Trim();
            string belegNr = Text3.Text.Trim();
            string kst = Text7.Text.Trim();
            string text = Text9.Text.Trim();
            Supplier supplier;
            DateTime date;
            decimal net;

            if (liefNr.Length == 0) { Fail("E001", "LiefNr fehlt.", Text1); return; }
            if (!suppliers.TryGetValue(liefNr, out supplier))
            {
                Fail("E002", "Lieferant " + liefNr + " nicht im Stamm.", Text1);
                return;
            }
            if (supplier.Blocked)
            {
                Fail("E015", "Lieferant " + liefNr + " gesperrt - keine Buchung möglich.", Text1);
                return;
            }
            if (belegNr.Length == 0) { Fail("E003", "BelegNr fehlt.", Text3); return; }
            if (belegNr.Length > 16) { Fail("E004", "BelegNr zu lang (max. 16 Zeichen).", Text3); return; }
            if (!DateTime.TryParseExact(Text4.Text.Trim(), "dd.MM.yyyy", De, DateTimeStyles.None, out date))
            {
                Fail("E005", "BelDat ungültig (TT.MM.JJJJ).", Text4);
                return;
            }
            if (date.Date > DateTime.Today) { Fail("E006", "BelDat liegt in der Zukunft.", Text4); return; }
            if (!TryParseAmount(Text5.Text, out net))
            {
                Fail("E007", "Netto ungültig (Format 1.234,56).", Text5);
                return;
            }
            if (net <= 0m) { Fail("E008", "Netto muss größer 0 sein.", Text5); return; }
            if (Combo1.SelectedIndex < 0) { Fail("E009", "USt fehlt.", Combo1); return; }
            if (Combo2.SelectedIndex < 0) { Fail("E010", "ZlgBed fehlt.", Combo2); return; }
            if (!CostCenters.Contains(kst))
            {
                // The check uses the trimmed text. The box shows the field as typed,
                // so an empty KSt leaves two spaces: "KSt  unbekannt."
                Fail("E011", "KSt " + Text7.Text + " unbekannt.", Text7);
                return;
            }
            if (!IbanValid(Text8.Text)) { Fail("E012", "IBAN ungültig (Prüfziffer).", Text8); return; }
            if (text.Length > 40) { Fail("E014", "Text zu lang (max. 40 Zeichen).", Text9); return; }
            if (booked.Contains(liefNr + "|" + belegNr))
            {
                Fail("E013", "Beleg " + belegNr + " für Lieferant " + liefNr + " bereits gebucht.", Text3);
                return;
            }

            if (net >= ApprovalLimit)
            {
                DialogResult over = MessageBox.Show(
                    this,
                    "W101: Betrag über Freigabegrenze (10.000,00).\r\nTrotzdem buchen?",
                    "FIBU-EINGANG",
                    MessageBoxButtons.YesNo,
                    MessageBoxIcon.Warning,
                    MessageBoxDefaultButton.Button2);
                if (over != DialogResult.Yes)
                {
                    SetStatus("Buchung nicht durchgeführt.");
                    return;
                }
            }

            DialogResult confirm = MessageBox.Show(
                this,
                "Beleg buchen?",
                "FIBU-EINGANG",
                MessageBoxButtons.YesNo,
                MessageBoxIcon.Question,
                MessageBoxDefaultButton.Button1);
            if (confirm != DialogResult.Yes)
            {
                SetStatus("Buchung nicht durchgeführt.");
                return;
            }

            string nr = DateTime.Today.Year.ToString(CultureInfo.InvariantCulture)
                + "-"
                + nextNumber.ToString("000000", CultureInfo.InvariantCulture);
            string belDat = date.ToString("dd'.'MM'.'yyyy", CultureInfo.InvariantCulture);
            string iban = Text8.Text.Replace(" ", "").ToUpperInvariant();
            string[] row =
            {
                nr,
                liefNr,
                belegNr,
                belDat,
                net.ToString("N2", De),
                Combo1.Text,
                Text6.Text,
                Combo2.Text,
                kst,
                iban,
                Check1.Checked ? "J" : "N",
                text.Replace(";", ",")
            };
            // Encoding.UTF8 writes a BOM when the file is created, then appends.
            File.AppendAllText(dataFile, string.Join(";", row) + "\r\n", Encoding.UTF8);
            nextNumber++;
            booked.Add(liefNr + "|" + belegNr);
            AddRow(row);
            ClearFields();
            SetEditing(false);
            SetStatus("Beleg " + nr + " gebucht.");
            Command1.Focus();
        }

        private void AddRow(string[] fields)
        {
            // File order is not column order: Brutto, KSt and Text are fields 7, 9 and 12.
            ListViewItem item = new ListViewItem(new[]
            {
                fields[0], fields[1], fields[2], fields[3], fields[6], fields[8], fields[11]
            });
            ListView1.Items.Add(item);
            item.EnsureVisible();
        }

        private void LoadData()
        {
            if (!File.Exists(dataFile)) return;
            foreach (string line in File.ReadAllLines(dataFile, Encoding.UTF8))
            {
                string[] fields = line.Split(';');
                if (fields.Length < 12) continue;
                booked.Add(fields[1] + "|" + fields[2]);
                AddRow(fields);
                string[] parts = fields[0].Split('-');
                int n;
                if (parts.Length == 2
                    && int.TryParse(parts[1], NumberStyles.None, CultureInfo.InvariantCulture, out n)
                    && n >= nextNumber)
                {
                    nextNumber = n + 1;
                }
            }
        }
    }
}
