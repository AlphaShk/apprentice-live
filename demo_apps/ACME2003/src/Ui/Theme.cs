using System.Drawing.Drawing2D;

namespace AcmeBM2003;

// Office-2003-style blue chrome for menus, toolbars and the navigation bar.
public static class Theme
{
    public static readonly Color Light = Color.FromArgb(227, 239, 255);
    public static readonly Color Mid = Color.FromArgb(203, 225, 252);
    public static readonly Color Dark = Color.FromArgb(125, 165, 224);
    public static readonly Color Bar = Color.FromArgb(158, 190, 245);
    public static readonly Color Border = Color.FromArgb(0, 45, 150);
    public static readonly Color HeadTop = Color.FromArgb(89, 135, 214);
    public static readonly Color HeadBottom = Color.FromArgb(4, 57, 148);
    public static readonly Color HotTop = Color.FromArgb(255, 244, 204);
    public static readonly Color HotBottom = Color.FromArgb(255, 208, 145);
    public static readonly Color SelTop = Color.FromArgb(255, 213, 140);
    public static readonly Color SelBottom = Color.FromArgb(254, 160, 75);
    public static readonly Color NewRow = Color.FromArgb(255, 255, 190);

    public static void Gradient(Graphics g, Rectangle r, Color top, Color bottom)
    {
        if (r.Width <= 0 || r.Height <= 0) return;
        using var b = new LinearGradientBrush(r, top, bottom, LinearGradientMode.Vertical) { WrapMode = WrapMode.TileFlipXY };
        g.FillRectangle(b, r);
    }
}

public class Office2003Colors : ProfessionalColorTable
{
    public Office2003Colors() { UseSystemColors = false; }

    public override Color ToolStripGradientBegin => Theme.Light;
    public override Color ToolStripGradientMiddle => Theme.Mid;
    public override Color ToolStripGradientEnd => Theme.Dark;
    public override Color ToolStripBorder => Color.FromArgb(59, 97, 156);
    public override Color ToolStripDropDownBackground => Color.FromArgb(246, 246, 246);
    public override Color MenuStripGradientBegin => Theme.Bar;
    public override Color MenuStripGradientEnd => Color.FromArgb(196, 218, 250);
    public override Color StatusStripGradientBegin => Theme.Bar;
    public override Color StatusStripGradientEnd => Color.FromArgb(196, 218, 250);
    public override Color ToolStripPanelGradientBegin => Theme.Bar;
    public override Color ToolStripPanelGradientEnd => Color.FromArgb(196, 218, 250);
    public override Color ImageMarginGradientBegin => Theme.Light;
    public override Color ImageMarginGradientMiddle => Theme.Mid;
    public override Color ImageMarginGradientEnd => Theme.Dark;
    public override Color MenuBorder => Theme.Border;
    public override Color MenuItemBorder => Color.FromArgb(0, 0, 128);
    public override Color MenuItemSelected => Color.FromArgb(255, 238, 194);
    public override Color MenuItemSelectedGradientBegin => Theme.HotTop;
    public override Color MenuItemSelectedGradientEnd => Theme.HotBottom;
    public override Color MenuItemPressedGradientBegin => Theme.Light;
    public override Color MenuItemPressedGradientEnd => Theme.Dark;
    public override Color ButtonSelectedBorder => Color.FromArgb(0, 0, 128);
    public override Color ButtonSelectedGradientBegin => Theme.HotTop;
    public override Color ButtonSelectedGradientMiddle => Color.FromArgb(255, 225, 172);
    public override Color ButtonSelectedGradientEnd => Theme.HotBottom;
    public override Color ButtonPressedGradientBegin => Theme.SelBottom;
    public override Color ButtonPressedGradientMiddle => Color.FromArgb(255, 177, 109);
    public override Color ButtonPressedGradientEnd => Theme.SelTop;
    public override Color CheckBackground => Theme.SelTop;
    public override Color CheckSelectedBackground => Theme.SelBottom;
    public override Color SeparatorDark => Color.FromArgb(106, 140, 203);
    public override Color SeparatorLight => Color.FromArgb(241, 249, 255);
    public override Color GripDark => Color.FromArgb(39, 65, 118);
    public override Color GripLight => Color.White;
    public override Color OverflowButtonGradientBegin => Color.FromArgb(127, 177, 250);
    public override Color OverflowButtonGradientMiddle => Color.FromArgb(82, 127, 208);
    public override Color OverflowButtonGradientEnd => Color.FromArgb(0, 53, 145);
}
