using System;
using UnityEngine;
using UnityEngine.UI;
using UnityEngine.EventSystems;

// A retained UGUI surface: no OnGUI, texture generation, menu patch, or per-frame layout.
internal sealed class CoachFace : MaskableGraphic, IPointerClickHandler,
    IPointerEnterHandler, IPointerExitHandler, IPointerDownHandler, IPointerUpHandler, IDragHandler
{
    internal Color32 Edge, Hover;
    internal float Radius;
    internal bool Blades, Medallion;
    internal Action Click;
    internal Action<bool> Inspect;
    internal Action<Vector2> Drag;
    internal Action Release, DoubleClick;
    private bool over, down;

    public void OnPointerClick(PointerEventData e)
    {
        if(e.button!=PointerEventData.InputButton.Left || e.dragging) return;
        if(e.clickCount==2 && DoubleClick!=null) DoubleClick();
        else Click?.Invoke();
    }
    public void OnDrag(PointerEventData e)
    {
        if (Drag != null && e.button == PointerEventData.InputButton.Left) Drag(e.delta);
    }
    public void OnPointerEnter(PointerEventData e) { over = true; if (Click != null) SetVerticesDirty(); Inspect?.Invoke(true); }
    public void OnPointerExit(PointerEventData e) { over = down = false; if (Click != null) SetVerticesDirty(); Inspect?.Invoke(false); }
    public void OnPointerDown(PointerEventData e) { down = true; if (Click != null) SetVerticesDirty(); }
    public void OnPointerUp(PointerEventData e) { down = false; if (Click != null) SetVerticesDirty(); if(e.dragging) Release?.Invoke(); }
    protected override void OnDisable() { over = down = false; base.OnDisable(); }

    private static void Box(VertexHelper v, Rect r, Color32 fill, float radius)
    {
        float rad = Mathf.Min(radius, Mathf.Min(r.width, r.height) * .5f);
        int start = v.currentVertCount;
        v.AddVert(r.center, fill, Vector2.zero);
        for (int i = 0; i < 20; ++i)
        {
            int corner = i / 5;
            float a = (corner + i % 5 * .25f) * Mathf.PI * .5f;
            float x = corner == 0 || corner == 3 ? r.xMax - rad : r.xMin + rad;
            float y = corner < 2 ? r.yMax - rad : r.yMin + rad;
            v.AddVert(new Vector3(x + Mathf.Cos(a)*rad, y + Mathf.Sin(a)*rad), fill, Vector2.zero);
        }
        for (int i = 0; i < 20; ++i) v.AddTriangle(start, start+1+(i+1)%20, start+1+i);
    }
    private static void Blade(VertexHelper v, Rect r, Color32 c, float side, float a, float b, float u, float w, bool tip)
    {
        // Crossed swords constructed in local blade coordinates.
        float scale = Mathf.Min(r.width, r.height) * .0147314f;
        int start = v.currentVertCount;
        for (int i = 0; i < 4; ++i)
        {
            float x = i < 2 ? a : b;
            float y = i == 0 || i == 3 ? -u : u;
            if (tip && i >= 2) y = 0;
            if (!tip && i >= 2) y = i == 2 ? w : -w;
            v.AddVert(new Vector3(r.center.x + side*(x-y)*scale, r.center.y+(x+y)*scale), c, Vector2.zero);
        }
        v.AddTriangle(start, start+1, start+2);
        if (!tip) v.AddTriangle(start, start+2, start+3);
    }
    // Small brass rim in the same silhouette as the round BPP dock controls.
    // Everything shares the UI atlas, including the two points at 3 and 9 o'clock.
    private static void Disc(VertexHelper v, Rect r, float size, Color32 top, Color32 bottom)
    {
        var origin = r.center;
        float radius = r.width * .5f * size;
        int n = v.currentVertCount;
        v.AddVert(origin, Color.Lerp(top,bottom,.5f), Vector2.zero);
        for(int i=0;i<60;++i)
        {
            float a = i * Mathf.PI / 30;
            float y = Mathf.Sin(a);
            var corner = new Vector3(origin.x + radius*Mathf.Cos(a), origin.y+radius*y);
            v.AddVert(corner,Color.Lerp(bottom,top,.5f+.5f*y),Vector2.zero);
        }
        for(int i=0;i<60;++i) v.AddTriangle(n,n+1+(i+1)%60,n+1+i);
    }
    protected override void OnPopulateMesh(VertexHelper v)
    {
        v.Clear();
        var r = rectTransform.rect;
        if(Medallion)
        {
            Disc(v,r,1f,new Color32(89,52,16,255),new Color32(47,22,10,255));
            Disc(v,r,.962f,PveHud.Light,new Color32(130,78,17,255));
            Disc(v,r,.935f,new Color32(186,119,32,255),new Color32(255,225,100,255));
            Disc(v,r,.898f,new Color32(15,7,4,255),new Color32(59,34,14,255));
            Disc(v,r,.833f,over ? PveHud.Gold : new Color32(99,61,24,255),new Color32(50,28,17,255));
            Disc(v,r,.808f,over && !down ? new Color32(99,54,17,255) : new Color32(44,22,13,255),
                new Color32(19,8,5,255));
            for(int s=-1;s<=1;s+=2)
            {
                int n=v.currentVertCount;
                v.AddVert(new Vector3(r.center.x+s*23,r.center.y+2),PveHud.Gold,Vector2.zero);
                v.AddVert(new Vector3(r.center.x+s*29,r.center.y),PveHud.Light,Vector2.zero);
                v.AddVert(new Vector3(r.center.x+s*23,r.center.y-2),PveHud.Gold,Vector2.zero);
                v.AddTriangle(n,n+1,n+2);
            }
            return;
        }
        if (Blades)
        {
            for (int i=0; i<2; ++i)
            {
                float s = i == 0 ? -1 : 1;
                var c = i == 0 ? PveHud.Gold : PveHud.Light;
                Blade(v,r,c,s,-24,-12,2,2,false);
                Blade(v,r,c,s,-26,-22,3,3,false);
                Blade(v,r,c,s,-15,-12,8,8,false);
                Blade(v,r,c,s,-10,18,3,3,false);
                Blade(v,r,c,s,18,27,3,0,true);
            }
            return;
        }
        Color32 face = color;
        bool highlight = Click != null && raycastTarget && over;
        if (highlight) face = Color.Lerp(face, Hover, down ? .45f : 1f);
        if (Edge.a != 0)
        {
            Box(v, r, highlight ? PveHud.Light : Edge, Radius);
            float inset = Radius > 10 ? 1.6f : 1f;
            r.xMin += inset; r.xMax -= inset; r.yMin += inset; r.yMax -= inset;
        }
        if (r.width > 0 && r.height > 0 && face.a > 0) Box(v,r,face,Mathf.Max(0,Radius-1));
    }
}

internal sealed partial class PveHud
{
    internal static readonly Color32 Gold = C(0xE2B770), Light = C(0xFFD58E);
    private static readonly Color32 Panel = C(0x151516), Base = C(0x0F1012),
        Raised = C(0x252321), Button = C(0x232426), Selected = C(0x393229),
        Line = C(0x494847), Border = C(0x8B7047), Body = C(0xF6F4EE),
        Quiet = C(0xBCC0C4), Soft = C(0xDADBD9), Green = C(0x8EE1BA),
        Orange = C(0xFFC089), Red = C(0xFF9487), Blue = C(0xA3CFEF);
    private static Color32 C(int x) { return new Color32((byte)(x>>16),(byte)(x>>8),(byte)x,255); }
    private const int W = 368, H = 256;
    private readonly RectTransform root;
    private readonly Canvas canvas;
    private readonly Action toggle, refresh;
    private readonly Action<int> select, adjustTarget;
    private readonly string shortcut;
    private readonly CoachFace dock;
    private readonly BppDock dockAdapter = new BppDock();
    private int width,height;
    private RectTransform window;
    private Transform header;
    private CanvasGroup fade;
    private Font font;
    private bool moved;
    private float started;
    private Vector2 position;
    private GameObject content, empty;
    private Text title, sizeHint, nameHeading, hpHeading, leftHeading, rightHeading;
    private CoachFace targetMinus, targetReset, targetPlus;
    private Text targetLabel, targetDown, targetUp, detailText;
    private CoachFace details;
    private CoachFace graphToggle, graphFrame;
    private DamageChart graph;
    private Text graphButton, graphTime, graphHigh, graphTarget;
    private readonly Text[] graphValues=new Text[3];
    private RectTransform statsStrip, originalStrip;
    private readonly Text[] paceLines=new Text[3], originalLines=new Text[3];
    private readonly Text[] graphTicks=new Text[DamageChart.MaxTicks];
    private static readonly string[] shortNames={"原位","换位","换阵"};
    private static readonly string[] planNames={"原位","仅换位","仓库换阵"};
    private bool graphHidden=true;
    private bool expanded;
    private int percent;
    private PveView lastView;
    private readonly Action<int> savePercent, saveLimit;
    private CoachFace tierButton, tierOverlay, tierPanel;
    private Text tierLabel;
    private readonly CoachFace[] tierOptions=new CoachFace[PveView.Limits.Length];
    private readonly Text[] tierNames=new Text[PveView.Limits.Length];
    private RectTransform reader, navigation;
    private Text pageNumber;
    private CoachFace previous, next;
    private readonly BoardPages pages = new BoardPages();
    private readonly Text[] boardLines = new Text[BoardPages.Capacity];
    private Text day, advice, actionLabel, hint, emptyTitle, emptyDesc;
    private CoachFace action;
    private readonly CoachFace[] faces = new CoachFace[3], markers = new CoachFace[3];
    private readonly Text[] indices = new Text[3], names = new Text[3], hp = new Text[3],
        current = new Text[3], recommended = new Text[3];
    private Action checkUpdate, installUpdate, toggleNotify;
    private CoachFace updateTab, updateAction, notification;
    private CoachFace progressTrack, progressFill;
    private float updateProgress = -1f;
    private GameObject updatePage, dockDot, tabDot;
    private Text tabLabel, updateStatus, updateLabel, notificationLabel;
    private string statusText="", actionText="检查更新";
    private bool canInstall, updating, notify, hasNew;
    private static RectTransform Node(Transform parent, string name, float x, float y, float w, float h)
    {
        var t=(RectTransform)new GameObject(name,typeof(RectTransform)).transform;
        if (parent != null) t.SetParent(parent,false);
        t.anchorMin = t.anchorMax = t.pivot = new Vector2(0,1);
        t.anchoredPosition = new Vector2(x,-y);
        t.sizeDelta = new Vector2(w,h);
        return t;
    }
    private static CoachFace Face(Transform parent, string name, float x, float y, float w, float h,
        Color32 fill, Color32 edge, float radius, Action click = null)
    {
        var f = Node(parent,name,x,y,w,h).gameObject.AddComponent<CoachFace>();
        f.color = fill; f.Edge = edge; f.Radius = radius; f.Click = click;
        f.Hover = Selected; f.raycastTarget = click != null;
        return f;
    }
    private static void Icon(Transform t, float x, float y, float size)
    {
        var f=Face(t,"Blades",x,y,size,size,Light,default(Color32),0);
        f.Blades=true;
    }
    private Text Label(Transform p, string value, float x, float y, float w, float h,
        int size, Color32 fg, TextAnchor align=TextAnchor.MiddleLeft, bool bold=false, bool multi=false)
    {
        var t=Node(p,value.Length == 0 ? "Value" : value,x,y,w,h).gameObject.AddComponent<Text>();
        t.font=font; t.fontSize=size; t.color=fg; t.raycastTarget=false;
        t.fontStyle=bold?FontStyle.Bold:FontStyle.Normal; t.alignment=align;
        t.supportRichText=false; t.horizontalOverflow=HorizontalWrapMode.Wrap;
        t.verticalOverflow=VerticalWrapMode.Truncate;
        t.resizeTextMinSize=Math.Min(size,multi ? 12 : 13); t.resizeTextMaxSize=size;
        t.resizeTextForBestFit=true; t.text=value;
        return t;
    }

    internal PveHud(Action toggle, Action refresh, Action<int> select, string shortcut, int percent,
                    Action<int> savePercent, Action<int> adjustTarget = null, Action<int> saveLimit = null)
    {
        this.percent=ReportSize.Normalize(percent);
        this.savePercent=savePercent;
        this.adjustTarget=adjustTarget;
        this.saveLimit=saveLimit;
        this.shortcut=shortcut;
        this.toggle=toggle; this.refresh=refresh; this.select=select;
        root = Node(null,"Coach • PvE",0,0,W,H);
        UnityEngine.Object.DontDestroyOnLoad(root.gameObject);
        canvas=root.gameObject.AddComponent<Canvas>();
        canvas.renderMode=RenderMode.ScreenSpaceOverlay;
        canvas.sortingOrder=28;
        root.gameObject.AddComponent<GraphicRaycaster>();
        dock=Face(root,"CoachPveDock",0,0,52,52,Button,Border,10,toggle);
        dock.Medallion=true;
        Icon(dock.transform,8,8,36);
        dock.gameObject.SetActive(false);
        Resize();
    }

    private CoachFace HeaderControl(Transform parent,string label,int left,int span,Action click)
    {
        var btn=Face(parent,label,left,5,span,28,Button,Line,7,click);
        btn.Hover=Selected;
        return btn;
    }

    // Keep short, variable-width values inside their own column. Unity fits
    // to the rectangle, including the smaller text size needed at fractional DPI.
    private static void FitLine(Text label,string value,int minimum=11)
    {
        label.resizeTextMinSize=Math.Min(label.fontSize,minimum);
        label.resizeTextMaxSize=label.fontSize;
        label.text=value;
    }

    private static void EnableButton(CoachFace button, Text label, bool enabled, Color32 ink)
    {
        if(button.raycastTarget!=enabled)
        {
            button.raycastTarget=enabled;
            button.SetVerticesDirty();
        }
        label.color=enabled?ink:C(0x959796);
    }

    // Lifetime matches the plugin, not the current game or page. Keep the entire
    // hierarchy inactive until a real opening, including the early-hotkey case.
    private int stage;
    private PveView pendingOpen;
    internal bool Prepared { get { return stage>=37; } }
    internal int Stage { get { return stage; } }

    internal void PrepareStep()
    {
        switch(stage)
        {
            case 0:
                font=Font.CreateDynamicFontFromOSFont(new[]{"Microsoft YaHei UI","Microsoft YaHei","DengXian","Arial"},20);
                break;
            case 1: BuildHeader(); break;
            case 2: BuildControls(); break;
            case 3: BuildMessage(); break;
            case 4: BuildHeading(); break;
            case 5: case 6: case 7: BuildRow(stage-5); break;
            case 8: BuildFooter(); break;
            case 9:
                BuildReader();
                reader.gameObject.SetActive(false);
                break;
            case 10:
                originalStrip=BuildStats("原位对比",originalLines);
                statsStrip=BuildStats("选中战绩",paceLines);
                font.RequestCharactersInTexture("对局分析",18,FontStyle.Bold);
                break;
            case 11: font.RequestCharactersInTexture("正在读取牌面…",16,FontStyle.Bold); break;
            case 12:
                font.RequestCharactersInTexture("拖边缩放 · 双击复位",12,FontStyle.Normal);
                break;
            case 13: BuildUpdateTab(); break;
            case 14: BuildUpdatePage(); break;
            case 15: BuildGraph(); break;
            case 16: BuildGraphScale(); break;
            case 17: BuildTierMenu(); break;
            case 18: for(int i=0;i<3;i++) BuildTierOption(i); break;
            case 19: for(int i=3;i<tierOptions.Length;i++) BuildTierOption(i); break;
            case 20: BuildComparison(); break;
            case 21: case 22: case 23: case 24: case 25: case 26:
                BuildCells(stage-21); break;
            case 27: case 28: case 29: case 30: case 31: case 32: case 33: case 34: case 35:
                BuildShop(stage-27); break;
            case 36: BuildEdges(); break;
            default: return;
        }
        ++stage;
        if(!Prepared) return;
        if(pendingOpen==null)
        {
            // Initialize layout and opening labels without activating the canvas.
            // No selection, snapshot or worker is involved.
            Paint(new PveView());
            lastView=null;
            return;
        }
        var v=pendingOpen;
        pendingOpen=null;
        Open(v);
    }

    private void BuildHeader()
    {
        var backdrop=Face(root,"对局分析",0,0,W,H,Panel,Border,12);
        backdrop.raycastTarget=true;
        window=backdrop.rectTransform;
        window.gameObject.SetActive(false);
        fade=window.gameObject.AddComponent<CanvasGroup>();
        var bar=Face(window,"拖动标题移动，双击复位",2,2,W-4,38,Raised,default(Color32),10);
        bar.raycastTarget=true; bar.Drag=Move;
        bar.Release=SnapWindow;
        bar.Inspect=ShowSizeHint;
        bar.DoubleClick=ResetFrame;
        Icon(bar.transform,8,7,24);
        title=Label(bar.transform,"对局分析",36,0,73,38,17,Body,TextAnchor.MiddleLeft,true);
        day=Label(bar.transform,"",112,0,44,38,13,Quiet);
        header=bar.transform;
    }
    private void BuildControls()
    {
        toolsBar=Node(header,"窗口控制",0,0,W,38);
        sizeHint=Label(toolsBar,"拖边缩放 · 双击复位",155,1,106,36,12,Quiet,TextAnchor.MiddleCenter);
        sizeHint.resizeTextMinSize=11;
        ShowSizeHint(false);
        var close=HeaderControl(toolsBar,"收起",326,30,toggle);
        Label(close.transform,"×",0,-1,30,28,20,Body,TextAnchor.MiddleCenter);
        headerLine=Face(window,"Gold rule",10,40,W-20,1,Border,default(Color32),0).rectTransform;
    }
    private void BuildMessage()
    {
        empty=Node(window,"提示",0,42,W,92).gameObject;
        emptyTitle=Label(empty.transform,"",16,7,336,26,16,Body,TextAnchor.MiddleLeft,true);
        emptyDesc=Label(empty.transform,"",16,36,336,55,14,Soft,TextAnchor.UpperLeft,false,true);
    }
    internal void BindUpdates(Action check, Action install, Action toggleNotify)
    {
        checkUpdate=check;
        installUpdate=install;
        this.toggleNotify=toggleNotify;
        if(updateTab!=null) updateTab.gameObject.SetActive(check!=null);
    }

    // The controller may publish state before the HUD has finished warming up.
    // Updating these labels must never switch pages or open the window.
    internal void ShowUpdates(string status, string actionText, bool canInstall, bool busy, bool notify, bool hasNew,
                              float progress = -1f)
    {
        statusText=status;
        this.actionText=actionText;
        this.canInstall=canInstall;
        updating=busy;
        this.notify=notify;
        this.hasNew=hasNew;
        updateProgress=progress;
        if(updatePage!=null) PaintUpdates();
    }

    private void BuildUpdateTab()
    {
        updateTab=HeaderControl(toolsBar,"插件更新",268,50,ToggleUpdatePage);
        tabLabel=Label(updateTab.transform,"更新",0,0,50,28,14,Soft,TextAnchor.MiddleCenter);
        updateTab.gameObject.SetActive(checkUpdate!=null);
        tabDot=Face(updateTab.transform,"有新版本",42,-2,9,9,Light,Base,5).gameObject;
        dockDot=Face(dock.transform,"有新版本",39,2,11,11,Light,Base,6).gameObject;
        tabDot.SetActive(false);
        dockDot.SetActive(false);
    }

    private void BuildUpdatePage()
    {
        var p=Node(window,"版本管理",0,42,W,170);
        updatePage=p.gameObject;
        updatePage.SetActive(false);
        Label(p,"BazaarCoach  v"+RuntimePaths.Version,16,10,186,30,16,Body,TextAnchor.MiddleLeft,true);
        notification=Face(p,"启动检查",214,10,138,30,Button,Line,7,delegate{toggleNotify?.Invoke();});
        notificationLabel=Label(notification.transform,"",0,0,138,30,14,Soft,TextAnchor.MiddleCenter);
        updateStatus=Label(p,"",16,44,336,46,15,Soft,TextAnchor.MiddleLeft,false,true);
        progressTrack=Face(p,"下载进度",16,92,336,7,Base,Line,4);
        progressFill=Face(progressTrack.transform,"已下载",1,1,0,5,Light,default(Color32),3);
        updateAction=Face(p,"检查或下载",16,108,336,34,Button,Gold,8,delegate{
            if(!updating) (canInstall?installUpdate:checkUpdate)?.Invoke();
        });
        updateLabel=Label(updateAction.transform,"",0,0,336,34,16,Body,TextAnchor.MiddleCenter,true);
        PaintUpdates();
    }

    private void PaintUpdates()
    {
        dockDot.SetActive(hasNew);
        tabDot.SetActive(hasNew && !updatePage.activeSelf);
        notificationLabel.text=notify?"启动检查  ·  开":"启动检查  ·  关";
        notificationLabel.color=notify?Green:Soft;
        notification.color=notify?Selected:Button;
        updateStatus.text=statusText;
        updateStatus.color=hasNew?Light:Soft;
        progressTrack.gameObject.SetActive(updateProgress>=0);
        if(updateProgress>=0)
            progressFill.rectTransform.sizeDelta=new Vector2(334*updateProgress,5);
        FitLine(updateLabel,actionText);
        updateLabel.color=updating?Soft:Light;
        updateAction.raycastTarget=!updating;
        updateAction.Hover=C(0x524126);
        updateAction.Edge=updating?Line:Border;
        updateAction.color=updating?Button:Selected;
        // Reserve the second status line and progress space only when used.
        bool status=!string.IsNullOrEmpty(statusText);
        updateStatus.gameObject.SetActive(status);
        int y=updateProgress>=0?108:!status?51:statusText.Contains("\n")?95:77;
        updateStatus.rectTransform.sizeDelta=new Vector2(336,y==77?32:46);
        updateAction.rectTransform.anchoredPosition=new Vector2(16,-y);
        int height=42+y+34+14;
        if(updatePage.activeSelf && (window.sizeDelta.x!=W || window.sizeDelta.y!=height))
        {
            window.sizeDelta=new Vector2(W,height);
            Place();
        }
    }

    private void ToggleUpdatePage()
    {
        if(lastView==null) return;
        if(updatePage.activeSelf)
        {
            updatePage.SetActive(false);
            Paint(lastView);
            return;
        }
        content.SetActive(false);
        ClearPortraits();
        shopTab.gameObject.SetActive(false);
        chartToggle.gameObject.SetActive(false);
        empty.SetActive(false);
        tierButton.gameObject.SetActive(false);
        tierOverlay.gameObject.SetActive(false);
        hint.gameObject.SetActive(false);
        action.gameObject.SetActive(false);
        title.text="插件更新";
        day.text="";
        tabLabel.text="返回";
        updatePage.SetActive(true);
        PaintUpdates();
    }
    private void BuildHeading()
    {
        content=Node(window,"战报",0,0,W,H).gameObject;
        regular=Node(content.transform,"持有阵容",0,0,W,H);
        var p=regular;
        nameHeading=Label(p,"野怪",29,42,110,28,13,Soft,TextAnchor.MiddleCenter);
        targetMinus=Face(p,"降低靶血",10,45,28,26,Button,Line,6,delegate {adjustTarget?.Invoke(-1);});
        targetReset=Face(p,"恢复同日估血",41,45,81,26,Button,Line,6,delegate {adjustTarget?.Invoke(0);});
        targetPlus=Face(p,"提高靶血",125,45,28,26,Button,Line,6,delegate {adjustTarget?.Invoke(1);});
        targetDown=Label(targetMinus.transform,"−",0,0,28,26,17,Soft,TextAnchor.MiddleCenter);
        targetLabel=Label(targetReset.transform,"",1,0,79,26,13,Gold,TextAnchor.MiddleCenter);
        targetUp=Label(targetPlus.transform,"+",0,0,28,26,17,Soft,TextAnchor.MiddleCenter);
        hpHeading=Label(p,"开战生命",140,42,56,28,13,Soft,TextAnchor.MiddleRight);
        leftHeading=Label(p,"原位胜率",206,42,67,28,13,Soft,TextAnchor.MiddleRight);
        rightHeading=Label(p,"方案胜率",282,42,68,28,13,Soft,TextAnchor.MiddleRight);
    }
    private void BuildRow(int i)
    {
        var p=regular;
        int index=i;
        var f=faces[i]=Face(p,"对手 "+(i+1),10,0,348,34,Button,default(Color32),6,delegate {select(index);});
        f.Hover=C(0x323234);
        var t=f.transform;
        markers[i]=Face(t,"选中",0,4,3,26,Gold,default(Color32),1);
        indices[i]=Label(t,(i+1).ToString(),6,0,18,34,14,Quiet,TextAnchor.MiddleCenter);
        names[i]=Label(t,"",27,0,113,34,16,Body);
        hp[i]=Label(t,"",144,0,42,34,15,Soft,TextAnchor.MiddleRight);
        current[i]=Label(t,"",196,0,67,34,16,Body,TextAnchor.MiddleRight);
        recommended[i]=Label(t,"",272,0,68,34,16,Green,TextAnchor.MiddleRight,true);
        BuildPortrait(index);
    }
    private RectTransform BuildStats(string title,Text[] fields)
    {
        var strip=Node(regular,title,10,0,348,22);
        fields[0]=Label(strip,"",10,0,108,22,13,Soft);
        fields[1]=Label(strip,"",120,0,132,22,13,Soft,TextAnchor.MiddleCenter);
        fields[2]=Label(strip,"",254,0,84,22,13,Soft,TextAnchor.MiddleRight);
        return strip;
    }
    private void BuildFooter()
    {
        var p=regular;
        advice=Label(p,"",15,182,276,26,14,Body);
        details=Face(p,"切换详情",121,0,103,32,Button,Line,6,delegate{
            if(lastView==null) return;
            expanded=!expanded;
            Paint(lastView);
        });
        detailText=Label(details.transform,"详情",0,0,103,32,14,Soft,TextAnchor.MiddleCenter);
        hint=Label(window,"",118,0,109,34,13,Soft,TextAnchor.MiddleCenter,false,true);
        hint.resizeTextMinSize=11;
        action=Face(window,"按需模拟",230,0,128,32,Selected,Border,6,refresh);
        action.Hover=C(0x55452D);
        actionLabel=Label(action.transform,"",0,0,128,32,15,Body,TextAnchor.MiddleCenter,true);
    }

    // A popover keeps the compact report's footprint unchanged. Build it
    // last, across three warm-up steps, so it sits above the graph and rows.
    private void BuildTierMenu()
    {
        tierButton=Face(window,"模拟档位",10,0,105,32,Button,Line,6,delegate {
            if(lastView==null || lastView.Busy || lastView.Adjusting || !lastView.IsPage) return;
            tierOverlay.gameObject.SetActive(true);
        });
        tierLabel=Label(tierButton.transform,"",0,0,105,32,14,Body,TextAnchor.MiddleCenter);
        tierOverlay=Face(window,"关闭档位选择",0,0,W,H,new Color32(0,0,0,62),default(Color32),12,
            delegate {tierOverlay.gameObject.SetActive(false);});
        tierOverlay.Hover=new Color32(0,0,0,62);
        tierOverlay.gameObject.SetActive(false);
        tierPanel=Face(tierOverlay.transform,"选择模拟档位",10,0,189,174,Panel,Border,9);
        Label(tierPanel.transform,"模拟档位",13,3,77,25,13,Gold);
        Label(tierPanel.transform,"候选上限",92,3,83,25,13,Soft,TextAnchor.MiddleRight);
    }

    private void BuildTierOption(int i)
    {
        var option=tierOptions[i]=Face(tierPanel.transform,"档位 "+PveView.Limits[i],6,28+28*i,
            177,26,Button,Line,6,delegate {
                tierOverlay.gameObject.SetActive(false);
                if(lastView==null || lastView.Busy || lastView.Adjusting || !lastView.IsPage) return;
                int next=PveView.Limits[i];
                if(lastView.Limit==next) return;
                lastView.Limit=next;
                saveLimit?.Invoke(next);
                Paint(lastView);
            });
        tierNames[i]=Label(option.transform,"",8,0,79,26,14,Body,TextAnchor.MiddleLeft,true);
        Label(option.transform,PveView.Limits[i]+" 套",84,0,84,26,14,Body,TextAnchor.MiddleRight);
    }

    private void PaintTier(PveView v, int footer)
    {
        tierButton.gameObject.SetActive(v.IsPage);
        if(!v.IsPage || v.Busy || v.Adjusting) tierOverlay.gameObject.SetActive(false);
        if(!v.IsPage) return;
        tierButton.raycastTarget=!v.Busy && !v.Adjusting;
        tierButton.rectTransform.anchoredPosition=new Vector2(10,-footer);
        tierOverlay.rectTransform.sizeDelta=window.sizeDelta;
        tierPanel.rectTransform.anchoredPosition=new Vector2(10,-Math.Max(2,footer-180));
        tierPanel.rectTransform.localScale=Vector3.one*Mathf.Min(1f,(window.sizeDelta.y-4)/174f);
        for(int i=0;i<tierOptions.Length;i++)
        {
            bool active=PveView.Limits[i]==v.Limit;
            tierOptions[i].color=active?Selected:Button;
            tierNames[i].text=(active?"◆  ":"     ")+PveView.TierNames[i];
            tierNames[i].color=active?Light:Soft;
            if(active) tierLabel.text=PveView.TierNames[i]+" "+v.Limit+"  ▲";
        }
        tierLabel.color=tierButton.raycastTarget?Body:Quiet;
    }

    private void BuildReader()
    {
        reader=Node(content.transform,"完整站位",16,0,336,144);
        for(int i=0;i<boardLines.Length;i++)
        {
            var line=boardLines[i]=Label(reader,"",0,i*22,336,22,15,Body);
            line.resizeTextForBestFit=false;
            line.horizontalOverflow=HorizontalWrapMode.Overflow;
            line.verticalOverflow=VerticalWrapMode.Overflow;
        }
        navigation=Node(reader,"翻页",0,112,336,30);
        previous=Face(navigation,"上一页",0,0,86,30,Button,Line,7,delegate { Turn(-1); });
        next=Face(navigation,"下一页",250,0,86,30,Button,Line,7,delegate { Turn(1); });
        Label(previous.transform,"上一页",0,0,86,30,14,Gold,TextAnchor.MiddleCenter);
        Label(next.transform,"下一页",0,0,86,30,14,Gold,TextAnchor.MiddleCenter);
        pageNumber=Label(navigation,"",88,0,160,30,14,Soft,TextAnchor.MiddleCenter);
    }

    private float Measure(string value)
    {
        var label=boardLines[0];
        var settings=label.GetGenerationSettings(Vector2.zero);
        float measured=label.cachedTextGeneratorForLayout.GetPreferredWidth(value,settings)/label.pixelsPerUnit;
        return measured>0 ? measured : value.Length*16;
    }

    private void Turn(int delta)
    {
        pages.Turn(delta);
        for(int i=0;i<boardLines.Length;i++) boardLines[i].text=pages.Line(i);
        navigation.gameObject.SetActive(pages.Count>1);
        previous.gameObject.SetActive(pages.Page>0);
        next.gameObject.SetActive(pages.Page+1<pages.Count);
        pageNumber.text=(pages.Page+1)+" / "+pages.Count;
    }

    private int ReadBoard(string value, int top)
    {
        reader.gameObject.SetActive(true);
        reader.SetAsLastSibling();
        reader.anchoredPosition=new Vector2(16,-top);
        pages.Set(value,canvas.scaleFactor,328,Measure);
        Turn(0);
        return pages.Rows*22+(pages.Count>1?34:0);
    }

    private void Resize()
    {
        width=Screen.width; height=Screen.height;
        // At 720p a default two-column report stays on its half of the screen
        // while the shortest buttons are still 19 px high. Place fits tall pages.
        canvas.scaleFactor=Mathf.Max(.8f,Mathf.Min(width/1920f,height/1080f));
        if (window != null && window.gameObject.activeSelf) Place();
    }
    private void Move(Vector2 delta)
    {
        pinnedRight=false;
        moved=true;
        position+=delta/canvas.scaleFactor;
        Place();
    }
    private void Place()
    {
        float vw=width/canvas.scaleFactor,vh=height/canvas.scaleFactor;
        float scale=ReportSize.Scale(percent,vw,vh,window.sizeDelta.x,window.sizeDelta.y);
        window.localScale=Vector3.one*scale;
        if(!moved) position=new Vector2(18,-36);
        if(pinnedRight) position.x=vw;
        position.x=ReportSize.X(position.x,vw,window.sizeDelta.x*scale);
        position.y=-ReportSize.Y(-position.y,vh,window.sizeDelta.y*scale);
        window.anchoredPosition=position;
        PlaceEdges();
    }
    private void Dock(float now)
    {
        Vector2 pos;
        float side;
        bool ok=dockAdapter.Slot(now,canvas.scaleFactor,width,height,out pos,out side);
        if(ok)
        {
            var t=dock.rectTransform;
            if((t.anchoredPosition-pos).sqrMagnitude>.16f) t.anchoredPosition=pos;
            if(Mathf.Abs(t.localScale.x-side/52)>.001f) t.localScale=Vector3.one*(side/52);
        }
        if(dock.gameObject.activeSelf!=ok) dock.gameObject.SetActive(ok);
    }
    internal void Tick(float now)
    {
        if(width!=Screen.width || height!=Screen.height) Resize();
        Dock(now);
    }
    internal bool Animate(float now)
    {
        if(pendingOpen!=null) return true;
        if(fade==null || !window.gameObject.activeSelf) return false;
        float p=Mathf.Clamp01((now-started)/.15f);
        fade.alpha=1-(1-p)*(1-p);
        return p<1;
    }
    internal void Open(PveView v)
    {
        if(!Prepared) { pendingOpen=v; return; }
        Resize();
        started=Time.unscaledTime; fade.alpha=0;
        Paint(v);
        window.gameObject.SetActive(true);
    }
    internal void Hide()
    {
        ClearPortraits();
        if(shownLayout!=null || ShopVisible) ReleaseBoard();
        pendingOpen=null;
        if(tierOverlay!=null) tierOverlay.gameObject.SetActive(false);
        if(updatePage!=null && updatePage.activeSelf) updatePage.SetActive(false);
        if(sizeHint!=null) ShowSizeHint(false);
        if(window!=null && window.gameObject.activeSelf) window.gameObject.SetActive(false);
    }
    internal void Park()
    {
        Hide();
        lastView=null;
        if(dock.gameObject.activeSelf) dock.gameObject.SetActive(false);
    }
    internal void Dispose()
    {
        ClearPortraits();
        ReleaseBoard();
        if(root!=null) UnityEngine.Object.Destroy(root.gameObject);
        if(font!=null) UnityEngine.Object.Destroy(font);
    }
    private static Color32 Tone(double rate)
    {
        return rate<0 ? Quiet : rate>=80 ? Green : rate>=50 ? Gold : Red;
    }
    private static string Trim(string value,int max)
    {
        if(value.Length<=max) return value;
        var starts=System.Globalization.StringInfo.ParseCombiningCharacters(value);
        return starts.Length>max?value.Substring(0,starts[max-1])+"…":value;
    }
    private static string Append(string value,string extra)
    {
        if(String.IsNullOrEmpty(extra)) return value;
        return String.IsNullOrEmpty(value)?extra:value+"\n"+extra;
    }

    // Only the selected row has a summary. Compare like-for-like columns
    // when the player asks to see the original and alternative together.
    private static void PaintStats(RectTransform strip,Text[] labels,int top,PveView.Row.BattleStats stats,string title)
    {
        strip.gameObject.SetActive(true);
        strip.anchoredPosition=new Vector2(10,-top);
        FitLine(labels[0],title+stats.Time);
        FitLine(labels[1],stats.Peak??"");
        FitLine(labels[2],stats.Experience??"");
    }

    // Wrap exceptionally long names above the statistics, never into the HP
    // column. Leave grapheme clusters intact, including surrogate pairs.
    private static int MonsterName(Text label,string name)
    {
        int lines=1;
        if(name.Length>8)
        {
            var starts=System.Globalization.StringInfo.ParseCombiningCharacters(name);
            lines=Math.Max(1,(starts.Length+7)/8);
            for(int i=lines-1;i>0;i--)
                name=name.Insert(starts[i*starts.Length/lines],"\n");
        }
        FitLine(label,name,13);
        return lines==1?36:lines*20+6;
    }

    private int PaintRow(int i,int y,PveView.Row r,bool formation,bool ready,bool active,bool busy)
    {
        var f=faces[i];
        var name=names[i];
        name.resizeTextForBestFit=!formation;
        name.horizontalOverflow=formation?HorizontalWrapMode.Overflow:HorizontalWrapMode.Wrap;
        name.verticalOverflow=formation?VerticalWrapMode.Overflow:VerticalWrapMode.Truncate;
        name.fontSize=formation?15:16;
        name.fontStyle=active?FontStyle.Bold:FontStyle.Normal;
        int head=formation?34:Math.Max(r.EncounterTemplate==null?36:PortraitRowHeight,MonsterName(name,r.Name));
        bool stats=active && !formation && ready && !lastView.Stale && r.Pace.Visible;
        bool original=active && !formation && ready && !lastView.Stale && expanded && r.OriginalPace.Visible;
        int height=head+(stats?24:0)+(original?22:0);
        f.rectTransform.anchoredPosition=new Vector2(10,-y);
        f.rectTransform.sizeDelta=new Vector2(348,height);
        bool number=!formation || (!graphHidden && r.Curve!=null);
        indices[i].gameObject.SetActive(number);
        name.rectTransform.anchoredPosition=new Vector2(number?27:12,0);
        name.rectTransform.sizeDelta=new Vector2(formation?(number?97:112):113,head);
        indices[i].rectTransform.sizeDelta=new Vector2(18,head);
        // A tall name must not give Unity enough height to wrap the digits.
        float valueTop=(24-head)*.5f;
        hp[i].rectTransform.anchoredPosition=new Vector2(formation?127:144,valueTop);
        hp[i].rectTransform.sizeDelta=new Vector2(formation?59:42,24);
        current[i].rectTransform.anchoredPosition=new Vector2(196,valueTop);
        current[i].rectTransform.sizeDelta=new Vector2(67,24);
        recommended[i].rectTransform.anchoredPosition=new Vector2(272,valueTop);
        recommended[i].rectTransform.sizeDelta=new Vector2(68,24);
        if(original) PaintStats(originalStrip,originalLines,y+head,r.OriginalPace,"原位  ");
        if(stats) PaintStats(statsStrip,paceLines,y+head+(original?22:0),r.Pace,
            original?"方案  ":r.Pace.HasWins?"平均击杀 ":"");
        markers[i].gameObject.SetActive(active);
        markers[i].color=lastView.Stale?Orange:Gold;
        markers[i].rectTransform.sizeDelta=new Vector2(3,height-8);
        f.color=active?Selected:i%2==0?Button:Panel;
        f.SetVerticesDirty();
        indices[i].color=active?Light:Quiet;
        name.color=Body;
        bool highlight=active && !lastView.Stale && !lastView.Adjusting && !lastView.TargetPending &&
                       (formation?r.Recommended:r.Better && !r.Checking && !r.AuditFailed);
        recommended[i].fontStyle=highlight?FontStyle.Bold:FontStyle.Normal;
        if(formation)
        {
            bool measured=ready && r.Damage>=0 && r.Samples>0;
            bool best=measured && r.Recommended && !lastView.Stale;
            name.text=(string.IsNullOrWhiteSpace(r.Name)?planNames[i]:r.Name)+(best?" · 荐":"");
            FitLine(hp[i],measured?(r.Audited?r.AuditWins+"/"+r.AuditTotal:r.Kills+"/"+r.Samples):"—");
            FitLine(current[i],measured?r.DamageLabel:"—");
            current[i].color=measured?Body:Quiet;
            FitLine(recommended[i],measured?(lastView.Projection && !lastView.HealthReplayed && r.Kills==0?"未达标":r.KillTime):"—");
            recommended[i].color=best?Green:measured && r.Kills==0?Orange:Soft;
        }
        else
        {
            FitLine(hp[i],r.Health>0?r.Health.ToString():busy?"…":"—");
            FitLine(current[i],r.Rate(false));
            current[i].color=Tone(r.ShownRate(false));
            FitLine(recommended[i],r.HasPlan?r.Rate(true):"—");
            recommended[i].color=r.Better?Tone(r.ShownRate(true)):r.HasPlan?Soft:Quiet;
            if((r.Checking || r.AuditFailed) && !lastView.Stale)
            {
                current[i].color=Soft;
                recommended[i].color=Blue;
                if(!r.HasPlan) recommended[i].text=r.AuditFailed?"待重试":r.VerifyDone<0?"待验证":"验证中";
            }
        }
        if(lastView.Stale) current[i].color=recommended[i].color=Quiet;
        return height+2;
    }

    private static string Outcome(PveView.Row row)
    {
        if(row.Win<0) return "";
        if(row.Audited)
        {
            int lost=row.AuditTotal-row.AuditWins-row.AuditDraws;
            return (row.Better?"图中方案 ":row.HasPlan?"对照 ":"原位 ")+row.AuditWins+" 胜 "+lost+" 负"+
                   (row.AuditDraws>0?" "+row.AuditDraws+" 平":"");
        }
        if(row.Samples<=0 || row.Wins<0) return "";
        string original="原位 "+row.Wins+"/"+row.Samples+" 胜";
        return row.HasPlan && row.BestWins>=0
            ?original+"  ·  图中方案 "+row.BestWins+"/"+row.Samples+" 胜":original;
    }

    private static string Warning(PveView v)
    {
        var r=v.Current;
        string warning="";
        if(r.Explain)
        {
            // Structured flags determine whether to warn. A formation's reason
            // also contains a long list of measurements already in the table.
            warning=r.Reason;
            if(r.Reason.Length>12 && r.ReasonCode=="uncertain") warning="收益未确认";
            else if(r.Reason.Length>12 && r.ReasonCode=="unverified") warning="方案未核实";
            else if(v.IsFormation && r.ReasonCode=="risk")
            {
                if(warning.StartsWith("换阵失去",StringComparison.Ordinal))
                    warning=warning.Split('，')[0];
                else
                {
                    int start=warning.LastIndexOf(" · ",StringComparison.Ordinal);
                    if(start>=0) warning=warning.Substring(start+3);
                }
            }
        }
        if(!string.IsNullOrEmpty(r.Estimate)) warning=Append(warning,r.Estimate);
        if(v.ShowMessage && v.Message!=r.Estimate && v.Message!=warning)
        {
            var message=v.Message;
            const string separator="仅比较输出 · ";
            int at=v.IsFormation?message.IndexOf(separator,StringComparison.Ordinal):-1;
            if(at>=0) message=message.Substring(at+separator.Length);
            warning=Append(warning,message);
        }
        return warning;
    }

    private string Summary(PveView v,bool ready)
    {
        var r=v.Current;
        advice.color=Body;
        if(v.Status=="error") { advice.color=Orange; return "模拟失败"; }
        if(v.Stale) { advice.color=Orange; return "调整前战报 · 当前站位未测"; }
        if(!ready || v.Adjusting) return "";
        if(v.ChangedTier) { advice.color=Orange; return "当前战报仍为 "+v.ReportLimit+" 档"; }
        if(!v.IsFormation)
        {
            if(r.Win<0) { advice.color=Orange; return string.IsNullOrEmpty(r.Reason)?"未核实":Trim(r.Reason,21); }
            if(r.HasPlan && !r.Better && !r.Explain && !v.Checking && !r.AuditFailed)
                return "仅作对照";
            return "";
        }
        if(r.Damage<0 || r.Samples<=0) return r.Metric;
        if(r.Audited)
        {
            advice.color=r.AuditWins==r.AuditTotal?Green:Orange;
            return "验证 "+r.AuditWins+"/"+r.AuditTotal+" 达标";
        }
        return !v.Projection && !string.IsNullOrEmpty(r.Gain)?r.Gain:"";
    }

    private string ReportLines(PveView v,bool ready,bool visual,string result)
    {
        if(!ready) return v.Status=="error"?v.Message:"";
        var r=v.Current;
        // Text placement is only a recovery path for reports without a usable
        // board. A visible board already has per-slot captions if the art fails.
        string fallback=!visual && !string.IsNullOrEmpty(r.Board) &&
            (v.IsFormation?r.Damage>=0 && r.Samples>0:r.HasPlan)?r.Board:"";
        if(v.Stale || v.Adjusting) return fallback;
        string warning=Warning(v);
        if(expanded) warning=Append(result,warning);
        return Append(warning,fallback);
    }

    internal void Paint(PveView v)
    {
        if(!Prepared)
        {
            if(pendingOpen!=null) pendingOpen=v;
            return;
        }
        if(lastView!=v) {ClearPortraits(); expanded=false; tierOverlay.gameObject.SetActive(false);}
        lastView=v;
        if(updatePage.activeSelf) return;
        tabLabel.text="更新";
        tabDot.SetActive(hasNew);
        bool page=v.IsPage, formation=page && v.IsFormation;
        hint.gameObject.SetActive(formation && !v.Stale && (v.TargetPending || v.Projection));
        action.gameObject.SetActive(page || v.Status=="error");
        bool ready=v.Status=="ready" || (v.Status=="running" && v.Samples>0);
        content.SetActive(page); empty.SetActive(!page);
        BindPortraits(v);
        if(ShowShop(v,page && ready && formation)) return;
        title.text=formation?"站位优化":page?"野怪对战":"对局分析";
        day.text=v.Day>0?"第"+v.Day+"天":"";
        int footer=62;
        if(!page)
        {
            if(shownLayout!=null) ReleaseBoard();
            bool error=v.Status=="error";
            emptyTitle.text=error?"无法读取战报":v.Busy?"正在读取牌面…":"当前没有可模拟的牌面";
            emptyTitle.color=error?Orange:v.Busy?Blue:Body;
            emptyDesc.gameObject.SetActive(!v.Busy);
            emptyDesc.rectTransform.sizeDelta=new Vector2(336,error?55:22);
            if(v.Busy) footer=43;
            else if(error)
            {
                emptyDesc.text=Trim(v.Message,60);
                footer=139;
            }
            else emptyDesc.text="在选怪、商店或事件页按 "+shortcut+"。";
        }
        else
        {
            string result=ready && !formation && !v.Stale && !v.Busy?Outcome(v.Current):"";
            bool hasDetails=result.Length>0 || (ready && !formation && !v.Stale && !v.Busy && v.Current.OriginalPace.Visible);
            if(!hasDetails) expanded=false;
            bool adjustable=formation && v.TargetHp>0 && ready && v.HasCurve;
            nameHeading.gameObject.SetActive(!adjustable);
            if(formation) {nameHeading.text="站位方案"; nameHeading.color=Soft;}
            targetMinus.gameObject.SetActive(adjustable);
            targetReset.gameObject.SetActive(adjustable);
            targetPlus.gameObject.SetActive(adjustable);
            if(adjustable)
            {
                FitLine(targetLabel,(v.DisplayHp==v.AutoHp?"估血 ":"血线 ")+v.DisplayHp);
                targetLabel.color=v.Busy?Soft:v.DisplayHp==v.AutoHp?Gold:Light;
                EnableButton(targetMinus,targetDown,!v.Busy && v.DisplayHp>100,Body);
                EnableButton(targetPlus,targetUp,!v.Busy && v.DisplayHp<100000,Body);
                targetReset.raycastTarget=!v.Busy && v.DisplayHp!=v.AutoHp;
            }
            hpHeading.rectTransform.anchoredPosition=new Vector2(adjustable?156:140,adjustable?-44:-42);
            hpHeading.rectTransform.sizeDelta=new Vector2(adjustable?40:56,28);
            hpHeading.text=formation?(v.Projection && !v.HealthReplayed?"达标":"击杀"):"开战生命";
            leftHeading.text=formation?"伤害":v.Stale?"旧原位":"原位胜率";
            rightHeading.text=formation?"用时":v.Stale?"旧方案":"方案胜率";
            int y=adjustable?75:70;
            statsStrip.gameObject.SetActive(false);
            originalStrip.gameObject.SetActive(false);
            for(int i=0;i<3;++i)
            {
                var r=v.Rows[i];
                faces[i].gameObject.SetActive(r!=null);
                if(r==null) continue;
                y+=PaintRow(i,y,r,formation,ready && !v.Adjusting,v.Selected==i,v.Busy);
                if(adjustable && r.Curve!=null) indices[i].color=DamageChart.Ink[i];
            }
            y+=5;
            details.gameObject.SetActive(hasDetails);
            graphToggle.gameObject.SetActive(adjustable);
            graphToggle.rectTransform.anchoredPosition=new Vector2(294,-y);
            graphButton.text=graphHidden?"伤害图":"收起图";
            graphToggle.color=graphHidden?Button:Selected;
            graphButton.color=graphHidden?Body:Light;
            graphFrame.gameObject.SetActive(adjustable && !graphHidden);
            detailText.text=expanded?"收起":"详情";
            details.color=expanded?Selected:Button;
            detailText.color=expanded?Light:Body;
            advice.rectTransform.anchoredPosition=new Vector2(15,-y);
            advice.rectTransform.sizeDelta=new Vector2(adjustable?272:338,26);
            advice.text=Summary(v,ready);
            bool summary=!string.IsNullOrEmpty(advice.text);
            advice.gameObject.SetActive(summary);
            footer=summary || adjustable?y+30:y;
            bool visual=PaintComparison(v,ready,ref footer);
            string lines=ReportLines(v,ready,visual,result);
            if(adjustable && !graphHidden) footer=PaintGraph(v,footer);
            if(!String.IsNullOrEmpty(lines)) footer+=ReadBoard(lines,footer)+6;
            else if(reader!=null) reader.gameObject.SetActive(false);
            details.rectTransform.anchoredPosition=new Vector2(121,-footer);
        }
        window.sizeDelta=new Vector2(W,footer+42);
        PaintTier(v,footer);
        shopTab.rectTransform.anchoredPosition=new Vector2(121,-footer);
        hint.text=hint.gameObject.activeSelf?v.SampleLabel:"";
        hint.color=v.Busy || v.Checking?Blue:v.ChangedTier?Gold:Soft;
        hint.rectTransform.anchoredPosition=new Vector2(118,-footer+1);
        action.rectTransform.anchoredPosition=new Vector2(230,-footer);
        action.raycastTarget=!v.Adjusting && !v.Busy && !v.Checking;
        action.Edge=action.raycastTarget?Border:Line;
        action.color=action.raycastTarget?Selected:Button;
        actionLabel.color=action.raycastTarget?Light:v.Checking?Blue:Soft;
        actionLabel.text=v.Checking?(v.Current.VerifyDone<0?"等待验证":"验证 "+v.Current.VerifyDone+"/"+v.Current.VerifyTotal):v.Busy ? (v.Reviewing=="verify"?"验证中…":v.Reviewing=="seek"?"找阵中…":
            v.Samples>0 && !v.ChangedTier?"复测中…":page?"模拟中…":"读取中…") :
            v.Status=="error" ? "重试" : !page ? "关闭" :
            v.Status!="ready" ? (formation?"比较站位":"模拟胜率") : v.Stale ? "重新模拟" :
            v.ChangedTier ? "按此档模拟" :
            v.CanReview ? (v.Current.Review=="verify"?(v.Current.AuditFailed?"重试验证":v.Current.Audited?"再次验证":"验证此阵"):
                           formation?"找全达标方案":"找全胜阵容") :
            v.Projection ? "按新血量复测" :
            v.CanFold ? "收起战报" : "重新比较";
        Place();
    }
}
