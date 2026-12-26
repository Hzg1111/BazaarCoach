using UnityEngine;
using UnityEngine.SceneManagement;

// BPP 6.8.x creates these two UGUI siblings on the in-run settings dock.
// Keep the optional screen anchor separate from the hotkey and the report.
// Never patch, reparent, activate or take ownership of the BPP objects.
internal sealed class BppDock
{
    private const string Builds = "BPP_DockButton_TenWinBuilds_CollectionPanel_FightMenu";
    private const string Collection = "BPP_DockButton_CollectionPanel_FightMenu";
    private readonly Vector3[] corners = new Vector3[4];
    private RectTransform builds, collection, anchor;
    private Canvas source;
    private int scene = -1;
    private float nextSearch;
    private bool unavailable;

    private void Locate(float now)
    {
        int active = SceneManager.GetActiveScene().handle;
        if (active != scene)
        {
            scene = active;
            builds = collection = anchor = null;
            source = null;
            nextSearch = 0;
        }
        if (builds != null && collection != null) return;
        if (now < nextSearch) return;
        // At most one global search pass every 6 s when no in-run dock exists.
        // Once one button is found, check only its siblings (even if hidden).
        if (builds == null && collection == null)
        {
            nextSearch = now + 6;
            var go = GameObject.Find(Builds) ?? GameObject.Find(Collection);
            if (go == null) return;
            if (go.name == Builds) builds = go.transform as RectTransform;
            else collection = go.transform as RectTransform;
        }
        var known = builds != null ? builds : collection;
        if (known == null || known.parent == null) return;
        nextSearch = now + 2;
        if (builds == null) builds = known.parent.Find(Builds) as RectTransform;
        if (collection == null) collection = known.parent.Find(Collection) as RectTransform;
    }

    internal bool Slot(float now, float scale, int width, int height, out Vector2 position, out float size)
    {
        position = Vector2.zero;
        size = 0;
        if (unavailable) return false;
        try
        {
            Locate(now);
            var next = builds != null && builds.gameObject.activeInHierarchy ? builds : collection;
            if (next == null || !next.gameObject.activeInHierarchy) return false;
            if (next != anchor || source == null)
            {
                anchor = next;
                source = anchor.GetComponentInParent<Canvas>();
            }
            if (source == null || !source.isActiveAndEnabled) return false;
            var root = source.rootCanvas;
            if (root == null || !root.isActiveAndEnabled) return false;
            Camera camera = null;
            if (root.renderMode != RenderMode.ScreenSpaceOverlay)
            {
                camera = root.worldCamera;
                if (camera == null) return false;
            }
            anchor.GetWorldCorners(corners);
            var a = RectTransformUtility.WorldToScreenPoint(camera, corners[0]);
            var b = RectTransformUtility.WorldToScreenPoint(camera, corners[2]);
            if (b.x - a.x <= 8 || b.y - a.y <= 8) return false;
            size = Mathf.Clamp((b.y-a.y)/scale*.82f,36,78);
            float x = a.x/scale - 8 - Mathf.Max(size,(b.x-a.x)/scale*.5f + size*.5f);
            float y = ((a.y+b.y)*.5f-height)/scale + size*.5f;
            position = new Vector2(x,y);
            return x >= 1 && x+size <= width/scale && y <= 0 && y-size >= -height/scale;
        }
        catch (System.Exception ex)
        {
            // An incompatible host must not disable the shortcut or end an active simulation.
            unavailable = true;
            Debug.LogWarning("Coach: in-game dock unavailable, use the configured shortcut. " + ex.GetType().Name);
            return false;
        }
    }
}
