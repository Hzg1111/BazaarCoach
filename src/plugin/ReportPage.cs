using Newtonsoft.Json.Linq;

// The explicit request belongs to the encounter seen on the input frame.
// Never change that identity when a later snapshot supersedes an older write.
internal sealed class ReportPage
{
    private readonly JToken run, state, hero;
    private readonly JObject[] choices;
    private JObject pending, confirmed, measured, latest;
    private int measuredReport;

    // The latest capture and the input of a successful simulation are
    // different when cards move during a run, or a manual retry fails.
    internal void Observe(JObject frame) { latest = frame; }
    internal bool Changed { get { return latest != null && !SameBoard(latest); } }
    internal void Commit(int reportId)
    {
        if (reportId <= measuredReport || confirmed == null) return;
        measured = confirmed;
        measuredReport = reportId;
    }
    internal bool SameBoard(JObject frame)
    {
        return measured != null && JToken.DeepEquals(measured,frame);
    }

    // A move can change sockets first and deliver the resulting aura attributes
    // on the next server update. Only explicit simulations use this check.
    internal bool Reading { get { return pending != null; } }
    internal void BeginRead(JObject frame) { pending = frame; }
    internal bool ConfirmRead(JObject frame)
    {
        if (pending == null || !Matches(frame)) return false;
        bool same = JToken.DeepEquals(pending, frame);
        if (same) confirmed = frame;
        pending = same ? null : frame;
        return same;
    }

    private ReportPage(JObject frame, JObject[] offered)
    {
        run = frame["run"];
        state = frame["state"];
        hero = frame["player"]["hero"];
        choices = offered;
    }

    private static JObject Find(JArray cards, string id)
    {
        foreach (JObject card in cards)
            if ((string)card["id"] == id) return card;
        return null;
    }

    internal static ReportPage Bind(JObject frame)
    {
        var selected = frame?["state"]?["selection"] as JArray;
        var cards = frame?["cards"] as JArray;
        if (selected == null || selected.Count == 0 || cards == null ||
            frame["run"] == null || frame["player"]?["hero"] == null) return null;
        var offered = new JObject[selected.Count];
        for (int i = 0; i < selected.Count; ++i)
        {
            offered[i] = Find(cards, (string)selected[i]);
            if (offered[i] == null) return null;
        }
        return new ReportPage(frame, offered);
    }

    internal bool Matches(JObject frame)
    {
        var cards = frame?["cards"] as JArray;
        if (cards == null || !JToken.DeepEquals(run, frame["run"]) ||
            !JToken.DeepEquals(state, frame["state"]) ||
            !JToken.DeepEquals(hero, frame["player"]?["hero"])) return false;
        foreach (var old in choices)
        {
            var card = Find(cards, (string)old["id"]);
            if (card == null || !JToken.DeepEquals(old["template"], card["template"]) ||
                !JToken.DeepEquals(old["type"], card["type"]) ||
                ((string)old["type"]=="CombatEncounter" && !JToken.DeepEquals(old["tier"],card["tier"])))
                return false;
        }
        return true;
    }

    // Bridge rows use the original one-based SelectionSet index. They can be
    // sparse and are usually transmitted in 3,1,2 order. Never identify a
    // choice by its translated name, combat preset, or shared illustration.
    internal void BindPortraits(PveView view)
    {
        if(view.IsFormation || !view.IsPage) return;
        foreach(var row in view.Rows)
        {
            if(row==null) continue;
            row.EncounterTemplate=row.EncounterTier=null;
            if(row.Number<1 || row.Number>choices.Length) continue;
            var choice=choices[row.Number-1];
            System.Guid id;
            if((string)choice["type"]=="CombatEncounter" &&
               System.Guid.TryParseExact((string)choice["template"],"D",out id) && id!=System.Guid.Empty)
            {
                row.EncounterTemplate=id.ToString("D");
                row.EncounterTier=(string)choice["tier"];
            }
        }
    }
}
