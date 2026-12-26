using System;

public static class ReportSizeTests
{
    private static void Require(bool condition, string message)
    {
        if (!condition) throw new InvalidOperationException(message);
    }

    private static void Near(float actual, float expected, string message)
    {
        Require(Math.Abs(actual - expected) < 0.001f, message + " (" + actual + " vs " + expected + ")");
    }

    private static void CheckViewport(float width, float height)
    {
        float density = Math.Max(.25f, Math.Min(width / 1920f, height / 1080f));
        float w = width / density, h = height / density;
        const float panelW = 400f, panelH = 360f;
        float x = ReportSize.X(w, w, panelW * .7f);
        float y = ReportSize.Y(h, h, panelH * .7f);
        for (int percent = ReportSize.Min; percent <= ReportSize.Max; percent += ReportSize.Step)
        {
            float scale = ReportSize.Scale(percent, w, h, panelW, panelH);
            Near(scale, percent / 100f, "unexpected fit on ordinary viewport");
            // Zoom up from a position against both far edges.
            x = ReportSize.X(x, w, panelW * scale);
            y = ReportSize.Y(y, h, panelH * scale);
            Near(x + panelW * scale, w - 12, "right edge");
            Near(y + panelH * scale, h - 12, "bottom edge");
            Near(ReportSize.X(-50, w, panelW * scale), 12, "left edge");
            Near(ReportSize.Y(-50, h, panelH * scale), 12, "top edge");
            Near(ReportSize.X(75, w, panelW * scale), 75, "keep left position");
            Near(ReportSize.Y(43, h, panelH * scale), 43, "keep top position");
        }
    }

    public static void Run()
    {
        Require(ReportSize.Default == 100 && ReportSize.Step == 10, "default and step");
        Require(ReportSize.Normalize(int.MinValue) == 70 && ReportSize.Normalize(int.MaxValue) == 130,
                "clamp before rounding");
        Require(ReportSize.Normalize(74) == 70 && ReportSize.Normalize(75) == 80 &&
                ReportSize.Normalize(104) == 100 && ReportSize.Normalize(105) == 110, "rounding");
        CheckViewport(1280, 720);
        CheckViewport(1920, 1080);
        CheckViewport(2560, 1440);
        CheckViewport(3840, 2160);
        CheckViewport(3440, 1440);
        CheckViewport(2520, 1080);
        Near(ReportSize.Scale(130, 344, 720, 400, 360), .8f, "constrain width");
        Near(ReportSize.Scale(130, 900, 224, 400, 400), .5f, "fit below user minimum");
        Near(ReportSize.Scale(130, 344, 224, 400, 400), .5f, "both dimensions");
        Near(ReportSize.Scale(130, 1600, 900, 400, 400), 1.3f, "restore selected zoom");
        Near(ReportSize.Scale(100, 20, 15, 400, 300), .05f, "tiny viewport");
        Near(ReportSize.Y(30, 15, 15), 0, "tiny viewport anchor");
        foreach (var bad in new[] { float.NaN, float.NegativeInfinity, float.PositiveInfinity, 0f, -5f })
        {
            Near(ReportSize.Scale(110, bad, 224, 400, 400), .5f, "fit valid axis");
            Near(ReportSize.Scale(110, 800, 600, bad, bad), 1.1f, "invalid dimensions");
            Near(ReportSize.X(bad, 800, 400), 12, "invalid left");
            Near(ReportSize.Y(40, bad, 400), 0, "invalid viewport");
            Near(ReportSize.Y(80, 600, bad), 12, "invalid height");
        }
        Console.WriteLine("ReportSize: zoom, fit, drag bounds and invalid input checks passed");
    }
}
