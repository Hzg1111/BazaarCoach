using System;
using System.Collections.Generic;
using Newtonsoft.Json.Linq;
using UnityEngine;
using UnityEngine.UI;

// The shop is another view of the last read-only report. Sorting, switching
// plans and paging never send commands to the worker or the game.
internal sealed partial class PveHud
{
    private const int PlanTop=34, PlanPitch=32, OffersTop=46, ShopTop=OffersTop+66, SummaryHeight=66;
    private RectTransform shopRoot,regular,shopResult,shopTable;
    private CoachFace shopTab,skipBack,skipForward,shopLayout,shopFilter,shopDivider,shopDetail;
    private Text shopSummary,shopSteps,pageMark,layoutName,filterName,shopTabName,shopEmpty;
    private Text reachedHeading,metricHeading,differenceHeading;
    private Text backLabel,forwardLabel,detailName,shopMoves,shopWarning,offerName;
    private readonly CoachFace[] buys=new CoachFace[8],stocks=new CoachFace[3];
    private readonly Text[] itemNames=new Text[3],itemGains=new Text[3],route=new Text[8],
        reached=new Text[8],average=new Text[8],deltaLabel=new Text[8];
    private readonly RawImage[] offerArt=new RawImage[3];
    private int[] offerWidths;
    private readonly List<JObject> visiblePlans=new List<JObject>();
    private PveView chartView;
    private JObject shopData,picked;
    private bool ownedOnly,shortlist,showShopDetail,verticalChart,damageOnly,showReached;
    private int firstRow,perPage,filter=-1,offerOffset;
    private string shopKey="";
    private int shopId;
    private bool ShopVisible {get{return shopRoot!=null && shopRoot.gameObject.activeInHierarchy;}}

    private CoachFace ShopButton(Transform p,string caption,int x,int y,int w,Action onClick,out Text label,int h=26)
    {
        var f=Face(p,caption,x,y,w,h,Button,Line,6,onClick);
        label=Label(f.transform,caption,0,0,w,h,h==32?14:13,Body,TextAnchor.MiddleCenter);
        return f;
    }
    private void BuildShop(int part)
    {
        if(part==0)
        {
            shopRoot=Node(content.transform,"商店配阵",0,0,W,922);
            shopRoot.gameObject.SetActive(false);
            // The hover card is a non-interactive child of the board. Paint
            // it over the data row above the board, also in two columns.
            comparison.SetAsLastSibling();
            shopEmpty=Label(shopRoot,"",10,ShopTop,348,34,14,Soft,TextAnchor.MiddleCenter);
            shopEmpty.gameObject.SetActive(false);
            shopTab=ShopButton(window,"持有阵容",121,0,103,()=>{
                ownedOnly=!ownedOnly;
                Paint(lastView);
            },out shopTabName,32);
            shopTab.gameObject.SetActive(false);
        }
        else if(part==1)
        {
            for(int i=0;i<3;i++)
            {
                int index=i;
                var f=stocks[i]=Face(shopRoot,"在售",10+118*i,OffersTop,112,60,Button,Line,6,()=>{
                    filter=filter==index+offerOffset?-1:index+offerOffset;
                    picked=filter>=0 && !shortlist?SingleOffer(filter):null;
                    firstRow=0; Paint(lastView);
                });
                f.Inspect=over=>InspectOffer(index,over);
                var image=offerArt[i]=Node(f.transform,"商品",5,6,24,48).gameObject.AddComponent<RawImage>();
                image.raycastTarget=false;
                itemNames[i]=Label(f.transform,"",36,2,72,34,14,Body,TextAnchor.MiddleLeft,false,true);
                itemNames[i].resizeTextMinSize=11;
                itemGains[i]=Label(f.transform,"",36,35,72,21,13,Soft);
            }
        }
        else if(part==2)
        {
            shopTable=Node(shopRoot,"方案对比",10,ShopTop,348,PlanTop+8*PlanPitch);
            shopFilter=ShopButton(shopTable,"只看提升",0,2,78,()=>{
                shortlist=!shortlist; picked=null; firstRow=0; Paint(lastView);
            },out filterName);
            shopLayout=ShopButton(shopTable,"切换布局",84,2,58,()=>{
                if(desiredHeight<600) {wide=false;desiredHeight=922;}
                else if(wide) {wide=false;desiredHeight=510;}
                else wide=true;
                Paint(lastView); SaveFrame();
            },out layoutName);
            reachedHeading=Label(shopTable,"达标",145,2,53,26,13,Soft,TextAnchor.MiddleRight);
            metricHeading=Label(shopTable,"均时(秒)",202,2,61,26,13,Soft,TextAnchor.MiddleRight);
            differenceHeading=Label(shopTable,"比持有(秒)",266,2,74,26,13,Soft,TextAnchor.MiddleRight);
        }
        else if(part>=3 && part<=6)
        {
            for(int i=2*(part-3);i<2*(part-2);i++)
            {
                int n=i;
                var t=buys[i]=Face(shopTable,"试算组合",0,PlanTop+i*PlanPitch,348,PlanPitch-2,Button,default(Color32),5,()=>{
                    picked=visiblePlans[firstRow+n]; Paint(lastView);
                });
                route[i]=Label(t.transform,"",8,0,138,PlanPitch-2,14,Body,TextAnchor.MiddleLeft,false,true);
                route[i].resizeTextMinSize=11;
                reached[i]=Label(t.transform,"",146,0,52,PlanPitch-2,13,Soft,TextAnchor.MiddleRight);
                average[i]=Label(t.transform,"",202,0,61,PlanPitch-2,15,Body,TextAnchor.MiddleRight);
                deltaLabel[i]=Label(t.transform,"",266,0,74,PlanPitch-2,14,Soft,TextAnchor.MiddleRight);
            }
        }
        else if(part==7)
        {
            skipBack=ShopButton(shopTable,"上一页",0,0,78,()=>{firstRow-=perPage; Paint(lastView);},out backLabel);
            skipForward=ShopButton(shopTable,"下一页",270,0,78,()=>{firstRow+=perPage; Paint(lastView);},out forwardLabel);
            pageMark=Label(shopTable,"",80,0,188,26,13,Soft,TextAnchor.MiddleCenter);
            shopResult=Node(shopRoot,"配阵结论",10,0,348,SummaryHeight);
            shopDivider=Face(shopResult,"分界线",0,0,348,1,Line,default(Color32),0);
            shopSummary=Label(shopResult,"",3,1,341,34,18,Light,TextAnchor.MiddleLeft,true,true);
            shopSteps=Label(shopResult,"",3,35,277,26,14,Body);
            shopMoves=Label(shopResult,"",3,64,341,20,13,Soft);
        }
        else
        {
            shopWarning=Label(shopResult,"",3,64,341,20,13,Orange);
            shopDetail=ShopButton(shopResult,"详情",286,35,60,()=>{
                showShopDetail=!showShopDetail;
                Paint(lastView);
            },out detailName);
            Text stockPage;
            shopMore=ShopButton(shopRoot,"换\n组",330,OffersTop,28,()=>{
                offerOffset+=3;
                if(offerOffset>=((JArray)shopData["offers"]).Count) offerOffset=0;
                filter=-1; firstRow=0; picked=null; Paint(lastView);
            },out stockPage,60);
            var full=Face(shopRoot,"商品全名",10,ShopTop,348,35,Panel,default(Color32),0);
            offerName=Label(full.transform,"",0,0,348,35,14,Light,TextAnchor.MiddleCenter,true,true);
            full.gameObject.SetActive(false);
            chartToggle=ShopButton(window,"伤害图",230,0,128,()=>{
                if(wide) desiredHeight=desiredHeight<600?922:510;
                else if(desiredHeight<600) {desiredHeight=922;verticalChart=true;}
                else verticalChart=!verticalChart;
                Paint(lastView); SaveFrame();
            },out chartToggleName,32);
            chartToggle.gameObject.SetActive(false);
        }
    }
    private CoachFace shopMore,chartToggle;
    private Text chartToggleName;
    private static string Distance(double d)
    {
        return Math.Abs(d)<.005?"持平":(d>0?"快 ":"慢 ")+Math.Abs(d).ToString("0.00");
    }
    private double Difference(JToken baseline,JToken row)
    {
        return damageOnly?(double)row["damage"]-(double)baseline["damage"]:
                          (double)baseline["mean"]-(double)row["mean"];
    }
    private string GainText(double diff,bool units)
    {
        if(damageOnly) return diff==0?"持平":(diff>0?"+":"−")+Amount((long)Math.Abs(diff))+(units?" 伤害":"");
        return Distance(diff)+(units && Math.Abs(diff)>=.005?" 秒":"");
    }

    // Read the offer itself, even if no trial could equip it. Older reports
    // only carried sizes on the displayed items of a successful trial.
    private void CacheOfferWidths()
    {
        var offers=(JArray)shopData["offers"];
        offerWidths=new int[offers.Count];
        for(int i=0;i<offers.Count;i++)
        {
            int width=(int?)offers[i]["width"]??0;
            if(width>=1 && width<=3) offerWidths[i]=width;
        }
        foreach(var row in (JArray)shopData["rows"])
        {
            var ids=row["offers"] as JArray;
            var layout=row["layout"] as JArray;
            if(ids==null || layout==null) continue;
            foreach(var id in ids)
            {
                int index=(int)id;
                if(index<0 || index>=offers.Count || offerWidths[index]!=0) continue;
                string key=(string)offers[index]["template"];
                if(string.IsNullOrEmpty(key)) continue;
                int span=0;
                foreach(var token in layout)
                {
                    var card=token as JObject;
                    if(card==null || (bool?)card["purchased"]!=true ||
                       !string.Equals((string)card["template"],key,StringComparison.OrdinalIgnoreCase)) continue;
                    // Two identical products in a bundle need a single-buy row.
                    if(span!=0) {span=0;break;}
                    span=(int?)card["width"]??0;
                }
                if(span>=1 && span<=3) offerWidths[index]=span;
            }
        }
    }
    private void SizeOffer(int index,Texture texture)
    {
        int span=offerWidths[index+offerOffset];
        float aspect=span>0?span*.5f:(float)texture.width/texture.height;
        float h=Mathf.Min(48,28/aspect), w=h*aspect;
        var t=offerArt[index].rectTransform;
        t.anchoredPosition=new Vector2(18-w/2,h/2-30);
        t.sizeDelta=new Vector2(w,h);
    }
    private void InspectOffer(int index,bool over)
    {
        // Place long names immediately below the offer strip while hovering.
        string name=over?(string)shopData["offers"][index+offerOffset]["name"]:"";
        offerName.text=ShopLines(name??"",24);
        offerName.transform.parent.gameObject.SetActive(over && name!=null && name.Length>10);
    }
    // Fixed-height cells get two lines. A hover on the offer shows its full
    // name, including the part omitted by an ellipsis in the narrow column.
    private static string ShopLines(string value,int length)
    {
        if(value.Length<=length) return value;
        var starts=System.Globalization.StringInfo.ParseCombiningCharacters(value);
        if(starts.Length<=length) return value;
        if(starts.Length>2*length) value=value.Substring(0,starts[2*length-1])+"…";
        int middle=starts[Math.Min(length,(starts.Length+1)/2)];
        int join=value.IndexOf(" + ",StringComparison.Ordinal);
        if(join>0 && join<=length && value.Length-join-1<=length) middle=join;
        return value.Substring(0,middle).TrimEnd()+"\n"+value.Substring(middle).TrimStart();
    }
    private JObject SingleOffer(int index)
    {
        foreach(JObject plan in (JArray)shopData["rows"])
            if(plan["offers"] is JArray ids && ids.Count==1 && (int)ids[0]==index) return plan;
        return null;
    }
    private void PaintOfferGain(int cell,int index,JArray rows)
    {
        Text line=itemGains[cell];
        line.color=Quiet;
        bool paired=false;
        for(int i=1;i<rows.Count;i++)
        {
            var row=(JObject)rows[i];
            if(!HasOffer(row,index)) continue;
            if(((JArray)row["offers"]).Count!=1) {paired=true;continue;}
            double d=Difference(rows[0],row);
            FitLine(line,GainText(d,true));
            line.color=d>=.005 && (bool?)row["stable"]==true?Green:d<=-.005?Orange:Soft;
            return;
        }
        FitLine(line,paired?"仅组合":(string)shopData["offers"][index]["issue"]??"—");
    }

    private void BindOffers(JArray offers)
    {
        for(int i=0;i<3 && i+offerOffset<offers.Count;i++)
        {
            var key=(string)offers[i+offerOffset]["template"];
            if(!string.IsNullOrEmpty(key)) thumbnails.Bind(10+i,key);
        }
    }
    private static PveView.Row StoreRow(JObject plan,JObject shop,int n)
    {
        return new PveView.Row { Name=(string)plan["name"], Number=n, Samples=(int)shop["samples"],
            Kills=(int)plan["kills"],Seconds=(double)plan["seconds"],Damage=(double)plan["damage"],
            Curve=PveView.ReadCurve(plan["curve"] as JArray), Layout=BoardLayout.Read(plan["layout"] as JArray,shop) };
    }

    private int RowsPerPage(int summaryHeight)
    {
        int room=Mathf.RoundToInt(desiredHeight)-ShopTop-PlanTop-46;
        if(!wide) room-=summaryHeight+BoardHeight+(verticalChart && desiredHeight>=600?GraphHeight:0);
        if(visiblePlans.Count>buys.Length || visiblePlans.Count*PlanPitch>room) room-=30;
        return Math.Max(1,Math.Min(buys.Length,room/PlanPitch));
    }

    private bool ShowShop(PveView v,bool ready)
    {
        var packet=v.Shop;
        bool can=ready && packet!=null && !v.Busy && !v.Adjusting && !v.Projection && !v.Stale &&
                 packet["rows"] is JArray && (packet["offers"] as JArray)?.Count>0;
        if(can && (v.Key!=shopKey || shopId!=v.ReportId || shopData==null))
        {
            shopKey=v.Key; shopId=v.ReportId;
            shopData=packet; picked=null; firstRow=offerOffset=0; filter=-1;
            showShopDetail=false;
            CacheOfferWidths();
            ownedOnly=false;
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
        offerName.transform.parent.gameObject.SetActive(false);
        var offers=(JArray)shopData["offers"];
        var rows=(JArray)shopData["rows"];
        damageOnly=true; showReached=false;
        foreach(JObject row in rows)
        {
            int hits=(int)row["kills"];
            if(hits>0) damageOnly=false;
            if(hits!=(int)shopData["samples"]) showReached=true;
        }
        showReached &= !damageOnly;
        reachedHeading.gameObject.SetActive(showReached);
        metricHeading.text=damageOnly?"30秒伤害":"均时(秒)";
        differenceHeading.text=damageOnly?"伤害差":"比持有(秒)";
        bool paged=offers.Count>3;
        shopMore.gameObject.SetActive(paged);
        int offerWidth=paged?100:112;
        for(int i=0;i<3;i++)
        {
            int k=i+offerOffset;
            stocks[i].gameObject.SetActive(k<offers.Count);
            offerArt[i].gameObject.SetActive(false); offerArt[i].texture=null;
            if(k>=offers.Count) continue;
            stocks[i].rectTransform.anchoredPosition=new Vector2(10+(offerWidth+6)*i,-OffersTop);
            stocks[i].rectTransform.sizeDelta=new Vector2(offerWidth,60);
            itemNames[i].rectTransform.sizeDelta=new Vector2(offerWidth-40,34);
            itemGains[i].rectTransform.sizeDelta=new Vector2(offerWidth-40,21);
            string name=(string)offers[k]["name"]??"";
            itemNames[i].text=ShopLines(name,5);
            PaintOfferGain(i,k,rows);
            itemNames[i].color=k==filter?Light:Body;
            stocks[i].color=k==filter?Selected:Button;
            stocks[i].Edge=k==filter?Gold:Line;
            stocks[i].SetVerticesDirty();
        }
        bool hasResults=rows.Count>0;
        shopEmpty.gameObject.SetActive(!hasResults);
        shopTable.gameObject.SetActive(hasResults);
        shopResult.gameObject.SetActive(hasResults);
        if(!hasResults)
        {
            visiblePlans.Clear(); picked=null;
            FitLine(shopEmpty,(string)shopData["message"]??"未找到可比较的阵容");
            chartToggle.gameObject.SetActive(false);
            graphFrame.gameObject.SetActive(false);
            comparison.gameObject.SetActive(false);
            ReleaseBoard();
            thumbnails.BeginBoard();
            BindOffers(offers);
            int y=ShopTop+38;
            window.sizeDelta=new Vector2(W,y+42);
            PaintTier(v,y);
            shopTab.rectTransform.anchoredPosition=new Vector2(121,-y);
            Place();
            return true;
        }
        var baseline=(JObject)rows[0];
        visiblePlans.Clear(); visiblePlans.Add(baseline);
        JObject recommended=baseline;
        for(int i=1;i<rows.Count;i++)
        {
            var row=(JObject)rows[i];
            bool stable=(bool)row["stable"];
            if(shortlist && !stable) continue;
            if(filter>=0 && !HasOffer(row,filter)) continue;
            visiblePlans.Add(row);
            if(stable && recommended==baseline) recommended=row;
        }
        bool small=desiredHeight<600;
        bool columns=wide;
        // A full-width comparison has room for the plot beside the list.
        // In a single column only spend the extra height on request.
        bool curves=!small && (columns || verticalChart);
        int right=columns?W:0;
        bool reset=picked==null || !visiblePlans.Contains(picked);
        if(reset) picked=recommended;
        var pair=v.ShopPair(StoreRow(baseline,shopData,1),StoreRow(picked,shopData,2));
        // A held selection needs its board but only one copy of the curve.
        if(picked==baseline) pair.Current.Curve=null;
        int summaryHeight=PaintImpact(v,pair,baseline,recommended);
        // Keep the comparison above the table on narrow layouts.
        int tableTop=columns?ShopTop:ShopTop+summaryHeight;
        shopTable.anchoredPosition=new Vector2(10,-tableTop);
        int previousCount=perPage;
        perPage=RowsPerPage(summaryHeight);
        if(reset || previousCount!=perPage) firstRow=visiblePlans.IndexOf(picked);
        firstRow=Math.Max(0,Math.Min(firstRow/perPage*perPage,(visiblePlans.Count-1)/perPage*perPage));
        filterName.text=shortlist?"显示全部":"只看提升";
        shopFilter.color=shortlist?Selected:Button;
        shopFilter.Edge=shortlist?Gold:Line;
        shopFilter.SetVerticesDirty();
        layoutName.text=small?"竖排":columns?"精简":"双栏";
        for(int i=0;i<buys.Length;i++)
        {
            bool active=i<perPage && firstRow+i<visiblePlans.Count;
            buys[i].gameObject.SetActive(active);
            if(!active) continue;
            var plan=visiblePlans[firstRow+i];
            bool chosen=plan==picked;
            bool best=plan==recommended;
            buys[i].color=chosen?(best?Selected:C(0x1E2D34)):i%2==0?Button:Panel;
            buys[i].Edge=chosen?(best?Gold:Blue):default(Color32);
            buys[i].SetVerticesDirty();
            string caption=plan==baseline?"持有最优":(string)plan["name"];
            route[i].rectTransform.sizeDelta=new Vector2(showReached?138:187,PlanPitch-2);
            route[i].text=ShopLines((best && plan!=baseline?"荐 ":"")+caption,showReached?11:13);
            route[i].fontSize=route[i].resizeTextMaxSize=route[i].text.Contains("\n")?12:14;
            route[i].fontStyle=average[i].fontStyle=best?FontStyle.Bold:FontStyle.Normal;
            route[i].color=best?Light:chosen?Blue:Body;
            reached[i].gameObject.SetActive(showReached);
            if(showReached) FitLine(reached[i],(int)plan["kills"]+"/"+(int)shopData["samples"]);
            double diff=Difference(baseline,plan);
            FitLine(average[i],damageOnly?Amount((long)plan["damage"]):((double)plan["mean"]).ToString("0.00"));
            FitLine(deltaLabel[i],plan==baseline?"—":GainText(diff,false));
            deltaLabel[i].color=diff>=.005 && (bool)plan["stable"]?Green:
                chosen && diff<=-.005?Orange:Soft;
        }
        int at=PlanTop+PlanPitch*Math.Min(perPage,visiblePlans.Count-firstRow);
        bool more=visiblePlans.Count>perPage;
        skipBack.gameObject.SetActive(more); skipForward.gameObject.SetActive(more);
        pageMark.gameObject.SetActive(more);
        if(more)
        {
            skipBack.rectTransform.anchoredPosition=new Vector2(0,-at-2);
            skipForward.rectTransform.anchoredPosition=new Vector2(270,-at-2);
            EnableButton(skipBack,backLabel,firstRow>0,Body);
            EnableButton(skipForward,forwardLabel,firstRow+perPage<visiblePlans.Count,Body);
            pageMark.rectTransform.anchoredPosition=new Vector2(80,-at-2);
            pageMark.text=(firstRow/perPage+1)+" / "+((visiblePlans.Count-1)/perPage+1);
            at+=30;
        }
        shopTable.sizeDelta=new Vector2(348,at);
        int tableBottom=tableTop+at;
        shopDivider.gameObject.SetActive(!columns);
        shopResult.anchoredPosition=new Vector2(10+right,columns?-45:-ShopTop);
        int top=columns?45+summaryHeight:tableBottom+2;
        if(PaintComparison(pair,true,ref top))
            comparison.anchoredPosition=new Vector2(10+right,comparison.anchoredPosition.y);
        BindOffers(offers);
        graphFrame.gameObject.SetActive(curves);
        if(curves)
        {
            top=PaintGraph(pair,top);
            graphFrame.rectTransform.anchoredPosition=new Vector2(10+right,graphFrame.rectTransform.anchoredPosition.y);
        }
        int footer=Math.Max(tableBottom+4,top+2);
        window.sizeDelta=new Vector2(W+right,footer+42);
        PaintTier(v,footer);
        shopTab.rectTransform.anchoredPosition=new Vector2(121,-footer);
        chartToggle.rectTransform.anchoredPosition=new Vector2(230+right,-footer);
        chartToggleName.text=curves?"收起曲线":"显示曲线";
        Place();
        return true;
    }
    private int PaintImpact(PveView v,PveView pair,JObject baseline,JObject recommended)
    {
        bool best=picked==recommended;
        string name=(string)picked["name"]??"";
        if(picked==baseline) name="持有最优 · "+name;
        string caption=ShopLines(name,18);
        shopSummary.fontSize=caption.Contains("\n")?13:18;
        FitLine(shopSummary,caption);
        shopSummary.color=best?Light:Blue;
        // A fast damage curve can hide lost control effects or fewer wins.
        string control=(string)picked["control"];
        string warning=string.IsNullOrEmpty(control)?"":"失去"+control;
        double diff=Difference(baseline,picked);
        if((bool?)picked["risk"]==true) warning=Append(warning,"参考胜场减少或效果未核实");
        else if(warning=="" && picked["offers"]!=null && !(bool)picked["stable"] &&
                diff>=.005) warning="提升不稳定";
        if(picked==baseline && filter>=0 && visiblePlans.Count==1)
            warning=(string)shopData["offers"][filter]["issue"]??(shortlist?"无稳定提升":"无可用站位");
        int extra=warning==""?0:warning.Contains("\n")?40:20;
        shopWarning.gameObject.SetActive(extra>0);
        shopWarning.rectTransform.sizeDelta=new Vector2(341,extra);
        shopWarning.text=warning;
        string gain=damageOnly?"30 秒伤害 "+(picked==baseline?Amount((long)baseline["damage"]):GainText(diff,false)):
            picked==baseline?"五档均时 "+((double)baseline["mean"]).ToString("0.00")+" 秒":
            Math.Abs(diff)<.005?"五档均时持平":"五档平均"+Distance(diff)+" 秒";
        FitLine(shopSteps,gain);
        shopSteps.color=diff<=-.005?Orange:warning=="" && diff>=.005?Green:Soft;
        bool hasSamples=v.TargetHp>0 && pair.Current.Samples>0;
        bool expandedShop=hasSamples && showShopDetail;
        shopDetail.gameObject.SetActive(hasSamples);
        detailName.text=expandedShop?"收起":"详情";
        shopMoves.gameObject.SetActive(expandedShop);
        FitLine(shopMoves,expandedShop?v.TargetHp+"～"+(2*v.TargetHp)+" 血 · 每档 "+pair.Current.Samples+" 场":"");
        shopMoves.rectTransform.anchoredPosition=new Vector2(3,-64-extra);
        int height=SummaryHeight+extra+(expandedShop?20:0);
        shopResult.sizeDelta=new Vector2(348,height);
        return height;
    }
    private static bool HasOffer(JObject row,int index)
    {
        var ids=row["offers"] as JArray;
        if(ids!=null) foreach(var id in ids) if((int)id==index) return true;
        return false;
    }
}
