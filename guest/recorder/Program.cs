// Watches a person work in one application and writes what they did as a trace.
//   ApprenticeRecorder inspect --process <name> [--out file]
//   ApprenticeRecorder record --process <name> --out trace.json --stop stop.flag [--max-seconds 900]
// Nothing is injected into the target: low-level hooks for the input, UI Automation for
// the screen. Exit codes: 0 done, 2 usage error, 3 process not found or without window.
using System;
using System.Collections.Concurrent;
using System.Collections.Generic;
using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.Runtime.InteropServices;
using System.Text;
using System.Threading;
using System.Windows.Automation;
using System.Windows.Forms;

namespace ApprenticeRecorder
{
    sealed class RawInput
    {
        public int Kind;        // 1 mouse down, 2 mouse up, 3 key down, 4 key up
        public int Button;      // 1 left, 2 right
        public int X;
        public int Y;
        public int Vk;
        public double T;
        public IntPtr Hwnd;
        public string RootClass;
        public bool InTarget;
    }

    sealed class Ev
    {
        public double T;
        public Obj Body;
        public Ev(double t, Obj body) { T = t; Body = body; }
    }

    static class Program
    {
        static readonly Stopwatch Clock = Stopwatch.StartNew();
        static readonly ConcurrentQueue<RawInput> Inputs = new ConcurrentQueue<RawInput>();

        // Kept in static fields: Windows calls them for as long as the hooks are installed.
        static Native.HookProc mouseProc;
        static Native.HookProc keyProc;
        static IntPtr mouseHook = IntPtr.Zero;
        static IntPtr keyHook = IntPtr.Zero;
        static volatile bool stopping;
        static volatile int targetPid;

        static double Now() { return Clock.Elapsed.TotalSeconds; }

        static int Main(string[] args)
        {
            Native.SetProcessDPIAware();
            try { Native.LoadUiaProviders(); } catch (Exception) { }
            if (args.Length < 1) return Usage();
            string command = args[0];
            Dictionary<string, string> opts = new Dictionary<string, string>();
            for (int i = 1; i < args.Length; i++)
            {
                if (!args[i].StartsWith("--") || i + 1 >= args.Length) return Usage();
                opts[args[i].Substring(2)] = args[i + 1];
                i++;
            }
            string name;
            if (!opts.TryGetValue("process", out name) || name.Length == 0) return Usage();
            if (name.EndsWith(".exe", StringComparison.OrdinalIgnoreCase)) name = name.Substring(0, name.Length - 4);
            Process proc = FindProcess(name);
            if (proc == null)
            {
                Console.Error.WriteLine("No process '" + name + "' with a window.");
                return 3;
            }
            string outPath;
            opts.TryGetValue("out", out outPath);
            if (command == "inspect") return Inspect(proc, outPath);
            if (command != "record") return Usage();
            string stopPath;
            if (string.IsNullOrEmpty(outPath) || !opts.TryGetValue("stop", out stopPath) || stopPath.Length == 0) return Usage();
            double maxSeconds = 900;
            string max;
            if (opts.TryGetValue("max-seconds", out max))
            {
                if (!double.TryParse(max, NumberStyles.Float, CultureInfo.InvariantCulture, out maxSeconds)) return Usage();
            }
            return new Recorder(proc, outPath, stopPath, maxSeconds).Run();
        }

        static int Usage()
        {
            Console.Error.WriteLine("Use: ApprenticeRecorder inspect --process <name> [--out file]");
            Console.Error.WriteLine("     ApprenticeRecorder record --process <name> --out trace.json --stop stop.flag [--max-seconds 900]");
            return 2;
        }

        static Process FindProcess(string name)
        {
            foreach (Process p in Process.GetProcessesByName(name))
            {
                try { if (p.MainWindowHandle != IntPtr.Zero) return p; } catch (InvalidOperationException) { }
            }
            return null;
        }

        public static Obj AppInfo(Process proc, string name)
        {
            string exe = "";
            try { exe = proc.MainModule.FileName; } catch (Exception) { }
            IntPtr main = proc.MainWindowHandle;
            return new Obj().Set("process", name).Set("pid", proc.Id).Set("exe", exe)
                .Set("window_title", proc.MainWindowTitle ?? "").Set("window_class", Native.ClassOf(main))
                .Set("screen", new int[] { Native.GetSystemMetrics(0), Native.GetSystemMetrics(1) });
        }

        static int Inspect(Process proc, string outPath)
        {
            Snapshot s = Snapshot.Take(proc.Id, proc.MainWindowHandle, true, Now());
            Obj doc = new Obj().Set("version", 1).Set("app", AppInfo(proc, proc.ProcessName)).Set("snapshot", s.ToJson());
            string text = Json.Write(doc);
            if (string.IsNullOrEmpty(outPath)) Console.Out.WriteLine(text);
            else File.WriteAllText(outPath, text, new UTF8Encoding(false));
            return 0;
        }

        // --- hooks: they only note what an input was aimed at and queue it ----------------

        public static bool StartHooks()
        {
            ManualResetEvent ready = new ManualResetEvent(false);
            Thread thread = new Thread(delegate ()
            {
                mouseProc = MouseHook;
                keyProc = KeyHook;
                IntPtr module = Native.GetModuleHandle(null);
                mouseHook = Native.SetWindowsHookEx(Native.WH_MOUSE_LL, mouseProc, module, 0);
                keyHook = Native.SetWindowsHookEx(Native.WH_KEYBOARD_LL, keyProc, module, 0);
                System.Windows.Forms.Timer timer = new System.Windows.Forms.Timer();
                timer.Interval = 150;
                timer.Tick += delegate (object sender, EventArgs e) { if (stopping) Application.ExitThread(); };
                timer.Start();
                ready.Set();
                // Low-level hooks are called on the installing thread and need its message loop.
                Application.Run();
                timer.Stop();
                if (mouseHook != IntPtr.Zero) Native.UnhookWindowsHookEx(mouseHook);
                if (keyHook != IntPtr.Zero) Native.UnhookWindowsHookEx(keyHook);
            });
            thread.SetApartmentState(ApartmentState.STA);
            thread.IsBackground = true;
            thread.Start();
            ready.WaitOne(5000);
            return mouseHook != IntPtr.Zero && keyHook != IntPtr.Zero;
        }

        public static void StopHooks() { stopping = true; }

        public static void SetTarget(int pid) { targetPid = pid; }

        // Must return at once, or Windows silently removes the hook. Only calls that read
        // Windows' own tables: no UI Automation here.
        static void Aim(RawInput r, IntPtr hwnd)
        {
            r.Hwnd = hwnd;
            r.InTarget = hwnd != IntPtr.Zero && Native.ProcessOf(hwnd) == targetPid;
            r.RootClass = Native.ClassOf(Native.RootOf(hwnd));
        }

        static IntPtr MouseHook(int code, IntPtr wParam, IntPtr lParam)
        {
            try
            {
                if (code >= 0)
                {
                    int msg = wParam.ToInt32();
                    if (msg == Native.WM_LBUTTONDOWN || msg == Native.WM_LBUTTONUP || msg == Native.WM_RBUTTONDOWN || msg == Native.WM_RBUTTONUP)
                    {
                        Native.MSLLHOOKSTRUCT s = (Native.MSLLHOOKSTRUCT)Marshal.PtrToStructure(lParam, typeof(Native.MSLLHOOKSTRUCT));
                        RawInput r = new RawInput();
                        bool down = msg == Native.WM_LBUTTONDOWN || msg == Native.WM_RBUTTONDOWN;
                        r.Kind = down ? 1 : 2;
                        r.Button = (msg == Native.WM_LBUTTONDOWN || msg == Native.WM_LBUTTONUP) ? 1 : 2;
                        r.X = s.pt.x;
                        r.Y = s.pt.y;
                        r.T = Now();
                        if (down) Aim(r, Native.WindowFromPoint(s.pt));
                        Inputs.Enqueue(r);
                    }
                }
            }
            catch (Exception) { }
            return Native.CallNextHookEx(IntPtr.Zero, code, wParam, lParam);
        }

        static IntPtr KeyHook(int code, IntPtr wParam, IntPtr lParam)
        {
            try
            {
                if (code >= 0)
                {
                    int msg = wParam.ToInt32();
                    bool down = msg == Native.WM_KEYDOWN || msg == Native.WM_SYSKEYDOWN;
                    bool up = msg == Native.WM_KEYUP || msg == Native.WM_SYSKEYUP;
                    if (down || up)
                    {
                        Native.KBDLLHOOKSTRUCT s = (Native.KBDLLHOOKSTRUCT)Marshal.PtrToStructure(lParam, typeof(Native.KBDLLHOOKSTRUCT));
                        RawInput r = new RawInput();
                        r.Kind = down ? 3 : 4;
                        r.Vk = (int)s.vk;
                        r.T = Now();
                        if (down)
                        {
                            Native.GUITHREADINFO info = new Native.GUITHREADINFO();
                            info.cbSize = Marshal.SizeOf(typeof(Native.GUITHREADINFO));
                            IntPtr target = IntPtr.Zero;
                            if (Native.GetGUIThreadInfo(0, ref info))
                                target = info.hwndFocus != IntPtr.Zero ? info.hwndFocus : info.hwndActive;
                            Aim(r, target);
                        }
                        Inputs.Enqueue(r);
                    }
                }
            }
            catch (Exception) { }
            return Native.CallNextHookEx(IntPtr.Zero, code, wParam, lParam);
        }

        public static bool TryDequeue(out RawInput r) { return Inputs.TryDequeue(out r); }

        public static RawInput[] Queued() { return Inputs.ToArray(); }

        public static double Time() { return Now(); }
    }

    sealed class Recorder
    {
        const int MaxWarnings = 50;
        static readonly HashSet<string> LeafTypes = new HashSet<string> {
            "Button", "CheckBox", "RadioButton", "Edit", "ComboBox", "Text", "Hyperlink",
            "Document", "Spinner", "Slider" };

        readonly Process proc;
        readonly string name;
        readonly string outPath;
        readonly string stopPath;
        readonly string readyPath;
        readonly double maxSeconds;
        IntPtr mainHwnd;

        readonly List<Ev> events = new List<Ev>();
        readonly List<string> warnings = new List<string>();
        readonly List<Snapshot> recent = new List<Snapshot>();
        Snapshot last;
        readonly Dictionary<string, string> values = new Dictionary<string, string>();
        Dictionary<string, Obj> knownWindows = new Dictionary<string, Obj>();

        // Marks per control key, dropped at every boundary.
        readonly HashSet<string> touched = new HashSet<string>();
        readonly HashSet<string> typed = new HashSet<string>();
        readonly Dictionary<string, double> lastKey = new Dictionary<string, double>();
        Control focus;
        double lastInput = -10;
        bool ctrl, alt, shift, win;

        public Recorder(Process proc, string outPath, string stopPath, double maxSeconds)
        {
            this.proc = proc;
            this.name = proc.ProcessName;
            this.outPath = Path.GetFullPath(outPath);
            this.stopPath = Path.GetFullPath(stopPath);
            this.readyPath = this.outPath + ".ready";
            this.maxSeconds = maxSeconds;
            this.mainHwnd = proc.MainWindowHandle;
        }

        public int Run()
        {
            TryDelete(stopPath);
            TryDelete(readyPath);
            string recordedAt = DateTime.UtcNow.ToString("o", CultureInfo.InvariantCulture);
            Obj app = Program.AppInfo(proc, name);
            Snapshot initial = Snapshot.Take(proc.Id, mainHwnd, true, Program.Time());
            Remember(initial);
            foreach (KeyValuePair<string, Control> pair in initial.ByKey)
                if (pair.Value.HasValue) values[pair.Key] = pair.Value.Value;
            knownWindows = WindowRefs(initial);
            Program.SetTarget(proc.Id);
            if (!Program.StartHooks()) Warn("hooks", new InvalidOperationException("The input hooks could not be installed."));
            File.WriteAllText(readyPath, "READY", new UTF8Encoding(false));
            Console.Out.WriteLine("READY");
            Console.Out.Flush();
            double start = Program.Time();

            double scheduled = -1;
            double lastLook = Program.Time();
            double lastFocusPoll = 0;
            double lastStopCheck = 0;
            while (true)
            {
                RawInput r;
                if (Program.TryDequeue(out r))
                {
                    try
                    {
                        if (Handle(r)) scheduled = Program.Time() + 0.25;
                    }
                    catch (Exception ex) { Warn("Handle", ex); }
                    continue;
                }
                double now = Program.Time();
                if ((scheduled > 0 && now >= scheduled) || now - lastLook >= 0.4)
                {
                    scheduled = -1;
                    try { Flush(false, null); } catch (Exception ex) { Warn("Flush", ex); }
                    lastLook = Program.Time();
                }
                if (now - lastFocusPoll >= 0.06)
                {
                    PollFocus();
                    lastFocusPoll = now;
                }
                if (now - lastStopCheck >= 0.2)
                {
                    lastStopCheck = now;
                    if (File.Exists(stopPath) || now - start >= maxSeconds) break;
                }
                Thread.Sleep(12);
            }

            Program.StopHooks();
            RawInput rest;
            while (Program.TryDequeue(out rest))
            {
                try { Handle(rest); } catch (Exception ex) { Warn("Handle", ex); }
            }
            try { Flush(true, null); } catch (Exception ex) { Warn("Flush", ex); }
            Obj final = new Obj().Set("windows", new List<object>());
            try { final = Snapshot.Take(proc.Id, MainWindow(), false, Program.Time()).ToJson(); }
            catch (Exception ex) { Warn("final", ex); }
            double duration = Program.Time() - start;

            SortByTime(events);
            List<object> body = new List<object>();
            foreach (Ev e in events) body.Add(e.Body);
            Obj trace = new Obj().Set("version", 1).Set("app", app).Set("recorded_at", recordedAt)
                .Set("duration_s", duration).Set("initial", initial.ToJson()).Set("events", body)
                .Set("final", final).Set("warnings", warnings);
            File.WriteAllText(outPath, Json.Write(trace), new UTF8Encoding(false));
            TryDelete(readyPath);
            TryDelete(stopPath);
            return 0;
        }

        // --- one queued input -------------------------------------------------------------

        // True when the input concerned the target, so a look shortly after is worth it.
        bool Handle(RawInput r)
        {
            if (r.Kind == 3 || r.Kind == 4) return HandleKey(r);
            if (r.Kind == 1) return HandleClick(r);
            return false;
        }

        bool HandleKey(RawInput r)
        {
            bool down = r.Kind == 3;
            switch (r.Vk)
            {
                case 0x10: case 0xA0: case 0xA1: shift = down; return false;
                case 0x11: case 0xA2: case 0xA3: ctrl = down; return false;
                case 0x12: case 0xA4: case 0xA5: alt = down; return false;
                case 0x5B: case 0x5C: win = down; return false;
            }
            if (!down || !r.InTarget) return false;
            lastInput = r.T;
            Control aimed = ByHandle(r.Hwnd);
            PollFocus();
            Control meant = aimed ?? focus;
            if (meant != null) touched.Add(meant.Key);
            if (focus != null) touched.Add(focus.Key);
            string key = CommandKeyName(r.Vk, meant != null ? meant.ControlType : "");
            if (key == null)
            {
                // Typing produces no event; the value it leaves does, later.
                if (meant != null)
                {
                    typed.Add(meant.Key);
                    lastKey[meant.Key] = r.T;
                }
                return true;
            }
            Obj ev = new Obj().Set("t", r.T).Set("type", "key").Set("key", key).Set("mods", Mods())
                .Set("target", meant != null ? (object)Snapshot.Selector(meant) : null);
            Flush(true, new Ev(r.T, ev));
            return true;
        }

        List<string> Mods()
        {
            List<string> mods = new List<string>();
            if (ctrl) mods.Add("CTRL");
            if (alt) mods.Add("ALT");
            if (shift) mods.Add("SHIFT");
            if (win) mods.Add("WIN");
            return mods;
        }

        // Null means typing.
        string CommandKeyName(int vk, string focusedType)
        {
            if (vk >= 0x70 && vk <= 0x87) return "F" + (vk - 0x6F);
            if (vk == 0x0D) return "ENTER";
            if (vk == 0x09) return "TAB";
            if (vk == 0x1B) return "ESC";
            // Ctrl+PageDown / Ctrl+PageUp turn the page of a tab control (Ctrl+Tab is the MDI's).
            if (ctrl && vk == 0x22) return "PGDN";
            if (ctrl && vk == 0x21) return "PGUP";
            if (vk == 0x20)
            {
                // In a text field a space is a character.
                if (focusedType == "Button" || focusedType == "CheckBox" || focusedType == "RadioButton") return "SPACE";
                return null;
            }
            bool letterOrDigit = (vk >= 0x41 && vk <= 0x5A) || (vk >= 0x30 && vk <= 0x39);
            // Ctrl+Alt together is AltGr on German layouts: typing @, \ or {.
            if (letterOrDigit && (ctrl != alt))
            {
                if (ctrl && vk == 0x56) return null;
                return ((char)vk).ToString();
            }
            return null;
        }

        bool HandleClick(RawInput r)
        {
            if (!r.InTarget) return false;
            lastInput = r.T;
            Control known = ByHandle(r.Hwnd);
            Obj target;
            string key = null;
            if (known != null && !Native.IsTransientClass(r.RootClass) && LeafTypes.Contains(known.ControlType))
            {
                // Safe even if the click has since closed the control's window.
                target = Snapshot.Selector(known).Set("chain", new List<object>());
                key = known.Key;
            }
            else
            {
                target = Live(r, out key);
                if (target == null) return false;
            }
            if (key != null) touched.Add(key);
            PollFocus();
            Obj ev = new Obj().Set("t", r.T).Set("type", "click").Set("button", r.Button == 1 ? "left" : "right")
                .Set("x", r.X).Set("y", r.Y).Set("target", target);
            Flush(true, new Ev(r.T, ev));
            return true;
        }

        // Asks the screen what is under the point, with its parents up to its own top-level
        // window. UI Automation would go on from a dialog into the window that owns it and
        // file the click under the wrong window.
        Obj Live(RawInput r, out string key)
        {
            key = null;
            AutomationElement el;
            try { el = AutomationElement.FromPoint(new System.Windows.Point(r.X, r.Y)); }
            catch (Exception ex) { Warn("FromPoint", ex); return null; }
            if (el == null || el.Current.ProcessId != proc.Id) return null;
            if (Snapshot.TypeName(el.Current.ControlType) == "Tab")
            {
                AutomationElement item = TabItemAt(el, r.X, r.Y);
                if (item != null) el = item;
            }
            IntPtr handle = new IntPtr(el.Current.NativeWindowHandle);
            TreeWalker walker = TreeWalker.ControlViewWalker;
            List<object> chain = new List<object>();
            IntPtr root = handle != IntPtr.Zero ? Native.RootOf(handle) : IntPtr.Zero;
            AutomationElement node = el;
            for (int i = 0; i < 16 && !(handle != IntPtr.Zero && handle == root); i++)
            {
                AutomationElement parent = walker.GetParent(node);
                if (parent == null || Automation.Compare(parent, AutomationElement.RootElement)) break;
                chain.Add(LiveRef(parent));
                IntPtr ph = new IntPtr(parent.Current.NativeWindowHandle);
                if (ph != IntPtr.Zero)
                {
                    if (root == IntPtr.Zero) root = Native.RootOf(ph);
                    if (ph == root) break;
                }
                node = parent;
            }
            if (root == IntPtr.Zero) root = Native.RootOf(r.Hwnd);
            Snapshot s = last;
            Window window = null;
            if (s != null)
                foreach (Window w in s.Windows)
                    if (w.Handle == root) { window = w; break; }
            Obj windowRef;
            string windowKey;
            if (window != null)
            {
                windowRef = Snapshot.WindowRef(window);
                windowKey = window.Key;
            }
            else
            {
                string cls = Native.ClassOf(root);
                string title = "";
                try { title = AutomationElement.FromHandle(root).Current.Name ?? ""; } catch (Exception) { }
                windowKey = cls + "|" + title;
                windowRef = new Obj().Set("key", windowKey).Set("title", title).Set("class_name", cls)
                    .Set("main", false).Set("transient", Native.IsTransientClass(cls));
            }
            Control match = Match(el, s);
            string aid = el.Current.AutomationId ?? "";
            string type = Snapshot.TypeName(el.Current.ControlType);
            string elName = el.Current.Name ?? "";
            key = match != null ? match.Key : windowKey + "/" + (aid.Length > 0 ? aid : type + ":" + elName);
            return new Obj().Set("key", key).Set("window", windowRef).Set("automation_id", aid).Set("name", elName)
                .Set("control_type", type).Set("class_name", el.Current.ClassName ?? "").Set("chain", chain);
        }

        // A tab strip can answer FromPoint with itself. The click meant the tab under the
        // point: replay selects that tab, and a click on the strip alone would be dropped.
        static AutomationElement TabItemAt(AutomationElement tab, int x, int y)
        {
            try
            {
                Condition isItem = new PropertyCondition(AutomationElement.ControlTypeProperty, System.Windows.Automation.ControlType.TabItem);
                foreach (AutomationElement item in tab.FindAll(TreeScope.Children, isItem))
                {
                    System.Windows.Rect rect = item.Current.BoundingRectangle;
                    if (!rect.IsEmpty && rect.Contains(new System.Windows.Point(x, y))) return item;
                }
            }
            catch (Exception) { }
            return null;
        }

        static Obj LiveRef(AutomationElement el)
        {
            return new Obj().Set("automation_id", el.Current.AutomationId ?? "").Set("name", el.Current.Name ?? "")
                .Set("control_type", Snapshot.TypeName(el.Current.ControlType)).Set("class_name", el.Current.ClassName ?? "");
        }

        // A live element's control in a snapshot: by native window handle first; else the
        // same type and AutomationId, or, without an id, the same name.
        static Control Match(AutomationElement el, Snapshot s)
        {
            if (s == null) return null;
            IntPtr h = new IntPtr(el.Current.NativeWindowHandle);
            Control c;
            if (h != IntPtr.Zero && s.ByHandle.TryGetValue(h.ToInt64(), out c)) return c;
            string type = Snapshot.TypeName(el.Current.ControlType);
            string aid = el.Current.AutomationId ?? "";
            string elName = el.Current.Name ?? "";
            foreach (Window w in s.Windows)
                foreach (Control candidate in w.Controls)
                {
                    if (candidate.ControlType != type) continue;
                    if (aid.Length > 0 ? candidate.AutomationId == aid : (candidate.AutomationId.Length == 0 && candidate.Name == elName))
                        return candidate;
                }
            return null;
        }

        // The control owning a handle, from the newest of the recent snapshots that knows it.
        Control ByHandle(IntPtr h)
        {
            if (h == IntPtr.Zero) return null;
            for (int i = recent.Count - 1; i >= 0; i--)
            {
                Control c;
                if (recent[i].ByHandle.TryGetValue(h.ToInt64(), out c)) return c;
            }
            return null;
        }

        // Whatever holds the focus right after an input is what the person acted on.
        void PollFocus()
        {
            try
            {
                AutomationElement f = AutomationElement.FocusedElement;
                if (f == null || f.Current.ProcessId != proc.Id) return;
                Control c = Match(f, last);
                if (c == null) return;
                focus = c;
                if (Program.Time() - lastInput <= 0.45) touched.Add(c.Key);
            }
            catch (Exception) { }
        }

        // --- Flush: what changed, and whose doing it was -----------------------------------

        void Flush(bool boundary, Ev action)
        {
            Snapshot s = Snapshot.Take(proc.Id, MainWindow(), false, Program.Time());
            double end = Program.Time();
            RawInput[] queued = Program.Queued();
            // The app's doing is dated when this look began, unless an input that can make the
            // app react (a click, a command or navigation key) was made while the screen was
            // being read: then just after that input, because an effect must not sort in front
            // of its cause. Characters typed meanwhile do not count, or a hasty person's next
            // field would sort in front of what the app did on leaving the last one.
            double now = s.T;
            foreach (RawInput q in queued)
                if (q.T <= end && q.InTarget && MayCause(q)) now = Math.Max(now, q.T + 0.001);
            List<Ev> mine = new List<Ev>();
            List<Ev> theirs = new List<Ev>();

            Dictionary<string, Obj> windows = WindowRefs(s);
            foreach (Window w in s.Windows)
                if (!knownWindows.ContainsKey(w.Key))
                    theirs.Add(new Ev(now, new Obj().Set("t", now).Set("type", "window_opened").Set("window", Snapshot.WindowSummary(w))));
            foreach (KeyValuePair<string, Obj> pair in knownWindows)
                if (!windows.ContainsKey(pair.Key))
                    theirs.Add(new Ev(now, new Obj().Set("t", now).Set("type", "window_closed").Set("window", pair.Value)));
            knownWindows = windows;

            // Keys still waiting in the queue were pressed before this look: their effect may
            // be visible already though nobody has noted where they went yet. Such a control
            // is left alone until the look after them.
            HashSet<string> pending = new HashSet<string>();
            foreach (RawInput q in queued)
            {
                if (q.Kind != 3 || !q.InTarget) continue;
                Control c;
                if (q.Hwnd != IntPtr.Zero && s.ByHandle.TryGetValue(q.Hwnd.ToInt64(), out c)) pending.Add(c.Key);
            }

            foreach (Window w in s.Windows)
                foreach (Control c in w.Controls)
                {
                    if (!c.HasValue) continue;
                    string old;
                    if (!values.TryGetValue(c.Key, out old)) { values[c.Key] = c.Value; continue; }
                    if (old == c.Value || pending.Contains(c.Key)) continue;
                    bool text = Snapshot.IsTextType(c.ControlType);
                    // Half-typed. Drop-downs and check boxes change in one go and are reported at once.
                    if (!boundary && text && focus != null && focus.Key == c.Key) continue;
                    // Focus alone is not enough for text: an app that clears its form after
                    // saving empties the field the cursor was left in.
                    bool user = text ? typed.Contains(c.Key) : touched.Contains(c.Key);
                    double t = now;
                    if (user)
                    {
                        // Never dated by this look, which may already show the app's reaction.
                        double keyT;
                        if (lastKey.TryGetValue(c.Key, out keyT)) t = keyT;
                        else if (action != null) t = action.T;
                    }
                    Obj ev = new Obj().Set("t", t).Set("type", "change").Set("target", Snapshot.Selector(c))
                        .Set("old", old).Set("new", c.Value).Set("by", user ? "user" : "app");
                    (user ? mine : theirs).Add(new Ev(t, ev));
                    values[c.Key] = c.Value;
                    typed.Remove(c.Key);
                    touched.Remove(c.Key);
                    lastKey.Remove(c.Key);
                }

            events.AddRange(mine);
            if (action != null) events.Add(action);
            events.AddRange(theirs);
            Remember(s);

            if (boundary)
            {
                touched.RemoveWhere(k => !pending.Contains(k));
                typed.RemoveWhere(k => !pending.Contains(k));
                List<string> stale = new List<string>();
                foreach (string k in lastKey.Keys) if (!pending.Contains(k)) stale.Add(k);
                foreach (string k in stale) lastKey.Remove(k);
                PollFocus();
                if (focus != null) touched.Add(focus.Key);
            }
        }

        static bool MayCause(RawInput q)
        {
            if (q.Kind == 1) return true;
            if (q.Kind != 3) return false;
            int vk = q.Vk;
            return vk == 0x09 || vk == 0x0D || vk == 0x1B || vk == 0x2E
                || (vk >= 0x21 && vk <= 0x28) || (vk >= 0x70 && vk <= 0x87);
        }

        void Remember(Snapshot s)
        {
            last = s;
            recent.Add(s);
            if (recent.Count > 8) recent.RemoveAt(0);
        }

        static Dictionary<string, Obj> WindowRefs(Snapshot s)
        {
            Dictionary<string, Obj> refs = new Dictionary<string, Obj>();
            foreach (Window w in s.Windows) refs[w.Key] = Snapshot.WindowRef(w);
            return refs;
        }

        IntPtr MainWindow()
        {
            if (mainHwnd != IntPtr.Zero && Native.IsWindow(mainHwnd)) return mainHwnd;
            try
            {
                proc.Refresh();
                mainHwnd = proc.MainWindowHandle;
            }
            catch (InvalidOperationException) { }
            return mainHwnd;
        }

        // Stable: a routine look can log the app's reaction before the input that caused it
        // was handled. The list is nearly sorted, so insertion sort.
        static void SortByTime(List<Ev> list)
        {
            for (int i = 1; i < list.Count; i++)
            {
                Ev item = list[i];
                int j = i - 1;
                while (j >= 0 && list[j].T > item.T)
                {
                    list[j + 1] = list[j];
                    j--;
                }
                list[j + 1] = item;
            }
        }

        void Warn(string where, Exception ex)
        {
            if (warnings.Count >= MaxWarnings) return;
            warnings.Add(where + ": " + ex.GetType().Name + ": " + ex.Message);
        }

        static void TryDelete(string path)
        {
            try { if (File.Exists(path)) File.Delete(path); } catch (IOException) { } catch (UnauthorizedAccessException) { }
        }
    }
}
