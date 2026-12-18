// Win32 calls of the recorder. Everything here reads Windows' own tables and returns at
// once, so the hook callbacks may use it.
using System;
using System.Collections.Generic;
using System.Runtime.CompilerServices;
using System.Runtime.InteropServices;
using System.Text;

namespace ApprenticeRecorder
{
    static class Native
    {
        public delegate IntPtr HookProc(int nCode, IntPtr wParam, IntPtr lParam);
        public delegate bool EnumWindowsProc(IntPtr hWnd, IntPtr lParam);

        public const int WH_KEYBOARD_LL = 13;
        public const int WH_MOUSE_LL = 14;
        public const int WM_KEYDOWN = 0x100;
        public const int WM_KEYUP = 0x101;
        public const int WM_SYSKEYDOWN = 0x104;
        public const int WM_SYSKEYUP = 0x105;
        public const int WM_LBUTTONDOWN = 0x201;
        public const int WM_LBUTTONUP = 0x202;
        public const int WM_RBUTTONDOWN = 0x204;
        public const int WM_RBUTTONUP = 0x205;
        public const uint GA_ROOT = 2;
        const uint CB_GETCOUNT = 0x146;
        const uint CB_GETCURSEL = 0x147;
        const uint CB_GETLBTEXT = 0x148;
        const uint CB_GETLBTEXTLEN = 0x149;

        [StructLayout(LayoutKind.Sequential)]
        public struct POINT { public int x; public int y; }

        [StructLayout(LayoutKind.Sequential)]
        public struct RECT { public int left; public int top; public int right; public int bottom; }

        [StructLayout(LayoutKind.Sequential)]
        public struct MSLLHOOKSTRUCT
        {
            public POINT pt;
            public uint mouseData;
            public uint flags;
            public uint time;
            public IntPtr extra;
        }

        [StructLayout(LayoutKind.Sequential)]
        public struct KBDLLHOOKSTRUCT
        {
            public uint vk;
            public uint scan;
            public uint flags;
            public uint time;
            public IntPtr extra;
        }

        [StructLayout(LayoutKind.Sequential)]
        public struct GUITHREADINFO
        {
            public int cbSize;
            public uint flags;
            public IntPtr hwndActive;
            public IntPtr hwndFocus;
            public IntPtr hwndCapture;
            public IntPtr hwndMenuOwner;
            public IntPtr hwndMoveSize;
            public IntPtr hwndCaret;
            public RECT rcCaret;
        }

        [DllImport("user32.dll", SetLastError = true)]
        public static extern IntPtr SetWindowsHookEx(int idHook, HookProc lpfn, IntPtr hMod, uint dwThreadId);

        [DllImport("user32.dll")]
        public static extern bool UnhookWindowsHookEx(IntPtr hhk);

        [DllImport("user32.dll")]
        public static extern IntPtr CallNextHookEx(IntPtr hhk, int nCode, IntPtr wParam, IntPtr lParam);

        [DllImport("kernel32.dll", CharSet = CharSet.Unicode)]
        public static extern IntPtr GetModuleHandle(string lpModuleName);

        [DllImport("user32.dll")]
        public static extern IntPtr WindowFromPoint(POINT point);

        [DllImport("user32.dll")]
        public static extern bool GetGUIThreadInfo(uint idThread, ref GUITHREADINFO info);

        [DllImport("user32.dll")]
        public static extern IntPtr GetAncestor(IntPtr hwnd, uint flags);

        [DllImport("user32.dll", CharSet = CharSet.Unicode)]
        static extern int GetClassName(IntPtr hWnd, StringBuilder name, int max);

        [DllImport("user32.dll")]
        public static extern uint GetWindowThreadProcessId(IntPtr hWnd, out uint processId);

        [DllImport("user32.dll")]
        static extern bool EnumWindows(EnumWindowsProc lpEnumFunc, IntPtr lParam);

        [DllImport("user32.dll")]
        static extern bool IsWindowVisible(IntPtr hWnd);

        [DllImport("user32.dll")]
        public static extern bool IsWindow(IntPtr hWnd);

        [DllImport("user32.dll")]
        public static extern bool SetProcessDPIAware();

        [DllImport("user32.dll")]
        public static extern int GetSystemMetrics(int index);

        [DllImport("user32.dll", CharSet = CharSet.Unicode, EntryPoint = "SendMessageW")]
        static extern IntPtr SendMessageText(IntPtr hWnd, uint msg, IntPtr wParam, StringBuilder lParam);

        [DllImport("user32.dll", CharSet = CharSet.Unicode, EntryPoint = "SendMessageW")]
        static extern IntPtr SendMessagePtr(IntPtr hWnd, uint msg, IntPtr wParam, IntPtr lParam);

        // Same call as LegacyUI.psm1. A compiled exe loads the Win32 and WinForms providers by
        // itself; doing it explicitly keeps recorder and replay seeing the same tree.
        [MethodImpl(MethodImplOptions.NoInlining)]
        public static void LoadUiaProviders()
        {
            System.Windows.Automation.ClientSettings.RegisterClientSideProviders(
                new System.Windows.Automation.ClientSideProviderDescription[0]);
        }

        public static string ClassOf(IntPtr hwnd)
        {
            if (hwnd == IntPtr.Zero) return "";
            StringBuilder sb = new StringBuilder(256);
            GetClassName(hwnd, sb, sb.Capacity);
            return sb.ToString();
        }

        public static IntPtr RootOf(IntPtr hwnd)
        {
            if (hwnd == IntPtr.Zero) return IntPtr.Zero;
            return GetAncestor(hwnd, GA_ROOT);
        }

        public static int ProcessOf(IntPtr hwnd)
        {
            if (hwnd == IntPtr.Zero) return 0;
            uint pid;
            GetWindowThreadProcessId(hwnd, out pid);
            return (int)pid;
        }

        public static List<IntPtr> TopWindows(int pid)
        {
            List<IntPtr> list = new List<IntPtr>();
            EnumWindowsProc callback = delegate (IntPtr h, IntPtr l)
            {
                uint wpid;
                GetWindowThreadProcessId(h, out wpid);
                if (wpid == (uint)pid && IsWindowVisible(h)) list.Add(h);
                return true;
            };
            EnumWindows(callback, IntPtr.Zero);
            GC.KeepAlive(callback);
            return list;
        }

        // Same list as Test-TransientClass in LegacyUI.psm1: popups that come and go with a
        // click (an opened drop-down list, a menu, a tooltip) are not windows of the task.
        public static bool IsTransientClass(string cls)
        {
            if (string.IsNullOrEmpty(cls)) return false;
            if (cls == "ComboLBox" || cls == "#32768" || cls == "SysShadow" || cls == "IME" || cls == "MSCTFIME UI") return true;
            return cls.IndexOf("tooltips_class32", StringComparison.OrdinalIgnoreCase) >= 0;
        }

        // Null means "not a classic combo box, ask UI Automation".
        public static string ComboSelected(IntPtr h)
        {
            if (h == IntPtr.Zero) return null;
            int count = SendMessagePtr(h, CB_GETCOUNT, IntPtr.Zero, IntPtr.Zero).ToInt32();
            if (count <= 0) return null;
            int sel = SendMessagePtr(h, CB_GETCURSEL, IntPtr.Zero, IntPtr.Zero).ToInt32();
            if (sel < 0) return "";
            return ComboText(h, sel);
        }

        public static List<string> ComboItems(IntPtr h, int max)
        {
            List<string> items = new List<string>();
            if (h == IntPtr.Zero) return items;
            int count = SendMessagePtr(h, CB_GETCOUNT, IntPtr.Zero, IntPtr.Zero).ToInt32();
            for (int i = 0; i < count && i < max; i++) items.Add(ComboText(h, i));
            return items;
        }

        static string ComboText(IntPtr h, int index)
        {
            int len = SendMessagePtr(h, CB_GETLBTEXTLEN, (IntPtr)index, IntPtr.Zero).ToInt32();
            if (len < 0) return "";
            StringBuilder sb = new StringBuilder(len + 2);
            SendMessageText(h, CB_GETLBTEXT, (IntPtr)index, sb);
            return sb.ToString();
        }
    }
}
