namespace AcmeBM2003;

public record NavLink(string Text, string Icon, Action Open);
public record NavModule(string Key, string Text, NavLink[] Links);   // first link = default screen

// Outlook-2003-style bar: caption and links of the active module on top, module buttons below.
public class NavigationBar : UserControl
{
    private readonly NavModule[] modules;
    private readonly NavCaption caption = new();
    private readonly FlowLayoutPanel links = new() { Dock = DockStyle.Fill, FlowDirection = FlowDirection.TopDown, WrapContents = false, AutoScroll = true, Margin = Padding.Empty };
    private readonly List<NavItem> buttons = new();

    public NavigationBar(NavModule[] modules)
    {
        this.modules = modules;
        BackColor = Ui.Classic ? SystemColors.Window : Color.FromArgb(240, 246, 255);
        TableLayoutPanel t = Ui.Rows(modules.Length + 2, 1);
        t.Controls.Add(caption, 0, 0);
        links.Padding = new Padding(4, 6, 4, 4);
        t.Controls.Add(links, 0, 1);
        int row = 2;
        foreach (NavModule m in modules)
        {
            var b = new NavItem(NavStyle.Module, m.Text, m.Key, () => { Select(m.Key); m.Links[0].Open(); });
            buttons.Add(b);
            t.Controls.Add(b, 0, row++);
        }
        Controls.Add(t);
        Select(modules[0].Key);
    }

    public void Select(string key)
    {
        NavModule m = modules.FirstOrDefault(x => x.Key == key);
        if (m == null || caption.Text == m.Text) return;
        caption.Text = m.Text;
        foreach (NavItem b in buttons) b.Selected = b.IconName == key;
        links.SuspendLayout();
        while (links.Controls.Count > 0) links.Controls[0].Dispose();
        foreach (NavLink l in m.Links)
        {
            var item = new NavItem(NavStyle.Link, l.Text, l.Icon, l.Open);
            // The first links are created before the form scales itself, later ones after.
            if (IsHandleCreated) { item.Height = Ui.S(this, 24); item.Margin = new Padding(0, Ui.S(this, 1), 0, Ui.S(this, 1)); }
            links.Controls.Add(item);
        }
        links.ResumeLayout();
        FitLinks();
    }

    private void FitLinks()
    {
        foreach (Control c in links.Controls) c.Width = links.ClientSize.Width - links.Padding.Horizontal - c.Margin.Horizontal;
    }

    protected override void OnLayout(LayoutEventArgs e) { base.OnLayout(e); FitLinks(); }
}

// A label, so automation does not see a second button with the module's name.
public class NavCaption : Label
{
    public NavCaption()
    {
        Dock = DockStyle.Fill;
        Height = 29;
        Margin = Padding.Empty;
        Font = Ui.Heading;
        ResizeRedraw = true;
    }

    protected override void OnPaint(PaintEventArgs e)
    {
        Rectangle r = ClientRectangle;
        if (Ui.Classic) e.Graphics.FillRectangle(SystemBrushes.ActiveCaption, r);
        else Theme.Gradient(e.Graphics, r, Theme.HeadTop, Theme.HeadBottom);
        int x = Ui.S(this, 7);
        TextRenderer.DrawText(e.Graphics, Text, Font, new Rectangle(x, 0, r.Width - x, r.Height),
            Ui.Classic ? SystemColors.ActiveCaptionText : Color.White,
            TextFormatFlags.VerticalCenter | TextFormatFlags.EndEllipsis | TextFormatFlags.NoPrefix);
    }
}

public enum NavStyle { Module, Link }

// Owner-drawn, but a real Button, so keyboard and UI Automation work as usual.
public class NavItem : Button
{
    private readonly NavStyle style;
    private bool hot, selected;

    public string IconName { get; }

    public NavItem(NavStyle style, string text, string icon, Action click)
    {
        this.style = style;
        Text = text;
        IconName = icon;
        Font = style == NavStyle.Module ? Ui.Bold : Ui.Font;
        Height = style == NavStyle.Link ? 24 : 29;
        Margin = style == NavStyle.Link ? new Padding(0, 1, 0, 1) : Padding.Empty;
        if (style != NavStyle.Link) Dock = DockStyle.Fill;
        Cursor = Cursors.Hand;
        Click += (_, _) => click();
    }

    public bool Selected { set { selected = value; Invalidate(); } }

    protected override void OnMouseEnter(EventArgs e) { hot = true; base.OnMouseEnter(e); }
    protected override void OnMouseLeave(EventArgs e) { hot = false; base.OnMouseLeave(e); }

    protected override void OnPaint(PaintEventArgs e)
    {
        Graphics g = e.Graphics;
        Rectangle r = ClientRectangle;
        Color text = style == NavStyle.Link ? Color.FromArgb(0, 40, 130) : Color.FromArgb(10, 30, 90);
        if (Ui.Classic)
        {
            text = SystemColors.ControlText;
            g.FillRectangle(style == NavStyle.Module ? SystemBrushes.Control : SystemBrushes.Window, r);
            if (style == NavStyle.Module) ControlPaint.DrawBorder3D(g, r, selected ? Border3DStyle.Sunken : Border3DStyle.Raised);
        }
        else if (style == NavStyle.Link)
        {
            using var b = new SolidBrush(Parent.BackColor);
            g.FillRectangle(b, r);
        }
        else
        {
            (Color top, Color bottom) = selected ? (Theme.SelTop, Theme.SelBottom)
                : hot ? (Theme.HotTop, Theme.HotBottom) : (Theme.Mid, Theme.Dark);
            Theme.Gradient(g, r, top, bottom);
            using var p = new Pen(Theme.Border);
            g.DrawLine(p, 0, 0, r.Width, 0);
        }

        int x = Ui.S(this, 7);
        if (IconName != null)
        {
            int s = Ui.S(this, style == NavStyle.Module ? 20 : 16);
            g.DrawImage(Icons.Get(IconName, s), x, (r.Height - s) / 2, s, s);
            x += s + Ui.S(this, 5);
        }
        Font f = Font;
        using var underline = new Font(Font, Font.Style | FontStyle.Underline);
        if (style == NavStyle.Link && hot) f = underline;
        TextRenderer.DrawText(g, Text, f, new Rectangle(x, 0, r.Width - x, r.Height), text,
            TextFormatFlags.VerticalCenter | TextFormatFlags.EndEllipsis | TextFormatFlags.NoPrefix);
        if (Focused && ShowFocusCues) ControlPaint.DrawFocusRectangle(g, Rectangle.Inflate(r, -2, -2));
    }
}
