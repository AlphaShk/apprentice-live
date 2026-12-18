// JSON writer. .NET Framework 4.8 has none built in and the project takes no packages.
using System;
using System.Collections;
using System.Collections.Generic;
using System.Globalization;
using System.Text;

namespace ApprenticeRecorder
{
    // Insertion-ordered object, so the trace reads top to bottom in a fixed order.
    sealed class Obj : IEnumerable<KeyValuePair<string, object>>
    {
        readonly List<string> order = new List<string>();
        readonly Dictionary<string, object> map = new Dictionary<string, object>();

        public Obj Set(string key, object value)
        {
            if (!map.ContainsKey(key)) order.Add(key);
            map[key] = value;
            return this;
        }

        public object this[string key]
        {
            get { object v; return map.TryGetValue(key, out v) ? v : null; }
        }

        public bool Has(string key) { return map.ContainsKey(key); }

        public Obj Copy()
        {
            Obj o = new Obj();
            foreach (string k in order) o.Set(k, map[k]);
            return o;
        }

        public IEnumerator<KeyValuePair<string, object>> GetEnumerator()
        {
            foreach (string k in order) yield return new KeyValuePair<string, object>(k, map[k]);
        }

        IEnumerator IEnumerable.GetEnumerator() { return GetEnumerator(); }
    }

    static class Json
    {
        public static string Write(object value)
        {
            StringBuilder sb = new StringBuilder(1 << 16);
            Value(sb, value);
            return sb.ToString();
        }

        static void Value(StringBuilder sb, object v)
        {
            if (v == null) { sb.Append("null"); return; }
            string s = v as string;
            if (s != null) { Str(sb, s); return; }
            if (v is bool) { sb.Append((bool)v ? "true" : "false"); return; }
            if (v is int || v is long || v is uint || v is short)
            {
                sb.Append(Convert.ToInt64(v, CultureInfo.InvariantCulture).ToString(CultureInfo.InvariantCulture));
                return;
            }
            if (v is double || v is float)
            {
                double d = Convert.ToDouble(v, CultureInfo.InvariantCulture);
                if (double.IsNaN(d) || double.IsInfinity(d)) sb.Append("null");
                else sb.Append(d.ToString("0.###", CultureInfo.InvariantCulture));
                return;
            }
            Obj o = v as Obj;
            if (o != null) { Object(sb, o); return; }
            IDictionary<string, object> dict = v as IDictionary<string, object>;
            if (dict != null) { Object(sb, dict); return; }
            IEnumerable list = v as IEnumerable;
            if (list != null)
            {
                sb.Append('[');
                bool first = true;
                foreach (object item in list)
                {
                    if (!first) sb.Append(", ");
                    first = false;
                    Value(sb, item);
                }
                sb.Append(']');
                return;
            }
            Str(sb, Convert.ToString(v, CultureInfo.InvariantCulture));
        }

        static void Object(StringBuilder sb, IEnumerable<KeyValuePair<string, object>> pairs)
        {
            sb.Append('{');
            bool first = true;
            foreach (KeyValuePair<string, object> pair in pairs)
            {
                if (!first) sb.Append(", ");
                first = false;
                Str(sb, pair.Key);
                sb.Append(": ");
                Value(sb, pair.Value);
            }
            sb.Append('}');
        }

        // Pure ASCII out, so nothing downstream has to guess an encoding.
        static void Str(StringBuilder sb, string s)
        {
            sb.Append('"');
            foreach (char c in s)
            {
                switch (c)
                {
                    case '"': sb.Append("\\\""); break;
                    case '\\': sb.Append("\\\\"); break;
                    case '\n': sb.Append("\\n"); break;
                    case '\r': sb.Append("\\r"); break;
                    case '\t': sb.Append("\\t"); break;
                    default:
                        if (c < 0x20 || c > 0x7E) sb.Append("\\u").Append(((int)c).ToString("x4", CultureInfo.InvariantCulture));
                        else sb.Append(c);
                        break;
                }
            }
            sb.Append('"');
        }
    }
}
