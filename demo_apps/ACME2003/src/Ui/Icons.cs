using System.Drawing.Drawing2D;

namespace AcmeBM2003;

// Toolbar icons drawn on a 16x16 grid, so they stay sharp at every scaling.
public static class Icons
{
    private static readonly Dictionary<(string, int), Bitmap> Cache = new();

    public static Bitmap Get(string name, int size)
    {
        if (Cache.TryGetValue((name, size), out Bitmap bmp)) return bmp;
        bmp = new Bitmap(size, size);
        using (Graphics g = Graphics.FromImage(bmp))
        {
            g.SmoothingMode = SmoothingMode.AntiAlias;
            g.ScaleTransform(size / 16f, size / 16f);
            Draw(g, name);
        }
        return Cache[(name, size)] = bmp;
    }

    public static void Draw(Graphics g, string name)
    {
        Color ink = Color.FromArgb(40, 60, 110);
        switch (name)
        {
            case "customers":
                Person(g, 8.5f, 1, Color.FromArgb(120, 160, 90));
                Person(g, 2, 2.5f, Color.FromArgb(70, 110, 190));
                break;
            case "customernew":
                Person(g, 1.5f, 2, Color.FromArgb(70, 110, 190));
                Star(g, 11.5f, 4.5f);
                break;
            case "vendors": // truck
                Box(g, 1, 4, 8.5f, 7, Color.FromArgb(230, 170, 60), ink);
                Box(g, 9.5f, 6, 5, 5, Color.FromArgb(120, 160, 220), ink);
                Dot(g, 3, 9.5f, 3.4f, Color.FromArgb(50, 50, 50));
                Dot(g, 10.2f, 9.5f, 3.4f, Color.FromArgb(50, 50, 50));
                break;
            case "articles": // carton
                Poly(g, Color.FromArgb(222, 184, 120), ink, 1.5f, 5, 8, 8, 8, 15, 1.5f, 12);
                Poly(g, Color.FromArgb(196, 150, 84), ink, 14.5f, 5, 8, 8, 8, 15, 14.5f, 12);
                Poly(g, Color.FromArgb(240, 212, 160), ink, 1.5f, 5, 8, 2, 14.5f, 5, 8, 8);
                break;
            case "orders":
                Page(g, Color.White, ink);
                Box(g, 5, 0.8f, 5, 2.6f, Color.FromArgb(200, 200, 205), ink);
                Check(g, 4.5f, 5.5f); Check(g, 4.5f, 9.5f);
                break;
            case "invoices":
                Page(g, Color.FromArgb(255, 252, 225), ink);
                Dot(g, 7.5f, 7.5f, 7.5f, Color.FromArgb(230, 180, 40));
                Text(g, "€", 8.4f, 7.1f, 7.5f, Color.FromArgb(110, 70, 0));
                break;
            case "openitems": // coins
                for (int i = 0; i < 4; i++) Coin(g, 1.5f, 11 - i * 2.4f);
                for (int i = 0; i < 2; i++) Coin(g, 8, 11 - i * 2.4f);
                break;
            case "reports":
                Box(g, 1.5f, 1.5f, 13, 13, Color.White, ink);
                Box(g, 3.5f, 8, 2.2f, 4.5f, Color.FromArgb(70, 110, 190), null);
                Box(g, 7, 4.5f, 2.2f, 8, Color.FromArgb(200, 70, 60), null);
                Box(g, 10.5f, 6.5f, 2.2f, 6, Color.FromArgb(100, 160, 80), null);
                break;
            case "admin":
            case "options": // gear
                for (int i = 0; i < 4; i++)
                {
                    GraphicsState s = g.Save();
                    g.TranslateTransform(8, 8); g.RotateTransform(i * 45);
                    Box(g, -1.5f, -7, 3, 14, Color.FromArgb(130, 140, 160), null);
                    g.Restore(s);
                }
                Dot(g, 3, 3, 10, Color.FromArgb(130, 140, 160));
                Dot(g, 5.6f, 5.6f, 4.8f, name == "admin" ? Color.FromArgb(230, 180, 40) : Color.White);
                break;
            case "users":
                Person(g, 1.5f, 2, Color.FromArgb(160, 90, 60));
                Box(g, 9.5f, 7, 5, 5.5f, Color.FromArgb(240, 200, 70), ink);
                using (var p = new Pen(ink, 1.1f)) g.DrawArc(p, 10.5f, 4.3f, 3, 5, 180, 180);
                break;
            case "numbers":
                Page(g, Color.White, ink);
                Text(g, "123", 7.5f, 8, 5.5f, Color.FromArgb(180, 40, 30));
                break;
            case "print":
                Box(g, 4, 1.5f, 8, 5, Color.White, ink);
                Box(g, 1.5f, 6, 13, 5.5f, Color.FromArgb(190, 195, 205), ink);
                Box(g, 4, 9.5f, 8, 5, Color.White, ink);
                break;
            case "find":
                using (var p = new Pen(Color.FromArgb(150, 100, 50), 2.6f)) g.DrawLine(p, 9.5f, 9.5f, 14, 14);
                Dot(g, 1.5f, 1.5f, 9.5f, ink);
                Dot(g, 3, 3, 6.5f, Color.FromArgb(200, 225, 250));
                break;
            case "refresh":
                using (var p = new Pen(Color.FromArgb(50, 140, 60), 2)) g.DrawArc(p, 3, 3, 10, 10, -60, 290);
                Poly(g, Color.FromArgb(50, 140, 60), null, 8, 0.2f, 13.2f, 3, 8.2f, 6.4f);
                break;
            case "exit":
                Box(g, 2, 1.5f, 8, 13, Color.FromArgb(170, 115, 65), ink);
                Dot(g, 7.4f, 7.5f, 1.6f, Color.Gold);
                Poly(g, Color.FromArgb(200, 50, 40), null, 9.5f, 6.8f, 12, 6.8f, 12, 4.5f, 15.6f, 8, 12, 11.5f, 12, 9.2f, 9.5f, 9.2f);
                break;
            case "logo":
                using (var b = new LinearGradientBrush(new RectangleF(0, 0, 16, 16), Theme.HeadTop, Theme.HeadBottom, 90f))
                    g.FillRectangle(b, 0.5f, 0.5f, 15, 15);
                Poly(g, Color.White, null, 8, 2.5f, 13.4f, 13.5f, 10.7f, 13.5f, 8, 7.6f, 5.3f, 13.5f, 2.6f, 13.5f);
                Box(g, 5.2f, 10, 5.6f, 1.8f, Color.FromArgb(254, 160, 75), null);
                break;
        }
    }

    private static void Person(Graphics g, float x, float y, Color body)
    {
        using var b = new SolidBrush(body);
        using var p = new Pen(ControlPaint.Dark(body), 0.6f);
        g.FillPie(b, x - 1, y + 5.8f, 8, 13, 180, 180);
        g.DrawPie(p, x - 1, y + 5.8f, 8, 13, 180, 180);
        Dot(g, x + 0.9f, y, 4.6f, Color.FromArgb(245, 205, 165));
        g.DrawEllipse(p, x + 0.9f, y, 4.6f, 4.6f);
    }

    private static void Star(Graphics g, float cx, float cy)
    {
        var pts = new PointF[16];
        for (int i = 0; i < 16; i++)
        {
            double a = i * Math.PI / 8, r = i % 2 == 0 ? 4.2 : 1.8;
            pts[i] = new PointF(cx + (float)(Math.Sin(a) * r), cy - (float)(Math.Cos(a) * r));
        }
        using var b = new SolidBrush(Color.FromArgb(250, 175, 30));
        g.FillPolygon(b, pts);
    }

    private static void Coin(Graphics g, float x, float y)
    {
        using var b = new SolidBrush(Color.FromArgb(240, 195, 60));
        using var p = new Pen(Color.FromArgb(140, 95, 10), 0.7f);
        g.FillEllipse(b, x, y, 6.5f, 3.2f);
        g.DrawEllipse(p, x, y, 6.5f, 3.2f);
    }

    private static void Page(Graphics g, Color fill, Color ink) => Box(g, 2.5f, 1.5f, 10.5f, 13, fill, ink);

    private static void Check(Graphics g, float x, float y)
    {
        using var p = new Pen(Color.FromArgb(40, 140, 60), 1.4f);
        g.DrawLines(p, new[] { new PointF(x, y + 1.2f), new PointF(x + 1.2f, y + 2.5f), new PointF(x + 3, y) });
        using var l = new Pen(Color.Gray, 0.8f);
        g.DrawLine(l, x + 4, y + 1.2f, x + 7, y + 1.2f);
    }

    private static void Box(Graphics g, float x, float y, float w, float h, Color fill, Color? border)
    {
        using var b = new SolidBrush(fill);
        g.FillRectangle(b, x, y, w, h);
        if (border == null) return;
        using var p = new Pen(border.Value, 0.9f);
        g.DrawRectangle(p, x, y, w, h);
    }

    private static void Dot(Graphics g, float x, float y, float d, Color fill)
    {
        using var b = new SolidBrush(fill);
        g.FillEllipse(b, x, y, d, d);
    }

    private static void Poly(Graphics g, Color fill, Color? border, params float[] xy)
    {
        var pts = new PointF[xy.Length / 2];
        for (int i = 0; i < pts.Length; i++) pts[i] = new PointF(xy[i * 2], xy[i * 2 + 1]);
        using var b = new SolidBrush(fill);
        g.FillPolygon(b, pts);
        if (border == null) return;
        using var p = new Pen(border.Value, 0.7f);
        g.DrawPolygon(p, pts);
    }

    private static void Text(Graphics g, string s, float cx, float cy, float size, Color color)
    {
        using var f = new Font("Tahoma", size, FontStyle.Bold, GraphicsUnit.Pixel);
        using var b = new SolidBrush(color);
        using var sf = new StringFormat(StringFormat.GenericTypographic)
        { Alignment = StringAlignment.Center, LineAlignment = StringAlignment.Center };
        g.DrawString(s, f, b, cx + (s.Length == 1 ? 2.8f : 0.3f), cy + (s.Length == 1 ? 4.2f : 0), sf);
    }
}
