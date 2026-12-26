using System;
using System.Collections.Generic;
using System.Globalization;

// Names can include spaces and disambiguating inventory positions. Wrap at
// actual slot boundaries; never remove text to make it fit the HUD.
internal sealed class BoardPages
{
    internal const int Capacity = 5;
    private readonly List<string> lines = new List<string>();
    private string text;
    private float density;
    internal int Page { get; private set; }
    internal int Count { get { return (lines.Count + Capacity - 1) / Capacity; } }
    internal int Rows { get { return Math.Min(lines.Count, Capacity); } }

    internal void Set(string value, float scale, float width, Func<string,float> measure)
    {
        if (value == text && density == scale) return;
        lines.Clear();
        Page = 0;
        foreach (string paragraph in value.Split('\n'))
        {
            string line = "";
            int start = 0;
            for (int i = 1; i <= paragraph.Length; ++i)
            {
                if (i != paragraph.Length && paragraph[i - 1] != '、' &&
                    !(paragraph[i - 1] == ' ' && i + 1 < paragraph.Length &&
                      char.IsDigit(paragraph[i]) && paragraph[i+1] == '·')) continue;
                string unit = paragraph.Substring(start, i - start);
                start = i;
                if (line.Length != 0 && measure(line + unit) > width)
                {
                    lines.Add(line);
                    line = "";
                }
                if (measure(unit) <= width) { line += unit; continue; }
                // A single long name can exceed the entire width. Keep
                // surrogate pairs and combining accents on the same line.
                var elements = StringInfo.GetTextElementEnumerator(unit);
                while (elements.MoveNext())
                {
                    string part = elements.GetTextElement();
                    if (line.Length != 0 && measure(line + part) > width)
                    {
                        lines.Add(line);
                        line = "";
                    }
                    line += part;
                }
            }
            if (line.Length != 0) lines.Add(line);
        }
        text = value;
        density = scale;
    }

    internal void Turn(int delta)
    {
        Page = Math.Max(0, Math.Min(Count - 1, Page + delta));
    }

    internal string Line(int row)
    {
        int index = Page * Capacity + row;
        return index < lines.Count ? lines[index] : "";
    }
}
