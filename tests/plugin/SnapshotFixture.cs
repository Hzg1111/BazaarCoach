using System.Collections.Generic;
using System.Reflection;
using Newtonsoft.Json;

// Minimal choice-page objects. The production Capture() still decides which
// fields, owners, counters and shop prices cross the snapshot boundary.
namespace BazaarGameClient.Domain.Models.Cards { }
namespace BazaarGameShared.Domain.Core { }
namespace BazaarGameShared.Domain.Core.Types { }
namespace TheBazaar
{
    sealed class Player
    {
        public string Hero = "Vanessa";
        public Dictionary<string,int> Attributes = new() {
            ["HealthMax"]=700, ["Level"]=5, ["Gold"]=12, ["Custom_4"]=0, ["Custom_1"]=91
        };
    }

    sealed class RunInfo { public Player Player = new(); public int Day=3, Hour=2; }
    sealed class Page
    {
        public string StateName="Encounter", CurrentEncounterId="shop";
        public string[] SelectionSet = { "shop" };
        public int RerollCost=2, RerollsRemaining=1;
    }
    sealed class Template { public string InternalName="Fixture"; }
    sealed class Item
    {
        public Player Owner=Data.Run.Player;
        public string InstanceId, Type="Item", Tier="Bronze", Section="Hand", LeftSocketId="Socket_0";
        public string Size="Small", TemplateId="fixture";
        public Template Template=new();
        public Dictionary<string,int> Attributes = new();
        public string[] Tags={ "Weapon" };
        public string GetEnchantment() => "None";
    }
    static class Data
    {
        public static RunInfo Run = new();
        public static Page CurrentState = new();
        public static Dictionary<string,Item> Entities = new();
    }

    public static class SnapshotFixture
    {
        public static string Capture()
        {
            var active = new Item { InstanceId="active" };
            var fields = (HashSet<string>)typeof(CoachSnapshot).GetField("CardStats",
                BindingFlags.NonPublic | BindingFlags.Static).GetValue(null);
            foreach (var name in fields) active.Attributes[name]=0;
            for (int i=1;i<=12;i++) active.Attributes["Quest_"+i]=i;
            active.Attributes["SellPrice"]=0;
            active.Attributes["DamageAmount"]=37;
            active.Attributes["AmmoMax"]=2;
            active.Attributes["BuyPrice"]=99;
            active.Attributes["Custom_1"]=987;
            Data.Entities["active"]=active;
            Data.Entities["missing"]=new Item { InstanceId="missing", Section="Stash" };
            Data.Entities["shop"]=new Item { InstanceId="shop", Owner=null, Section="Shop",
                Attributes=new() { ["BuyPrice"]=3, ["SellPrice"]=44 } };
            Data.Entities["skill"]=new Item { InstanceId="skill", Type="Skill", Section="",
                Template=new Template { InternalName="Inexorable" }, Attributes=new() { ["Custom_1"]=0 } };
            return CoachSnapshot.Capture().ToString(Formatting.None);
        }
    }
}
