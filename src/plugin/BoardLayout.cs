using System;
using System.Collections.Generic;
using Newtonsoft.Json.Linq;

// Keep references to the same item on both boards. Names and art can be
// identical, including on a swap with a different copy from the stash.
internal sealed class BoardLayout
{
    internal const int Slots = 10;
    internal sealed class Card
    {
        internal int From, To, Width, Source;
        internal int CdBefore, CdAfter, HitBefore, HitAfter;
        internal bool Purchased;
        internal string Change
        {
            get
            {
                var fmt=System.Globalization.CultureInfo.InvariantCulture;
                string cd=CdBefore==CdAfter?"":"冷却 "+(CdBefore/1000d).ToString("0.##",fmt)+"→"+
                            (CdAfter/1000d).ToString("0.##",fmt)+"秒";
                string hit=HitBefore==HitAfter?"":"伤害 "+HitBefore+"→"+HitAfter;
                return cd.Length==0?hit:hit.Length==0?cd:cd+"  "+hit;
            }
        }
        internal string Name, Short, Tier, Enchant, Template;
        internal bool Changed { get { return From != To; } }
        internal string Caption
        {
            get
            {
                string full = Tier + Enchant;
                return (full.Length == 0 ? "" : full + " · ") + Name +
                    (Width==1?"   第 "+To+" 格":"   第 "+To+"–"+(To+Width-1)+" 格");
            }
        }
    }

    internal readonly Card[] Before = new Card[Slots], After = new Card[Slots];
    internal int Start, End;
    internal bool Changed { get; private set; }

    private static bool Place(Card[] board, Card card, int left, int start, int end)
    {
        if (left == -1) return true;
        if (left < start || left > end || left + card.Width > end + 1) return false;
        for (int i=left; i<left+card.Width; i++)
        {
            if (board[i] != null) return false;
            board[i] = card;
        }
        return true;
    }

    private static string Label(JToken value)
    {
        return value != null && value.Type == JTokenType.String
            ? ((string)value).Replace('\n',' ').Replace('\r',' ').Trim() : "";
    }

    private static int Number(JToken value, int fallback)
    {
        int n;
        return value != null && value.Type == JTokenType.Integer && int.TryParse(value.ToString(),out n)
            ? n : fallback;
    }

    // Legacy reports and an incomplete layout keep using the full text board.
    internal static BoardLayout Read(JArray cards, JObject packet)
    {
        if (cards == null || cards.Count == 0 || cards.Count > 2*Slots) return null;
        var b = new BoardLayout {
            Start = Number(packet["boardStart"],0), End = Number(packet["boardEnd"],Slots-1)
        };
        if (b.Start<0 || b.End>=Slots || b.End<b.Start) return null;
        var ids = new HashSet<int>();
        bool placed=false;
        foreach (var value in cards)
        {
            var item=value as JObject;
            if(item==null) return null;
            int id=Number(item["id"],0);
            if(id<=0 || !ids.Add(id)) return null;
            Guid template;
            var card=new Card {
                Template=Guid.TryParseExact(Label(item["template"]), "D", out template) &&
                         template!=Guid.Empty ? template.ToString("D") : "",
                Name=Label(item["name"]), Short=Label(item["short"]),
                Tier=Label(item["tier"]), Enchant=Label(item["enchant"]),
                From=Number(item["from"],-2), To=Number(item["to"],-2),
                CdBefore=Number(item["cdBefore"],0), CdAfter=Number(item["cdAfter"],0),
                HitBefore=Number(item["hitBefore"],0), HitAfter=Number(item["hitAfter"],0),
                Purchased=(bool?)item["purchased"]==true,
                Source=Number(item["source"],-1), Width=Number(item["width"],0)
            };
            if(card.Name.Length==0 || card.Short.Length==0 || card.Width<1 || card.Width>3 ||
               (card.From<0 && card.To<0) ||
               !Place(b.Before,card,card.From,b.Start,b.End) ||
               !Place(b.After,card,card.To,b.Start,b.End)) return null;
            placed |= card.To>=0;
            b.Changed |= card.Changed;
        }
        return placed ? b : null;
    }
}
