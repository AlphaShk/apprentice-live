using System.Diagnostics;
using System.Drawing;
using System.Drawing.Imaging;
using System.Runtime.InteropServices;
using FlaUI.Core.AutomationElements;
using FlaUI.Core.Definitions;
using FlaUI.UIA3;

namespace UiTest;

// Drives AcmeBM2003.exe through UI Automation patterns only (no mouse or keyboard).
public sealed class App : IDisposable
{
    private static readonly UIA3Automation Uia = new();
    public readonly Process Process;
    public AutomationElement Main;

    public App(string exe, string args)
    {
        Process = Process.Start(new ProcessStartInfo(exe, args) { UseShellExecute = false });
    }

    public void WaitForMain() =>
        Main = Wait("main window", () => Windows().FirstOrDefault(w => w.Name.StartsWith("ACME Business Manager 2003")));

    public static T Wait<T>(string what, Func<T> get, int ms = 15000) where T : class
    {
        var sw = Stopwatch.StartNew();
        while (sw.ElapsedMilliseconds < ms)
        {
            try { if (get() is T r) return r; } catch (Exception e) when (e is COMException or FlaUI.Core.Exceptions.PropertyNotSupportedException or TimeoutException) { }   // element just disappeared
            Thread.Sleep(50);
        }
        throw new TimeoutException("Not found: " + what);
    }

    // All top-level windows of the app, including message boxes nested under their owner.
    public List<AutomationElement> Windows()
    {
        var top = Uia.GetDesktop().FindAllChildren(c => c.ByProcessId(Process.Id));
        return top.Concat(top.SelectMany(t => t.FindAllChildren(c => c.ByControlType(ControlType.Window)))).ToList();
    }

    public AutomationElement Dialog(string title) => Windows().FirstOrDefault(w => w.Name == title);

    public AutomationElement Child(string title) => Wait("window " + title, () => Find(Main, ControlType.Window, title));

    public static AutomationElement Find(AutomationElement root, ControlType type, string name) =>
        root.FindFirstDescendant(c => c.ByControlType(type).And(c.ByName(name)));

    public static void Click(AutomationElement root, string button) =>
        Wait("button " + button, () => Find(root, ControlType.Button, button)).Patterns.Invoke.Pattern.Invoke();

    public void Menu(string menu, string item)
    {
        Wait("menu " + menu, () => Find(Main, ControlType.MenuItem, menu)).Patterns.ExpandCollapse.Pattern.Expand();
        Wait("menu item " + item, () => Windows().Select(w => Find(w, ControlType.MenuItem, item)).FirstOrDefault(x => x != null))
            .Patterns.Invoke.Pattern.Invoke();
    }

    public static void Tab(AutomationElement root, string name) =>
        Wait("tab " + name, () => Find(root, ControlType.TabItem, name)).Patterns.SelectionItem.Pattern.Select();

    // The contract: a field is the first non-label element after the label with that text.
    public static AutomationElement Field(AutomationElement card, string label, int nth = 0)
    {
        AutomationElement[] all = card.FindAllDescendants();
        int i = Array.FindIndex(all, e => e.ControlType == ControlType.Text && e.Name == label);
        if (i < 0) throw new Exception("No label '" + label + "'");
        return all.Skip(i + 1).Where(e => e.ControlType != ControlType.Text).ElementAt(nth);
    }

    public static string Get(AutomationElement e) => e.Patterns.Value.Pattern.Value.Value;

    public static void Set(AutomationElement e, string value)
    {
        if (e.ControlType == ControlType.ComboBox)
        {
            var drop = e.Patterns.ExpandCollapse.Pattern;
            drop.Expand();
            Wait("item " + value, () => Find(e, ControlType.ListItem, value)).Patterns.SelectionItem.Pattern.Select();
            drop.Collapse();
            return;
        }
        if (e.ControlType == ControlType.Spinner) e = e.FindFirstDescendant(c => c.ByControlType(ControlType.Edit));
        e.Patterns.Value.Pattern.SetValue(value);
    }

    // ---------------------------------------------------------------- native helpers

    [DllImport("user32.dll")] private static extern bool PrintWindow(IntPtr hwnd, IntPtr hdc, uint flags);
    [DllImport("user32.dll")] private static extern bool GetWindowRect(IntPtr hwnd, out RECT r);
    [DllImport("user32.dll")] private static extern bool PostMessage(IntPtr hwnd, uint msg, IntPtr w, IntPtr l);
    private struct RECT { public int L, T, R, B; }

    // Renders the window itself, so it works behind other windows too.
    public static void Shot(AutomationElement window, string file)
    {
        var h = window.Properties.NativeWindowHandle.Value;
        GetWindowRect(h, out RECT r);
        using var b = new Bitmap(r.R - r.L, r.B - r.T);
        using (Graphics g = Graphics.FromImage(b))
        {
            IntPtr dc = g.GetHdc();
            PrintWindow(h, dc, 2);
            g.ReleaseHdc(dc);
        }
        b.Save(file, ImageFormat.Png);
        Console.WriteLine($"{Path.GetFileName(file)}  {b.Width}x{b.Height}");
    }

    // Double-click on the middle of an element, as window messages.
    public static void DoubleClick(AutomationElement grid, AutomationElement cell)
    {
        Rectangle c = cell.BoundingRectangle, g = grid.BoundingRectangle;
        var h = grid.Properties.NativeWindowHandle.Value;
        IntPtr pos = (IntPtr)(((int)(c.Y + c.Height / 2 - g.Y) << 16) | (int)(c.X + 20 - g.X));
        foreach (uint m in new uint[] { 0x201, 0x202, 0x203, 0x202 }) PostMessage(h, m, (IntPtr)(m == 0x202 ? 0 : 1), pos);
    }

    public void Dispose()
    {
        if (!Process.HasExited) Process.Kill();
        Process.WaitForExit();
    }
}
