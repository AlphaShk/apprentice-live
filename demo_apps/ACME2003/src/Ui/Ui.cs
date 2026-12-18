using System.Windows.Forms.Layout;

namespace AcmeBM2003;

// Shared look and small control factories.
public static class Ui
{
    public const string AppTitle = "ACME Business Manager 2003";
    public const string MsgTitle = "ACME Business Manager";
    public const string Version = "4.2.1";

    public static float Zoom = 1f;
    public static bool Classic;
    public static Font Font, Bold, Heading;
    public static Icon AppIcon;

    public static void Init()
    {
        string family = Classic ? "Microsoft Sans Serif" : "Tahoma";
        Font = new Font(family, 8.25f * Zoom);
        Bold = new Font(Font, FontStyle.Bold);
        Heading = new Font(family, 11f * Zoom, FontStyle.Bold);
        Application.SetDefaultFont(Font);
        using Stream s = typeof(Ui).Assembly.GetManifestResourceStream("app.ico");
        AppIcon = new Icon(s);
        if (Classic) ToolStripManager.RenderMode = ToolStripManagerRenderMode.System;
        else ToolStripManager.Renderer = new ToolStripProfessionalRenderer(new Office2003Colors()) { RoundedEdges = false };
    }

    // 96-dpi pixels -> device pixels, for things the form auto-scaling does not reach.
    public static int S(Control c, int px) => (int)Math.Round(px * c.DeviceDpi / 96f * Zoom);

    public static Label Label(string text) => new()
    {
        Text = text, AutoSize = true, Anchor = AnchorStyles.Left, Margin = new Padding(3, 3, 6, 3)
    };

    public static TextBox ReadOnlyBox(string text) => new()
    {
        Text = text, ReadOnly = true, Anchor = AnchorStyles.Left | AnchorStyles.Right
    };

    public static Button Button(string text, EventHandler click)
    {
        var b = new Button
        {
            Text = text, Size = new Size(84, 25),
            UseVisualStyleBackColor = true, Margin = new Padding(3), Anchor = AnchorStyles.Left
        };
        if (click != null) b.Click += click;
        return b;
    }

    // Root table of a window: rows are AutoSize except the one that fills.
    public static TableLayoutPanel Rows(int rows, int fillRow)
    {
        var t = new TableLayoutPanel { Dock = DockStyle.Fill, ColumnCount = 1, RowCount = rows };
        t.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
        for (int i = 0; i < rows; i++)
            t.RowStyles.Add(i == fillRow ? new RowStyle(SizeType.Percent, 100) : new RowStyle(SizeType.AutoSize));
        return t;
    }

    // Table for label/control rows that keeps its natural height.
    public static TableLayoutPanel Fields(params ColumnStyle[] columns)
    {
        var t = new TableLayoutPanel
        {
            Dock = DockStyle.Top, AutoSize = true, AutoSizeMode = AutoSizeMode.GrowAndShrink,
            ColumnCount = columns.Length, Padding = new Padding(8, 8, 8, 4)
        };
        foreach (ColumnStyle c in columns) t.ColumnStyles.Add(c);
        return t;
    }

    public static ColumnStyle Auto() => new(SizeType.AutoSize);
    public static ColumnStyle Pct(float p) => new(SizeType.Percent, p);
    public static ColumnStyle Px(float w) => new(SizeType.Absolute, w);

    // Right-aligned button row.
    public static TableLayoutPanel ButtonRow(params Button[] buttons)
    {
        var t = new TableLayoutPanel
        {
            Dock = DockStyle.Fill, AutoSize = true, AutoSizeMode = AutoSizeMode.GrowAndShrink,
            ColumnCount = buttons.Length + 1, RowCount = 1, Margin = new Padding(3)
        };
        t.ColumnStyles.Add(Pct(100));
        for (int i = 0; i < buttons.Length; i++)
        {
            t.ColumnStyles.Add(Auto());
            buttons[i].TabIndex = i;
            t.Controls.Add(buttons[i], i + 1, 0);
        }
        return t;
    }

    public static void StyleGrid(DataGridView g)
    {
        g.Dock = DockStyle.Fill;
        g.AllowUserToResizeRows = false;
        g.BackgroundColor = SystemColors.Window;
        g.GridColor = Color.FromArgb(212, 208, 200);
        g.BorderStyle = BorderStyle.Fixed3D;
        g.AlternatingRowsDefaultCellStyle.BackColor = Color.FromArgb(246, 248, 252);
        g.ColumnHeadersHeightSizeMode = DataGridViewColumnHeadersHeightSizeMode.AutoSize;
        g.ColumnHeadersDefaultCellStyle.WrapMode = DataGridViewTriState.False;
        g.RowTemplate.Height = Math.Max(S(g, 19), g.Font.Height + S(g, 5));
    }

    public static void MakeReadOnlyList(DataGridView g)
    {
        StyleGrid(g);
        g.ReadOnly = true;
        g.AllowUserToAddRows = false;
        g.AllowUserToDeleteRows = false;
        g.RowHeadersVisible = false;
        g.MultiSelect = false;
        g.SelectionMode = DataGridViewSelectionMode.FullRowSelect;
    }
}

// Base of all windows: font, icon and DPI scaling in one place.
public class AppForm : Form
{
    // Navigation bar module this window belongs to.
    public string Module = "";

    protected AppForm()
    {
        SuspendLayout();
        Font = Ui.Font;
        Icon = Ui.AppIcon;
        AutoScaleDimensions = new SizeF(96f / Ui.Zoom, 96f / Ui.Zoom);
        AutoScaleMode = AutoScaleMode.Dpi;
    }

    // Call at the end of every constructor. Scales all 96-dpi sizes set so far.
    protected void EndInit()
    {
        ResumeLayout(false);
        PerformLayout();
    }
}

// Fixed-size modal dialog that grows with its content.
public class DialogForm : AppForm
{
    protected DialogForm(string title)
    {
        Text = title;
        FormBorderStyle = FormBorderStyle.FixedDialog;
        MaximizeBox = MinimizeBox = ShowInTaskbar = false;
        StartPosition = FormStartPosition.CenterParent;
    }
}

// Group box whose children flow left to right (radio buttons stay direct children).
public class FlowGroupBox : GroupBox
{
    private static readonly LayoutEngine Flow = new FlowLayoutPanel().LayoutEngine;
    public override LayoutEngine LayoutEngine => Flow;
}
