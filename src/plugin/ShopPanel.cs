using System;
using System.Collections.Generic;
using Newtonsoft.Json.Linq;
using UnityEngine;
using UnityEngine.UI;

// The shop is another view of the last read-only report. Sorting, switching
// plans, paging and budgeting never send commands to the worker or the game.
internal sealed partial class PveHud
{
    private RectTransform shopRoot,regular,shopResult;
    private CoachFace shopTab,skipBack,skipForward,keepLess,keepMore,shopLayout,shopFilter;
    private Text wallet,kept,spend,shopTitle,shopSummary,shopSteps,pageMark,layoutName,filterName,shopTabName;
    private readonly CoachFace[] buys=new CoachFace[8],stocks=new CoachFace[3];
    private readonly Text[] itemNames=new Text[3],prices=new Text[3],route=new Text[8],
        cost=new Text[8],average=new Text[8],deltaLabel=new Text[8];
    private readonly RawImage[] offerArt=new RawImage[3];
    private readonly List<JObject> visiblePlans=new List<JObject>();
    private PveView chartView;
    private JObject shopData,picked;
    private bool ownedOnly,shortlist;
    private int reserve,firstRow,perPage,filter=-1,offerOffset;
    private string shopKey="";
    private int shopId;
    private bool ShopVisible {get{return shopRoot!=null && shopRoot.gameObject.activeInHierarchy;}}

    private CoachFace ShopButton(Transform p,string caption,int x,int y,int w,Action onClick,out Text label)
    {
        var f=Face(p,caption,x,y,w,26,Button,Line,6,onClick);
        label=Label(f.transform,caption,0,0,w,26,13,Light,TextAnchor.MiddleCenter,true);
        return f;
    }
    private void BuildShop(int part)
    {
        Text lab;
        if(part==0)
        {
            shopRoot=Node(content.transform,"商店配阵",0,0,W,922);
            shopRoot.gameObject.SetActive(false);
            wallet=Label(shopRoot,"",12,44,80,28,16,Gold,TextAnchor.MiddleLeft,true);
            kept=Label(shopRoot,"",133,44,83,28,14,Body,TextAnchor.MiddleCenter);
            keepLess=ShopButton(shopRoot,"−",103,45,28,()=>Budget(-1),out lab);
            keepMore=ShopButton(shopRoot,"+",218,45,28,()=>Budget(1),out lab);
            spend=Label(shopRoot,"",250,44,105,28,14,Light,TextAnchor.MiddleRight);
            shopTab=ShopButton(window,"持有阵容",121,0,103,()=>{
                ownedOnly=!ownedOnly;
                Paint(lastView);
            },out shopTabName);
            shopTab.gameObject.SetActive(false);
        }
        else if(part==1)
        {
            for(int i=0;i<3;i++)
            {
                int index=i;
                var f=stocks[i]=Face(shopRoot,"在售",10+117*i,77,113,62,Button,Line,7,()=>{
                    filter=filter==index+offerOffset?-1:index+offerOffset;
                    picked=null; firstRow=0; Paint(lastView);
                });
                var image=offerArt[i]=Node(f.transform,"商品",5,5,26,52).gameObject.AddComponent<RawImage>();
                image.raycastTarget=false;
                itemNames[i]=Label(f.transform,"",35,2,75,34,14,Body,TextAnchor.MiddleLeft,true,true);
                prices[i]=Label(f.transform,"",35,35,75,22,14,Gold);
            }
        }
        else if(part==2)
        {
            shopTitle=Label(shopRoot,"方案对比",13,145,132,26,16,Body,TextAnchor.MiddleLeft,true);
            shopFilter=ShopButton(shopRoot,"只看提升",144,145,82,()=>{
                shortlist=!shortlist; picked=null; firstRow=0; Paint(lastView);
            },out filterName);
            shopLayout=ShopButton(shopRoot,"竖排",233,145,125,()=>{
                if(desiredHeight<600) {wide=false;desiredHeight=922;}
                else if(wide) {wide=false;desiredHeight=510;}
                else wide=true;
                firstRow=0; Paint(lastView); SaveFrame();
            },out layoutName);
            Label(shopRoot,"方案",17,173,120,20,12,Soft);
            Label(shopRoot,"花费",159,173,42,20,12,Soft,TextAnchor.MiddleRight);
            Label(shopRoot,"五档均时",203,173,75,20,12,Soft,TextAnchor.MiddleRight);
            Label(shopRoot,"比不买",282,173,69,20,12,Soft,TextAnchor.MiddleRight);
        }
        else if(part>=3 && part<=6)
        {
            for(int i=2*(part-3);i<2*(part-2);i++)
            {
                int n=i;
                var t=buys[i]=Face(shopRoot,"试算组合",10,195+i*35,348,32,Button,Line,6,()=>{
                    picked=visiblePlans[firstRow+n]; Paint(lastView);
                });
                route[i]=Label(t.transform,"",7,0,143,32,14,Body,TextAnchor.MiddleLeft,true,true);
                cost[i]=Label(t.transform,"",148,0,43,32,13,Gold,TextAnchor.MiddleRight);
                average[i]=Label(t.transform,"",191,0,76,32,15,Body,TextAnchor.MiddleRight,true);
                deltaLabel[i]=Label(t.transform,"",268,0,73,32,13,Green,TextAnchor.MiddleRight);
            }
        }
        else if(part==7)
        {
            skipBack=ShopButton(shopRoot,"上一页",10,0,70,()=>{firstRow-=perPage; Paint(lastView);},out lab);
            skipForward=ShopButton(shopRoot,"下一页",288,0,70,()=>{firstRow+=perPage; Paint(lastView);},out lab);
            pageMark=Label(shopRoot,"",85,0,198,26,13,Soft,TextAnchor.MiddleCenter);
            shopResult=Node(shopRoot,"配阵结论",10,0,348,82);
            Face(shopResult,"分界线",0,0,348,1,Line,default(Color32),0);
            shopSummary=Label(shopResult,"",2,3,344,30,16,Light,TextAnchor.MiddleLeft,true);
            shopSteps=Label(shopResult,"",2,33,344,43,13,Body,TextAnchor.MiddleLeft,false,true);
        }
        else
        {
            shopMore=ShopButton(shopRoot,"更多商品",10,0,86,()=>{
                offerOffset+=3;
                if(offerOffset>=((JArray)shopData["offers"]).Count) offerOffset=0;
                filter=-1; firstRow=0; picked=null; Paint(lastView);
            },out lab);
            chartToggle=ShopButton(window,"伤害图",230,0,128,()=>{
                desiredHeight=desiredHeight<600?922:510;
                firstRow=0; Paint(lastView); SaveFrame();
            },out chartToggleName);
            chartToggle.gameObject.SetActive(false);
            chartToggle.color=C(0x8C6124); chartToggleName.color=Body;
        }
    }
    private CoachFace shopMore,chartToggle;
    private Text chartToggleName;
    private void Budget(int move)
    {
        reserve=Math.Max(0,Math.Min((int)shopData["gold"],reserve+move));
        firstRow=0; picked=null; Paint(lastView);
    }
    private static string Distance(double d)
    {
        return Math.Abs(d)<.005?"持平":(d>0?"快":"慢")+Math.Abs(d).ToString("0.00")+"秒";
    }
    private static PveView.Row StoreRow(JObject plan,JObject shop,int n)
    {
        return new PveView.Row { Name=(string)plan["name"], Number=n, Samples=(int)shop["samples"],
            Kills=(int)plan["kills"],Seconds=(double)plan["seconds"],Damage=(double)plan["damage"],
            Curve=PveView.ReadCurve(plan["curve"] as JArray), Layout=BoardLayout.Read(plan["layout"] as JArray,shop) };
    }

    private bool ShowShop(PveView v,bool ready)
    {
        var packet=v.Shop;
        bool can=ready && packet!=null && !v.Busy && !v.Adjusting && !v.Projection && !v.Stale &&
                 (packet["rows"] as JArray)?.Count>1 && (packet["offers"] as JArray)?.Count>0;
        if(can && (v.Key!=shopKey || shopId!=v.ReportId || shopData==null))
        {
            shopKey=v.Key; shopId=v.ReportId;
            shopData=packet; picked=null; firstRow=offerOffset=0; filter=-1;
            reserve=Math.Min(reserve,(int)shopData["gold"]); ownedOnly=false;
        }
        bool show=can && !ownedOnly && !v.ChangedTier;
        regular.gameObject.SetActive(!show);
        shopRoot.gameObject.SetActive(show);
        shopTab.gameObject.SetActive(can && !v.ChangedTier);
        chartToggle.gameObject.SetActive(show);
        shopTabName.text=show?"持有阵容":"商店配阵";
        if(can && !v.ChangedTier) hint.gameObject.SetActive(false);
        chartView=null;
        if(!show) return false;
        title.text="商店配阵"; day.text="第"+v.Day+"天";
        action.gameObject.SetActive(false);
        graphToggle.gameObject.SetActive(false);
        reader.gameObject.SetActive(false);
        int gold=(int)shopData["gold"], available=gold-reserve;
        wallet.text=gold+" 金"; kept.text="留 "+reserve+" 金"; spend.text="可花 "+available+" 金";
        keepLess.raycastTarget=reserve>0; keepMore.raycastTarget=available>0;
        var offers=(JArray)shopData["offers"];
        for(int i=0;i<3;i++)
        {
            int k=i+offerOffset;
            stocks[i].gameObject.SetActive(k<offers.Count);
            offerArt[i].gameObject.SetActive(false); offerArt[i].texture=null;
            if(k>=offers.Count) continue;
            itemNames[i].text=(string)offers[k]["name"];
            int price=(int)offers[k]["cost"];
            prices[i].text=price+" 金";
            prices[i].color=price<=available?Gold:Quiet;
            stocks[i].color=k==filter?Selected:Button;
            stocks[i].Edge=k==filter?Gold:Line;
            stocks[i].SetVerticesDirty();
        }
        var rows=(JArray)shopData["rows"];
        var baseline=(JObject)rows[0];
        visiblePlans.Clear(); visiblePlans.Add(baseline);
        JObject recommended=baseline;
        for(int i=1;i<rows.Count;i++)
        {
            var row=(JObject)rows[i];
            bool stable=(bool)row["stable"];
            if((int)row["cost"]>available || (shortlist && !stable)) continue;
            if(filter>=0 && !HasOffer(row,filter)) continue;
            visiblePlans.Add(row);
            if(stable && recommended==baseline) recommended=row;
        }
        bool small=desiredHeight<600;
        bool columns=wide;
        bool curves=!small;
        int right=columns?W:0;
        int pageHeight=Mathf.RoundToInt(desiredHeight)-(offers.Count>3?28:0);
        perPage=Math.Max(2,Math.Min(8,(pageHeight-279-(columns?0:190+(curves?211:0)))/35));
        if(picked==null || !visiblePlans.Contains(picked))
        {
            picked=recommended;
            firstRow=visiblePlans.IndexOf(picked)/perPage*perPage;
        }
        firstRow=Math.Max(0,Math.Min(firstRow/perPage*perPage,(visiblePlans.Count-1)/perPage*perPage));
        filterName.text=shortlist?"全部方案":"只看提升";
        layoutName.text=small?"精简  ·  切换":columns?"双栏  ·  切换":"竖排  ·  切换";
        shopTitle.text="方案对比  "+visiblePlans.Count+" 套";
        double benchmark=(double)baseline["mean"];
        for(int i=0;i<buys.Length;i++)
        {
            bool active=i<perPage && firstRow+i<visiblePlans.Count;
            buys[i].gameObject.SetActive(active);
            if(!active) continue;
            var plan=visiblePlans[firstRow+i];
            bool chosen=plan==picked;
            buys[i].color=chosen?Selected:plan==baseline?C(0x192325):Button;
            buys[i].Edge=chosen?Light:plan==baseline?Blue:Line; buys[i].SetVerticesDirty();
            route[i].text=(plan==recommended?"荐  ":"")+(plan==baseline?"不买 · ":"")+(string)plan["name"];
            route[i].color=plan==baseline?Blue:chosen?Light:Body;
            cost[i].text=(int)plan["cost"]+" 金";
            double mean=(double)plan["mean"],diff=benchmark-mean;
            average[i].text=mean.ToString("0.00")+"秒";
            deltaLabel[i].text=plan==baseline?"基准":Distance(diff);
            deltaLabel[i].color=plan==baseline?Blue:diff>0?Green:Orange;
        }
        int at=196+35*Math.Min(perPage,visiblePlans.Count);
        bool more=visiblePlans.Count>perPage;
        shopMore.gameObject.SetActive(offers.Count>3);
        if(offers.Count>3)
        {
            shopMore.rectTransform.anchoredPosition=new Vector2(10,-at);
            at+=28;
        }
        skipBack.gameObject.SetActive(more); skipForward.gameObject.SetActive(more);
        if(more)
        {
            skipBack.rectTransform.anchoredPosition=new Vector2(10,-at);
            skipForward.rectTransform.anchoredPosition=new Vector2(288,-at);
            skipBack.raycastTarget=firstRow>0; skipForward.raycastTarget=firstRow+perPage<visiblePlans.Count;
        }
        pageMark.rectTransform.anchoredPosition=new Vector2(85,-at);
        pageMark.text=more?(firstRow/perPage+1)+" / "+((visiblePlans.Count-1)/perPage+1)+" 页":
            filter>=0?"再点商品取消筛选":"点商品筛选 · 点方案看站位";
        int top=columns?47:at+30;
        shopResult.anchoredPosition=new Vector2(10+right,-top);
        int spent=(int)picked["cost"];
        var pair=v.ShopPair(StoreRow(baseline,shopData,1),StoreRow(picked,shopData,2));
        var planCards=pair.Current.Layout;
        var put=new List<string>(); var take=new List<string>();
        if(planCards!=null)
        {
            foreach(var c in planCards.Before) if(c!=null && c.To<0 && !put.Contains(c.Short)) put.Add(c.Short);
            foreach(var c in planCards.After) if(c!=null && c.From<0 && !c.Purchased && !take.Contains(c.Short)) take.Add(c.Short);
        }
        shopSummary.text=(picked==recommended?"推荐  ":"对照  ")+(spent>0?"买"+(string)picked["name"]:"不买 · "+(string)picked["name"])+"   余 "+(gold-spent)+" 金";
        string note=put.Count>0?"收起 "+string.Join("、",put.ToArray()):"";
        if(take.Count>0) note+="  入场 "+string.Join("、",take.ToArray());
        string control=(string)picked["control"];
        shopSteps.text=(picked==baseline?"不买方案":("比不买"+Distance(benchmark-(double)picked["mean"])))+
            (!string.IsNullOrEmpty(control)?" · 撤下唯一"+control+"来源":(bool?)picked["risk"]==true?" · 参考战绩下降或效果未核实":spent>0 && !(bool)picked["stable"]?" · 收益未确认":
            " · "+v.TargetHp+"～"+(2*v.TargetHp)+" 血 · 每档 "+pair.Samples+" 场")+"\n"+note;
        top+=79;
        if(PaintComparison(pair,true,ref top))
        {
            comparison.anchoredPosition=new Vector2(10+right,comparison.anchoredPosition.y);
            restingTitle="最终站位"; restingHint="店  新买    仓  换上   ·   悬停看变化"; SetMoveHint();
            for(int i=0;i<3 && i+offerOffset<offers.Count;i++)
            {
                var key=(string)offers[i+offerOffset]["template"];
                if(!string.IsNullOrEmpty(key)) thumbnails.Bind(10+i,key);
            }
        }
        graphFrame.gameObject.SetActive(curves);
        if(curves)
        {
            top=PaintGraph(pair,top);
            graphFrame.rectTransform.anchoredPosition=new Vector2(10+right,graphFrame.rectTransform.anchoredPosition.y);
        }
        int footer=Math.Max(at+31,top+3);
        window.sizeDelta=new Vector2(W+right,footer+42);
        PaintTier(v,footer);
        shopTab.rectTransform.anchoredPosition=new Vector2(121,-footer-3);
        chartToggle.rectTransform.anchoredPosition=new Vector2(230+right,-footer-3);
        chartToggleName.text=curves?"收起曲线":"显示曲线";
        Place();
        return true;
    }
    private static bool HasOffer(JObject row,int index)
    {
        var ids=row["offers"] as JArray;
        if(ids!=null) foreach(var id in ids) if((int)id==index) return true;
        return false;
    }
}
