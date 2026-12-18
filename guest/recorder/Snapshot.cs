// One look at the target's windows and controls through UI Automation.
using System;
using System.Collections.Generic;
using System.Runtime.InteropServices;
using System.Windows.Automation;

namespace ApprenticeRecorder
{
    sealed class Control
    {
        public string Key;
        public string AutomationId;
        public string Name;
        public string ControlType;
        public string ClassName;
        public int[] Rect;
        public bool Enabled;
        public bool Focusable;
        public bool Offscreen;
        public int Depth;
        public bool HasValue;
        public string Value;
        public List<string> Options;
        public IntPtr Handle;
        public Window Window;
    }

    sealed class Window
    {
        public string Key;
        public string Title;
        public string ClassName;
        public bool Main;
        public int[] Rect;
        public IntPtr Handle;
        public List<Control> Controls = new List<Control>();
    }

    sealed class Snapshot
    {
        const int MaxNodes = 800;
        const int MaxDepth = 12;

        public double T;
        public List<Window> Windows = new List<Window>();
        public Dictionary<string, Control> ByKey = new Dictionary<string, Control>();
        public Dictionary<string, Window> WindowByKey = new Dictionary<string, Window>();
        public Dictionary<long, Control> ByHandle = new Dictionary<long, Control>();

        static readonly HashSet<string> Containers = new HashSet<string> {
            "Window", "Pane", "Group", "Tab", "TabItem", "ToolBar", "MenuBar", "Custom" };
        static readonly HashSet<string> ValueTypes = new HashSet<string> {
            "Edit", "Document", "Spinner", "ComboBox", "CheckBox", "RadioButton", "Text",
            "StatusBar", "List", "DataGrid", "Table", "Tree" };
        static readonly HashSet<string> RowTypes = new HashSet<string> { "DataItem", "ListItem", "TreeItem" };

        // Built once. Every FromHandle / FindAll runs inside Activate() and reads .Cached: one
        // cross-process round trip per call instead of one per property.
        static CacheRequest cache;

        static CacheRequest Cache
        {
            get
            {
                if (cache != null) return cache;
                CacheRequest c = new CacheRequest();
                c.TreeFilter = Automation.ControlViewCondition;
                c.TreeScope = TreeScope.Element;
                c.Add(AutomationElement.AutomationIdProperty);
                c.Add(AutomationElement.NameProperty);
                c.Add(AutomationElement.ControlTypeProperty);
                c.Add(AutomationElement.ClassNameProperty);
                c.Add(AutomationElement.BoundingRectangleProperty);
                c.Add(AutomationElement.IsEnabledProperty);
                c.Add(AutomationElement.IsKeyboardFocusableProperty);
                c.Add(AutomationElement.IsOffscreenProperty);
                c.Add(AutomationElement.NativeWindowHandleProperty);
                c.Add(ValuePattern.ValueProperty);
                c.Add(TogglePattern.ToggleStateProperty);
                c.Add(SelectionItemPattern.IsSelectedProperty);
                cache = c;
                return c;
            }
        }

        public static bool IsTextType(string type)
        {
            return type == "Edit" || type == "Document" || type == "Spinner";
        }

        public static string TypeName(ControlType type)
        {
            if (type == null) return "";
            string name = type.ProgrammaticName ?? "";
            return name.StartsWith("ControlType.") ? name.Substring(12) : name;
        }

        public static int[] RectOf(System.Windows.Rect r)
        {
            if (r.IsEmpty || double.IsInfinity(r.X) || double.IsNaN(r.X)) return new int[] { 0, 0, 0, 0 };
            return new int[] { (int)Math.Round(r.X), (int)Math.Round(r.Y), (int)Math.Round(r.Width), (int)Math.Round(r.Height) };
        }

        public static Snapshot Take(int pid, IntPtr mainHwnd, bool withOptions, double t)
        {
            Snapshot s = new Snapshot();
            s.T = t;
            List<IntPtr> handles = Native.TopWindows(pid);
            // Main window first, so its key and its controls' keys never depend on dialogs.
            int mainAt = handles.IndexOf(mainHwnd);
            if (mainAt > 0) { handles.RemoveAt(mainAt); handles.Insert(0, mainHwnd); }
            Dictionary<string, int> windowKeys = new Dictionary<string, int>();
            int[] budget = new int[] { MaxNodes };
            foreach (IntPtr h in handles)
            {
                string cls = Native.ClassOf(h);
                if (Native.IsTransientClass(cls)) continue;
                try
                {
                    using (Cache.Activate())
                    {
                        AutomationElement el = AutomationElement.FromHandle(h);
                        Window w = new Window();
                        w.Handle = h;
                        w.Main = h == mainHwnd;
                        w.ClassName = cls;
                        w.Title = Str(el.Cached.Name);
                        w.Rect = RectOf(el.Cached.BoundingRectangle);
                        string key = w.Main ? "main" : cls + "|" + w.Title;
                        int seen;
                        windowKeys.TryGetValue(key, out seen);
                        windowKeys[key] = seen + 1;
                        if (seen > 0) key = key + "#" + (seen + 1);
                        w.Key = key;
                        s.Windows.Add(w);
                        s.WindowByKey[key] = w;
                        Dictionary<string, int> ids = new Dictionary<string, int>();
                        Walk(s, w, el, 1, withOptions, ids, budget);
                    }
                }
                catch (Exception ex)
                {
                    if (!Swallowed(ex)) throw;
                }
            }
            return s;
        }

        static bool Swallowed(Exception ex)
        {
            return ex is ElementNotAvailableException || ex is COMException
                || ex is InvalidOperationException || ex is ArgumentException;
        }

        static void Walk(Snapshot s, Window w, AutomationElement parent, int depth, bool withOptions,
                         Dictionary<string, int> ids, int[] budget)
        {
            if (depth > MaxDepth || budget[0] <= 0) return;
            AutomationElementCollection children = parent.FindAll(TreeScope.Children, Automation.ControlViewCondition);
            foreach (AutomationElement el in children)
            {
                if (budget[0] <= 0) return;
                budget[0]--;
                try
                {
                    string type = TypeName(el.Cached.ControlType);
                    if (type == "TitleBar" || type == "ScrollBar") continue;
                    IntPtr h = new IntPtr(el.Cached.NativeWindowHandle);
                    // An owned dialog shows up under its owner in UI Automation; it is listed
                    // as a window of its own.
                    if (h != IntPtr.Zero && h != w.Handle && Native.RootOf(h) == h) continue;
                    Control c = Describe(el, type, h, depth, withOptions);
                    c.Window = w;
                    c.Key = w.Key + "/" + IdOf(c, ids);
                    w.Controls.Add(c);
                    s.ByKey[c.Key] = c;
                    if (h != IntPtr.Zero && !s.ByHandle.ContainsKey(h.ToInt64())) s.ByHandle[h.ToInt64()] = c;
                    if (Containers.Contains(type)) Walk(s, w, el, depth + 1, withOptions, ids, budget);
                }
                catch (Exception ex)
                {
                    if (!Swallowed(ex)) throw;
                }
            }
        }

        static string IdOf(Control c, Dictionary<string, int> ids)
        {
            // A control with a value may carry its content as its name, so the name cannot
            // identify it: it is counted by type instead.
            string id;
            bool byIndex = false;
            if (!string.IsNullOrEmpty(c.AutomationId)) id = c.AutomationId;
            else if (c.HasValue) { id = c.ControlType; byIndex = true; }
            else id = c.ControlType + ":" + c.Name;
            int seen;
            ids.TryGetValue(id, out seen);
            ids[id] = seen + 1;
            if (byIndex) return id + "[" + (seen + 1) + "]";
            return seen > 0 ? id + "#" + (seen + 1) : id;
        }

        static Control Describe(AutomationElement el, string type, IntPtr h, int depth, bool withOptions)
        {
            Control c = new Control();
            c.AutomationId = Str(el.Cached.AutomationId);
            c.Name = Str(el.Cached.Name);
            c.ControlType = type;
            c.ClassName = Str(el.Cached.ClassName);
            c.Rect = RectOf(el.Cached.BoundingRectangle);
            c.Enabled = el.Cached.IsEnabled;
            c.Focusable = el.Cached.IsKeyboardFocusable;
            c.Offscreen = el.Cached.IsOffscreen;
            c.Depth = depth;
            c.Handle = h;
            if (!ValueTypes.Contains(type)) return c;
            c.HasValue = true;
            c.Value = ValueOf(el, type, h, c.Name);
            if (withOptions && type == "ComboBox") c.Options = OptionsOf(el, h);
            return c;
        }

        static string ValueOf(AutomationElement el, string type, IntPtr h, string name)
        {
            switch (type)
            {
                case "Edit":
                case "Document":
                case "Spinner":
                    return PatternValue(el);
                case "ComboBox":
                    {
                        string selected = Native.ComboSelected(h);
                        return selected ?? PatternValue(el);
                    }
                case "CheckBox":
                    {
                        object v = el.GetCachedPropertyValue(TogglePattern.ToggleStateProperty, true);
                        if (!(v is ToggleState)) return "off";
                        ToggleState state = (ToggleState)v;
                        if (state == ToggleState.On) return "on";
                        if (state == ToggleState.Indeterminate) return "mixed";
                        return "off";
                    }
                case "RadioButton":
                    {
                        object v = el.GetCachedPropertyValue(SelectionItemPattern.IsSelectedProperty, true);
                        return (v is bool && (bool)v) ? "on" : "off";
                    }
                case "Text":
                    return name;
                case "StatusBar":
                    return StatusText(el, name);
                default:
                    return Rows(el);
            }
        }

        static string PatternValue(AutomationElement el)
        {
            object v = el.GetCachedPropertyValue(ValuePattern.ValueProperty, true);
            string s = v as string;
            return s ?? "";
        }

        static string StatusText(AutomationElement el, string name)
        {
            if (!string.IsNullOrEmpty(name)) return name;
            List<string> parts = new List<string>();
            foreach (AutomationElement part in el.FindAll(TreeScope.Children, Automation.ControlViewCondition))
            {
                string text = Str(part.Cached.Name);
                if (text.Length > 0) parts.Add(text);
            }
            return string.Join(" | ", parts.ToArray());
        }

        // Enough to notice that the application appended a record.
        static string Rows(AutomationElement el)
        {
            int rows = 0;
            string last = null;
            foreach (AutomationElement row in el.FindAll(TreeScope.Children, Automation.ControlViewCondition))
            {
                if (!RowTypes.Contains(TypeName(row.Cached.ControlType))) continue;
                rows++;
                last = Str(row.Cached.Name);
            }
            if (rows == 0) return "rows=0";
            return "rows=" + rows + "; last=" + last;
        }

        static List<string> OptionsOf(AutomationElement el, IntPtr h)
        {
            // A closed combo box often has no ListItem descendants; the control itself knows.
            List<string> items = Native.ComboItems(h, 500);
            if (items.Count > 0) return items;
            Condition isItem = new PropertyCondition(AutomationElement.ControlTypeProperty, System.Windows.Automation.ControlType.ListItem);
            foreach (AutomationElement item in el.FindAll(TreeScope.Descendants, isItem))
            {
                if (items.Count >= 500) break;
                items.Add(Str(item.Cached.Name));
            }
            return items;
        }

        static string Str(string s) { return s ?? ""; }

        // --- JSON shapes ----------------------------------------------------------------

        public Obj ToJson()
        {
            List<object> windows = new List<object>();
            foreach (Window w in Windows)
            {
                List<object> controls = new List<object>();
                foreach (Control c in w.Controls) controls.Add(ControlJson(c));
                windows.Add(new Obj().Set("key", w.Key).Set("title", w.Title).Set("class_name", w.ClassName)
                    .Set("main", w.Main).Set("rect", w.Rect).Set("controls", controls));
            }
            return new Obj().Set("windows", windows);
        }

        static Obj ControlJson(Control c)
        {
            Obj o = new Obj().Set("key", c.Key).Set("automation_id", c.AutomationId).Set("name", c.Name)
                .Set("control_type", c.ControlType).Set("class_name", c.ClassName).Set("rect", c.Rect)
                .Set("enabled", c.Enabled).Set("focusable", c.Focusable).Set("offscreen", c.Offscreen)
                .Set("depth", c.Depth);
            if (c.HasValue) o.Set("value", c.Value);
            if (c.Options != null) o.Set("options", c.Options);
            return o;
        }

        public static Obj WindowRef(Window w)
        {
            return new Obj().Set("key", w.Key).Set("title", w.Title).Set("class_name", w.ClassName).Set("main", w.Main);
        }

        public static Obj WindowSummary(Window w)
        {
            List<string> texts = new List<string>();
            List<object> buttons = new List<object>();
            foreach (Control c in w.Controls)
            {
                if (c.ControlType == "Text" && c.Name.Length > 0) texts.Add(c.Name.Replace("\r", ""));
                if (c.ControlType == "Button") buttons.Add(new Obj().Set("name", c.Name).Set("automation_id", c.AutomationId));
            }
            return WindowRef(w).Set("text", string.Join("\n", texts.ToArray())).Set("buttons", buttons);
        }

        public static Obj Selector(Control c)
        {
            return new Obj().Set("key", c.Key).Set("window", WindowRef(c.Window)).Set("automation_id", c.AutomationId)
                .Set("name", c.Name).Set("control_type", c.ControlType).Set("class_name", c.ClassName);
        }
    }
}
