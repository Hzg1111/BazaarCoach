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
        internal string Name, Short, Tier, Enchant;
        internal bool Changed { get { return From != To; } }
        internal string Path
        {
            get
            {
                if (To < 0) return From + " → 收起";
                if (From < 0) return "仓库" + (Source < 0 ? "" : Source.ToString()) + " → " + To;
                return Changed ? From + " → " + To : From + " 格不动";
            }
        }
        internal string Caption
        {
            get
            {
                string full = Tier + Enchant;
                return (full.Length == 0 ? "" : full + " · ") + Name + "    " + Path;
            }
        }
    }

    internal readonly Card[] Before = new Card[Slots], After = new Card[Slots];
    internal int Start, End, Moved, Added, Removed;
    internal bool Changed { get { return Moved + Added + Removed != 0; } }
    internal string Summary;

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
        Card first=null, second=null;
        bool placed=false;
        foreach (var value in cards)
        {
            var item=value as JObject;
            if(item==null) return null;
            int id=Number(item["id"],0);
            if(id<=0 || !ids.Add(id)) return null;
            var card=new Card {
                Name=Label(item["name"]), Short=Label(item["short"]),
                Tier=Label(item["tier"]), Enchant=Label(item["enchant"]),
                From=Number(item["from"],-2), To=Number(item["to"],-2),
                Source=Number(item["source"],-1), Width=Number(item["width"],0)
            };
            if(card.Name.Length==0 || card.Short.Length==0 || card.Width<1 || card.Width>3 ||
               (card.From<0 && card.To<0) ||
               !Place(b.Before,card,card.From,b.Start,b.End) ||
               !Place(b.After,card,card.To,b.Start,b.End)) return null;
            placed |= card.To>=0;
            if(!card.Changed) continue;
            if(card.From<0) ++b.Added;
            else if(card.To<0) ++b.Removed;
            else ++b.Moved;
            if(first==null) first=card;
            else if(second==null) second=card;
        }
        if(!placed) return null;
        if(!b.Changed) b.Summary="悬停查看牌名和位置";
        else if(second==null) b.Summary=first.Caption;
        else if(b.Moved==2 && b.Removed+b.Added==0 && first.From==second.To && first.To==second.From)
            b.Summary="互换    "+first.Short+" "+first.From+"  ↔  "+second.Short+" "+second.From;
        else if(b.Moved==0 && b.Removed==1 && b.Added==1)
            b.Summary="收起 "+(first.To<0?first:second).Short+"    换入 "+(first.From<0?first:second).Short;
        else
        {
            var counts=new List<string>();
            if(b.Moved>0) counts.Add("移位 "+b.Moved);
            if(b.Removed>0) counts.Add("收起 "+b.Removed);
            if(b.Added>0) counts.Add("换入 "+b.Added);
            b.Summary=string.Join("   ·   ",counts.ToArray());
        }
        return b;
    }
}
