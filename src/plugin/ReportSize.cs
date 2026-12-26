using System;

// All dimensions use the root canvas's logical units. Only the report scales,
// so dragging and the BPP dock keep their existing coordinate system.
internal static class ReportSize
{
    internal const int Default = 100, Min = 70, Max = 130, Step = 10;
    private const float Margin = 12f;

    internal static int Normalize(int percent)
    {
        int bounded = Math.Max(Min, Math.Min(Max, percent));
        return ((bounded + Step / 2) / Step) * Step;
    }

    private static bool Valid(float length)
    {
        return length > 0 && !float.IsInfinity(length);
    }

    // Transient viewports smaller than the two margins need the full space.
    private static float Inset(float viewport)
    {
        return viewport > 2 * Margin ? Margin : 0;
    }

    private static float Fit(float scale, float viewport, float extent)
    {
        if (!Valid(viewport) || !Valid(extent)) return scale;
        float available = viewport - 2 * Inset(viewport);
        return Math.Min(scale, Math.Max(float.Epsilon, available / extent));
    }

    internal static float Scale(int percent, float viewportWidth, float viewportHeight,
                                float panelWidth, float panelHeight)
    {
        float scale = Normalize(percent) / 100f;
        scale = Fit(scale, viewportWidth, panelWidth);
        return Fit(scale, viewportHeight, panelHeight);
    }

    private static float Position(float offset, float viewport, float scaledExtent)
    {
        if (!Valid(viewport)) return 0;
        float inset = Inset(viewport);
        if (!Valid(scaledExtent) || !Valid(offset)) return inset;
        return Math.Max(inset, Math.Min(offset, viewport - inset - scaledExtent));
    }

    internal static float X(float left, float viewportWidth, float widthOnScreen)
    {
        return Position(left, viewportWidth, widthOnScreen);
    }

    internal static float Y(float top, float viewportHeight, float heightOnScreen)
    {
        return Position(top, viewportHeight, heightOnScreen);
    }
}
