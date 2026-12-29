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
        if (Click != null && over) face = Color.Lerp(face, Hover, down ? .45f : 1f);
        if (Edge.a != 0)
        {
            Box(v, r, over && Click != null ? PveHud.Light : Edge, Radius);
            float inset = Radius > 10 ? 1.6f : 1f;
            r.xMin += inset; r.xMax -= inset; r.yMin += inset; r.yMax -= inset;
        }
        if (r.width > 0 && r.height > 0 && face.a > 0) Box(v,r,face,Mathf.Max(0,Radius-1));
    }
}

internal sealed partial class PveHud
{
    internal static readonly Color32 Gold = C(0xDBA84C), Light = C(0xFFC759);
    private static readonly Color32 Panel = C(0x17120D), Base = C(0x0E0A07),
        Raised = C(0x291B11), Button = C(0x21170E), Selected = C(0x40331A),
        Line = C(0x594730), Border = C(0xB88A3D), Body = C(0xF5E3BA),
        Quiet = C(0xB0A187), Soft = C(0xC7B291), Green = C(0x9ECC8A),
        Orange = C(0xEB9E57), Red = C(0xE6664F), Blue = C(0x96C2E3);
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
    private Text title, nameHeading, hpHeading, leftHeading, rightHeading;
    private CoachFace targetMinus, targetReset, targetPlus;
    private Text targetLabel;
    private Text scaleText, minus, plus, detailText;
    private CoachFace details;
    private CoachFace graphToggle, graphFrame;
    private DamageChart graph;
    private Text graphButton, graphTime, graphHigh, graphTarget;
    private readonly Text[] graphValues=new Text[3];
    private readonly Text[] paceLines=new Text[3], originalLines=new Text[3];
    private readonly Text[] graphTicks=new Text[DamageChart.MaxTicks];
    private static readonly string[] shortNames={"原位","换位","换阵"};
    private static readonly string[] planNames={"原位","仅换位","仓库换阵"};
    private bool graphHidden;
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
    private readonly CoachFace[] faces = new CoachFace[3], bars = new CoachFace[3];
    private readonly Text[] indices = new Text[3], names = new Text[3], hp = new Text[3],
        current = new Text[3], recommended = new Text[3];
    private Action checkUpdate, installUpdate, toggleNotify;
    private CoachFace updateTab, updateAction, notification;
    private CoachFace progressTrack, progressFill;
    private float updateProgress = -1f;
    private GameObject updatePage, dockDot, tabDot;
    private Text tabLabel, updateStatus, updateLabel, notificationLabel;
    private string statusText="可手动检查是否有新版本。", actionText="检查更新";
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

    private void SetPercent(int request)
    {
        int nextPercent=ReportSize.Normalize(request);
        if(nextPercent==percent) return;
        percent=nextPercent;
        UpdateSizeLabel();
        Place();
        if(savePercent!=null) savePercent(percent);
    }

    private void UpdateSizeLabel()
    {
        scaleText.text=percent+"%";
        minus.color=percent==ReportSize.Min?Line:Soft;
        plus.color=percent==ReportSize.Max?Line:Soft;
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
                font=Font.CreateDynamicFontFromOSFont(new[]{"Microsoft YaHei UI","Microsoft YaHei","SimHei","Arial"},20);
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
            case 10: font.RequestCharactersInTexture("对局分析",18,FontStyle.Bold); break;
            case 11: font.RequestCharactersInTexture("正在读取牌面…",16,FontStyle.Bold); break;
            case 12:
                font.RequestCharactersInTexture("选野怪时比较胜率，其他选项页比较站位。",14,FontStyle.Normal);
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
        var bar=Face(window,"拖动",2,2,W-4,38,Raised,default(Color32),10);
        bar.raycastTarget=true; bar.Drag=Move;
        bar.Release=SnapWindow;
        bar.DoubleClick=ResetFrame;
        Icon(bar.transform,7,7,24);
        title=Label(bar.transform,"对局分析",34,0,72,38,17,Body,TextAnchor.MiddleLeft,true);
        day=Label(bar.transform,"",106,0,50,38,13,Gold,TextAnchor.MiddleCenter);
        header=bar.transform;
    }
    private void BuildControls()
    {
        toolsBar=Node(header,"窗口控制",0,0,W,38);
        var down=HeaderControl(toolsBar,"缩小",208,28,delegate{SetPercent(percent-ReportSize.Step);});
        var reset=HeaderControl(toolsBar,"恢复默认",239,50,delegate{SetPercent(ReportSize.Default);});
        var up=HeaderControl(toolsBar,"放大",292,28,delegate{SetPercent(percent+ReportSize.Step);});
        var close=HeaderControl(toolsBar,"收起",328,28,toggle);
        minus=Label(down.transform,"−",0,-1,28,28,20,Soft,TextAnchor.MiddleCenter);
        scaleText=Label(reset.transform,"",0,0,50,28,14,Light,TextAnchor.MiddleCenter,true);
        plus=Label(up.transform,"+",0,-1,28,28,20,Soft,TextAnchor.MiddleCenter);
        Label(close.transform,"×",0,-1,28,28,20,Body,TextAnchor.MiddleCenter);
        UpdateSizeLabel();
        headerLine=Face(window,"Gold rule",10,40,W-20,1,Border,default(Color32),0).rectTransform;
    }
    private void BuildMessage()
    {
        empty=Node(window,"提示",0,42,W,92).gameObject;
        emptyTitle=Label(empty.transform,"",15,4,338,26,16,Body,TextAnchor.MiddleLeft,true);
        emptyDesc=Label(empty.transform,"",15,31,338,59,14,Soft,TextAnchor.UpperLeft,false,true);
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
        updateTab=HeaderControl(header,"插件更新",158,46,ToggleUpdatePage);
        tabLabel=Label(updateTab.transform,"更新",0,0,46,28,14,Gold,TextAnchor.MiddleCenter);
        updateTab.gameObject.SetActive(checkUpdate!=null);
        tabDot=Face(updateTab.transform,"有新版本",38,-2,9,9,Light,Base,5).gameObject;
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
        notification=Face(p,"启动检查",202,10,150,30,Button,Line,7,delegate{toggleNotify?.Invoke();});
        notificationLabel=Label(notification.transform,"",0,0,150,30,14,Soft,TextAnchor.MiddleCenter);
        updateStatus=Label(p,"",16,44,336,46,15,Soft,TextAnchor.MiddleLeft,false,true);
        progressTrack=Face(p,"下载进度",16,92,336,7,Base,Line,4);
        progressFill=Face(progressTrack.transform,"已下载",1,1,0,5,Light,default(Color32),3);
        updateAction=Face(p,"检查或下载",16,108,336,34,Button,Gold,8,delegate{
            if(!updating) (canInstall?installUpdate:checkUpdate)?.Invoke();
        });
        updateLabel=Label(updateAction.transform,"",0,0,336,34,16,Body,TextAnchor.MiddleCenter,true);
        Label(p,"启动检查只提醒，点击下载后才更新。",16,143,336,27,13,Quiet,TextAnchor.MiddleCenter);
        PaintUpdates();
    }

    private void PaintUpdates()
    {
        dockDot.SetActive(hasNew);
        tabDot.SetActive(hasNew && !updatePage.activeSelf);
        notificationLabel.text=notify?"启动时检查更新 · 开":"启动时检查更新 · 关";
        notificationLabel.color=notify?Green:Soft;
        notification.color=notify?Selected:Button;
        updateStatus.text=statusText;
        updateStatus.color=hasNew?Light:Soft;
        progressTrack.gameObject.SetActive(updateProgress>=0);
        if(updateProgress>=0)
            progressFill.rectTransform.sizeDelta=new Vector2(334*updateProgress,5);
        updateLabel.text=actionText;
        updateLabel.color=updating?Quiet:Body;
        updateAction.raycastTarget=!updating;
        updateAction.Hover=C(0xAA7629);
        updateAction.color=updating?Button:C(0x8C6124);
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
        tabDot.SetActive(false);
        window.sizeDelta=new Vector2(W,218);
        Place();
    }
    private void BuildHeading()
    {
        content=Node(window,"战报",0,0,W,H).gameObject;
        regular=Node(content.transform,"持有阵容",0,0,W,H);
        var p=regular;
        nameHeading=Label(p,"野怪",16,41,140,25,13,Soft);
        targetMinus=Face(p,"降低靶血",10,41,26,23,Button,Line,6,delegate {adjustTarget?.Invoke(-1);});
        targetReset=Face(p,"恢复同日估血",39,41,85,23,Button,Line,6,delegate {adjustTarget?.Invoke(0);});
        targetPlus=Face(p,"提高靶血",127,41,26,23,Button,Line,6,delegate {adjustTarget?.Invoke(1);});
        Label(targetMinus.transform,"−",0,0,26,23,17,Soft,TextAnchor.MiddleCenter);
        targetLabel=Label(targetReset.transform,"",0,0,85,23,13,Gold,TextAnchor.MiddleCenter);
        Label(targetPlus.transform,"+",0,0,26,23,17,Soft,TextAnchor.MiddleCenter);
        hpHeading=Label(p,"开战生命",156,41,56,25,13,Soft,TextAnchor.MiddleRight);
        leftHeading=Label(p,"原位",215,41,65,25,13,Soft,TextAnchor.MiddleRight);
        rightHeading=Label(p,"调整后",284,41,66,25,13,Soft,TextAnchor.MiddleRight);
    }
    private void BuildRow(int i)
    {
        var p=regular;
        int index=i;
        var f=faces[i]=Face(p,"对手 "+(i+1),10,66+38*i,348,34,Button,Line,8,delegate {select(index);});
        f.Hover=C(0x382A19);
        var t=f.transform;
        var number=Face(t,"编号",6,6,22,22,Base,Line,6);
        indices[i]=Label(number.transform,(i+1).ToString(),0,0,22,22,14,Gold,TextAnchor.MiddleCenter,true);
        names[i]=Label(t,"",34,0,114,34,16,Body,TextAnchor.MiddleLeft,true);
        hp[i]=Label(t,"",149,0,53,34,15,Soft,TextAnchor.MiddleRight);
        current[i]=Label(t,"",205,0,65,32,17,Body,TextAnchor.MiddleRight,true);
        recommended[i]=Label(t,"",273,0,67,34,16,Green,TextAnchor.MiddleRight,true);
        bars[i]=Face(t,"胜率",217,29,53,2,Gold,default(Color32),1);
        originalLines[i]=Label(t,"",8,31,333,19,13,Soft);
        paceLines[i]=Label(t,"",8,31,333,19,13,Soft);
        originalLines[i].resizeTextMinSize=paceLines[i].resizeTextMinSize=11;
    }
    private void BuildFooter()
    {
        var p=regular;
        advice=Label(p,"",15,182,276,26,14,Body);
        details=Face(p,"切换详情",296,182,62,26,Button,Line,6,delegate{
            if(lastView==null) return;
            expanded=!expanded;
            Paint(lastView);
        });
        detailText=Label(details.transform,"详情",0,0,62,26,14,Gold,TextAnchor.MiddleCenter);
        hint=Label(window,"",115,0,114,34,13,Soft,TextAnchor.MiddleCenter,false,true);
        action=Face(window,"按需模拟",230,0,128,32,C(0x8C6124),Gold,8,refresh);
        action.Hover=C(0xAA7629);
        actionLabel=Label(action.transform,"",0,0,128,32,15,Body,TextAnchor.MiddleCenter,true);
    }

    // A popover keeps the compact report's footprint unchanged. Build it
    // last, across three warm-up steps, so it sits above the graph and rows.
    private void BuildTierMenu()
    {
        tierButton=Face(window,"模拟档位",10,0,105,32,Button,Border,8,delegate {
            if(lastView==null || lastView.Busy || lastView.Adjusting || !lastView.IsPage) return;
            tierOverlay.gameObject.SetActive(true);
        });
        tierLabel=Label(tierButton.transform,"",0,0,105,32,14,Light,TextAnchor.MiddleCenter,true);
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
        for(int i=0;i<tierOptions.Length;i++)
        {
            bool active=PveView.Limits[i]==v.Limit;
            tierOptions[i].color=active?Selected:Button;
            tierNames[i].text=(active?"◆  ":"     ")+PveView.TierNames[i];
            tierNames[i].color=active?Light:Soft;
            if(active) tierLabel.text=PveView.TierNames[i]+" "+v.Limit+" 套 ▲";
        }
        tierLabel.color=tierButton.raycastTarget?Light:Quiet;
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
        canvas.scaleFactor=Mathf.Max(.25f,Mathf.Min(width/1920f,height/1080f));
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
        if(shownLayout!=null) ReleaseBoard();
        pendingOpen=null;
        if(tierOverlay!=null) tierOverlay.gameObject.SetActive(false);
        if(updatePage!=null && updatePage.activeSelf) updatePage.SetActive(false);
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
        return value.Length>max ? value.Substring(0,max-1)+"…" : value;
    }
    private static string Append(string value,string extra)
    {
        if(String.IsNullOrEmpty(extra)) return value;
        return String.IsNullOrEmpty(value)?extra:value+"\n"+extra;
    }

    private void PaintRow(int i,int y,PveView.Row r,bool formation,bool ready,bool active,bool busy)
    {
        var f=faces[i];
        f.rectTransform.anchoredPosition=new Vector2(10,-y);
        f.rectTransform.sizeDelta=new Vector2(348,34+19*r.LineCount);
        originalLines[i].text=r.OriginalPace;
        originalLines[i].gameObject.SetActive(r.OriginalPace.Length>0);
        paceLines[i].gameObject.SetActive(r.Pace.Length>0);
        paceLines[i].rectTransform.anchoredPosition=new Vector2(8,r.OriginalPace.Length>0?-50:-31);
        paceLines[i].text=r.Pace;
        paceLines[i].color=lastView.Stale?Quiet:r.Better?Green:active?Body:Soft;
        f.Edge=active?Gold:Line;
        f.color=active?Selected:Button;
        f.SetVerticesDirty();
        indices[i].color=active?Light:Soft;
        names[i].color=active?Light:Body;
        // Formation names have a fixed, short vocabulary. Wrapping a label
        // next to the recommendation mark can clip the entire line at fractional DPI.
        names[i].resizeTextForBestFit=!formation;
        names[i].horizontalOverflow=formation?HorizontalWrapMode.Overflow:HorizontalWrapMode.Wrap;
        names[i].verticalOverflow=formation?VerticalWrapMode.Overflow:VerticalWrapMode.Truncate;
        names[i].fontSize=formation?15:16;
        float share;
        if(formation)
        {
            bool measured=ready && r.Damage>=0 && r.Samples>0;
            bool best=measured && r.Recommended && !lastView.Stale;
            names[i].text=(string.IsNullOrWhiteSpace(r.Name)?planNames[i]:r.Name)+(best?" · 荐":"");
            hp[i].text=measured?(r.Audited?r.AuditWins+"/"+r.AuditTotal:r.Kills+"/"+r.Samples):"—";
            current[i].text=measured?r.DamageLabel:"—";
            current[i].color=best?Light:measured?Body:Quiet;
            recommended[i].text=measured?(lastView.Projection && !lastView.HealthReplayed && r.Kills==0?"未达标":r.KillTime):"—";
            recommended[i].color=best?Green:measured && r.Kills==0?Orange:Soft;
            share=measured?Mathf.Clamp01(r.Audited?(float)r.AuditWins/r.AuditTotal:(float)r.Kills/r.Samples):0;
            bars[i].color=best?Green:Gold;
        }
        else
        {
            names[i].text=r.Name;
            hp[i].text=r.Health>0?r.Health.ToString():busy?"…":"—";
            current[i].text=r.Rate(false);
            current[i].color=Tone(r.ShownRate(false));
            recommended[i].text=r.HasPlan?r.Rate(true):r.Win>=0?"同原位":"—";
            recommended[i].color=r.Better?Tone(r.ShownRate(true)):r.HasPlan?Soft:Quiet;
            share=Mathf.Clamp01((float)r.ShownRate(false)/100f);
            bars[i].color=Tone(r.ShownRate(false));
            if(r.Checking || r.AuditFailed)
            {
                current[i].color=bars[i].color=Soft;
                recommended[i].color=Blue;
                if(!r.HasPlan) recommended[i].text=r.AuditFailed?"待重试":r.VerifyDone<0?"待验证":"验证中";
            }
            if(lastView.Stale) current[i].color=recommended[i].color=bars[i].color=Quiet;
        }
        bars[i].rectTransform.sizeDelta=new Vector2(53*share,2);
    }

    private string Description(PveView v,bool ready,bool visual)
    {
        var r=v.Current;
        advice.color=Body;
        if(!ready)
        {
            advice.text=v.Busy?"正在比较场上与仓库的站位…":v.Status=="error"?"未能完成模拟":"等待手动模拟";
            return v.Status=="error"?v.Message:"";
        }
        string text="";
        if(v.Stale)
        {
            advice.color=Orange;
            advice.text="调整前战报 · 当前站位未测";
            return visual && !expanded?"":r.Board;
        }
        if(v.IsFormation)
        {
            string origin=visual?"":"   从左端格 0 起";
            if(v.Adjusting)
            {
                advice.text=r.Name+origin;
                return visual && !expanded?"":r.Board;
            }
            bool valid=r.Damage>=0 && r.Samples>0;
            advice.text=valid?r.Name+(r.Recommended?" · 推荐":" · 仅对照")+origin:r.Name+" · "+r.Metric;
            if(visual && !r.Layout.Changed && r.Recommended) advice.text="保留原位 · 无需换牌";
            if(valid && r.Recommended && !expanded && !v.Projection && !String.IsNullOrEmpty(r.Gain))
                advice.text=r.Name+" · "+r.Gain;
            if(valid && (!visual || expanded)) text=visual?r.Board:Append(LayoutTitle(v),r.Board);
            if(expanded || !valid || (!r.Recommended && r.Explain)) text=Append(text,r.Reason);
            if(expanded && v.HasCurve)
            {
                text=Append(text,"按住曲线拖动，看同一时刻的伤害差。达标均时只统计成功场次。");
                text=Append(text,"点 − / + 移动血线，点数字恢复同日估血。血量联动自动复算。");
            }
            if(expanded) text=Append(text,v.Projection?"用时只计达到血线的场次。":"表中伤害含溢出，用时只计击杀场次。");
            if(expanded || v.ShowMessage)
                text=Append(text,v.Message);
        }
        else
        {
            if(r.Win<0)
            {
                advice.color=Orange;
                advice.text="资料不完整，暂不估算";
            }
            else
            {
                advice.color=r.Better?Green:r.Win==0?Orange:Body;
                string actual=r.OriginalTrials>0?r.OriginalWins+"/"+r.OriginalTrials:r.Wins+"/"+r.Samples;
                advice.text="原位 "+actual+" 胜  ·  "+
                    (r.Better && r.BestWins>=0?"图中方案 "+r.BestWins+"/"+r.Samples+" 胜":
                     r.Better?(visual?"按下图摆放":"建议从左端格 0 起摆放"):r.Win==0?"原位未获胜":"保留原位");
                if(r.HasPlan && (!visual || expanded)) text=visual?r.Board:Append(LayoutTitle(v),r.Board);
            }
            if(expanded || r.Win<=0 || r.Explain)
                text=Append(text,r.Reason);
            if(!String.IsNullOrEmpty(r.Estimate)) text=Append(text,r.Estimate);
            if(v.ShowMessage && v.Message!=r.Estimate) text=Append(text,v.Message);
            if(expanded) text=Append(text,"原位胜率基于本次模拟，不保证实际结果。");
        }
        if(expanded && v.MicroTotal>0)
            text=Append("单步互换和插位已初筛 "+v.MicroTested+"/"+v.MicroTotal+" 种，战斗效果相同的站位只算一次。",text);
        if(v.Checking || r.AuditFailed)
        {
            advice.color=Soft;
            advice.text=(r.HasPlan?"图中方案":"原位")+"初测 "+r.BestWins+"/"+r.Samples+" 胜";
        }
        else if(r.Audited && !v.Adjusting)
        {
            int missed=r.AuditTotal-r.AuditWins;
            advice.color=missed==0?Green:Orange;
            advice.text=v.IsFormation?"验证 "+r.AuditWins+"/"+r.AuditTotal+" 达标":
                (r.Better?"图中方案 ":r.HasPlan?"仅对照 ":"原位 ")+r.AuditWins+" 胜 "+(missed-r.AuditDraws)+" 负"+
                (r.AuditDraws>0?" "+r.AuditDraws+" 平":"");
            if(v.IsFormation)
                text=Append((missed>0?missed+" 场未达标。":"")+"曲线与用时取自原对比。", text);
        }
        else if(r.Searched && !v.Adjusting)
        {
            string result=v.IsFormation?(r.Review=="verify"?"找到全部达标方案":"这轮未找到全部达标方案"):
                          (r.Review=="verify"?"本轮找到全胜样本":"这轮未找到全胜阵容");
            text=Append(result,text);
        }
        return text;
    }

    internal void Paint(PveView v)
    {
        if(!Prepared)
        {
            if(pendingOpen!=null) pendingOpen=v;
            return;
        }
        if(lastView!=v) {expanded=false; tierOverlay.gameObject.SetActive(false);}
        lastView=v;
        if(updatePage.activeSelf) return;
        tabLabel.text="更新";
        tabDot.SetActive(hasNew);
        hint.gameObject.SetActive(true);
        action.gameObject.SetActive(true);
        bool page=v.IsPage, formation=page && v.IsFormation;
        bool ready=v.Status=="ready" || (v.Status=="running" && v.Samples>0);
        content.SetActive(page); empty.SetActive(!page);
        if(ShowShop(v,page && ready && formation)) return;
        title.text=formation?"站位优化":page?"野怪对战":"对局分析";
        day.text=v.Day>0?"第"+v.Day+"天":"";
        int footer=135;
        if(!page)
        {
            if(shownLayout!=null) ReleaseBoard();
            bool error=v.Status=="error";
            emptyTitle.text=error?"无法读取战报":v.Busy?"正在读取牌面…":"当前没有可模拟的牌面";
            emptyDesc.text=error?Trim(v.Message,60):v.Busy?"选野怪时比较胜率，其他选项页比较站位。":
                "选野怪时按 "+shortcut+" 查看胜率。持有物品时，可在商店或事件选项页比较站位。";
        }
        else
        {
            bool adjustable=formation && v.TargetHp>0 && ready && v.HasCurve;
            nameHeading.gameObject.SetActive(!adjustable);
            nameHeading.text=formation?"站位方案":"野怪";
            targetMinus.gameObject.SetActive(adjustable);
            targetReset.gameObject.SetActive(adjustable);
            targetPlus.gameObject.SetActive(adjustable);
            if(adjustable)
            {
                targetLabel.text=(v.DisplayHp==v.AutoHp?"估血 ":"血线 ")+v.DisplayHp;
                targetLabel.color=v.Busy?Soft:v.DisplayHp==v.AutoHp?Gold:Light;
                targetMinus.raycastTarget=!v.Busy && v.DisplayHp>100;
                targetPlus.raycastTarget=!v.Busy && v.DisplayHp<100000;
                targetReset.raycastTarget=!v.Busy && v.DisplayHp!=v.AutoHp;
            }
            hpHeading.text=formation?(v.Projection && !v.HealthReplayed?"达标":"击杀"):"开战生命";
            leftHeading.text=formation?"伤害":v.Stale?"旧原位":"原位";
            rightHeading.text=formation?"用时":v.Stale?"旧方案":"图中方案";
            int y=66;
            for(int i=0;i<3;++i)
            {
                var r=v.Rows[i];
                faces[i].gameObject.SetActive(r!=null);
                if(r==null) continue;
                PaintRow(i,y,r,formation,ready && !v.Adjusting,v.Selected==i,v.Busy);
                if(adjustable && r.Curve!=null) indices[i].color=DamageChart.Ink[i];
                y+=38+19*r.LineCount;
            }
            y+=2;
            details.gameObject.SetActive(ready);
            graphToggle.gameObject.SetActive(adjustable);
            graphToggle.rectTransform.anchoredPosition=new Vector2(226,-y);
            graphButton.text="伤害图";
            graphToggle.color=graphHidden?Button:Selected;
            graphButton.color=graphHidden?Soft:Light;
            graphFrame.gameObject.SetActive(adjustable && !graphHidden);
            details.rectTransform.anchoredPosition=new Vector2(296,-y);
            detailText.text=expanded?"精简":"详情";
            advice.rectTransform.anchoredPosition=new Vector2(15,-y);
            advice.rectTransform.sizeDelta=new Vector2(adjustable?206:276,26);
            footer=y+32;
            bool visual=PaintComparison(v,ready,ref footer);
            string lines=Description(v,ready,visual);
            if(adjustable && !graphHidden) footer=PaintGraph(v,footer);
            if(!String.IsNullOrEmpty(lines)) footer+=ReadBoard(lines,footer)+6;
            else if(reader!=null) reader.gameObject.SetActive(false);
        }
        window.sizeDelta=new Vector2(W,footer+42);
        PaintTier(v,footer);
        shopTab.rectTransform.anchoredPosition=new Vector2(121,-footer-3);
        hint.text=v.SampleLabel;
        hint.color=v.Stale?Orange:v.Busy?Blue:v.ChangedTier?Gold:Soft;
        hint.rectTransform.anchoredPosition=new Vector2(115,-footer+1);
        action.rectTransform.anchoredPosition=new Vector2(230,-footer);
        action.raycastTarget=!v.Adjusting && !v.Busy && !v.Checking;
        action.color=v.Busy || v.Adjusting || v.Checking?Button:C(0x8C6124);
        actionLabel.text=v.Checking?(v.Current.VerifyDone<0?"等待验证":"验证中…"):v.Busy ? (v.Reviewing=="verify"?"验证中…":v.Reviewing=="seek"?"找阵中…":
            v.Samples>0 && !v.ChangedTier?"复测中…":page?"模拟中…":"读取中…") :
            v.Status=="error" ? "重试" : !page ? "知道了" :
            v.Status!="ready" ? (formation?"比较站位":"模拟胜率") : v.Stale ? "重新模拟" :
            v.ChangedTier ? "按此档模拟" :
            v.CanReview ? (v.Current.Review=="verify"?(v.Current.Audited?"再次验证":"验证此阵"):
                           formation?"找全达标方案":"找全胜阵容") :
            v.Projection ? "按新血量复测" :
            v.CanFold ? "收起战报" : "重新比较";
        Place();
    }
}
