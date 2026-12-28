// Compile the production plugin in the HUD test host. Simulate only the game
// boundary, transport and writer. No process or snapshot file is opened here.
using System;
using System.Collections.Generic;
using Newtonsoft.Json.Linq;

namespace BepInEx.Configuration
{
    public class ConfigEntry<T> { public T Value; }
    public class ConfigDescription { public ConfigDescription(string text, object validator) {} }
    public class AcceptableValueList<T> { public AcceptableValueList(params T[] values) {} }
    public class AcceptableValueRange<T> { public AcceptableValueRange(T min,T max) {} }
    public class ConfigFile
    {
        public ConfigEntry<T> Bind<T>(string section,string name,T value,object description)
            => new ConfigEntry<T> {Value=value};
    }
}
namespace BepInEx
{
    public class BepInPlugin : Attribute { public BepInPlugin(string id,string name,string version) {} }
    [AttributeUsage(AttributeTargets.Class,AllowMultiple=true)]
    public class BepInIncompatibility : Attribute { public BepInIncompatibility(string id) {} }
    public class BepInDependency : Attribute
    {
        public enum DependencyFlags { HardDependency }
        public BepInDependency(string id, DependencyFlags flags) {}
    }
    public class TestLogger
    {
        public void LogInfo(string message) {}
        public void LogWarning(string message) { throw new Exception(message); }
    }
    public class BaseUnityPlugin
    {
        public bool enabled=true;
        public bool isActiveAndEnabled => enabled;
        public TestLogger Logger=new TestLogger();
        public Configuration.ConfigFile Config=new Configuration.ConfigFile();
    }
    public class PluginInfo
    {
        public BaseUnityPlugin Instance=new BaseUnityPlugin();
        public PluginInfo Metadata => this;
        public string Version => "test";
    }
    public static class Paths { public static string BepInExRootPath => System.IO.Path.GetTempPath(); }
}
namespace BepInEx.Bootstrap
{
    public static class Chainloader
    {
        public static readonly Dictionary<string,PluginInfo> PluginInfos =
            new Dictionary<string,PluginInfo>{{"BazaarPlusPlus",new PluginInfo()}};
    }
}
namespace UnityEngine { public static class Application { public static bool isFocused => true; } }
namespace UnityEngine.InputSystem
{
    public enum Key { F9 }
    public class Keyboard
    {
        public static Keyboard current => null;
        public Keyboard this[Key key] => this;
        public bool wasPressedThisFrame => false;
    }
}
internal static class CoachSnapshot
{
    internal static JObject Frame;
    internal static int Captures;
    internal static bool InRun() => true;
    internal static JObject Capture() { ++Captures; return (JObject)Frame.DeepClone(); }
}
internal sealed class SnapshotWriter
{
    internal SnapshotWriter(string file) {}
    internal long Published { get; private set; }
    internal long Post(JObject frame,long captured,string session) => ++Published;
    internal string TakeError() => null;
    internal void Stop(int wait) {}
}
internal sealed class PveTransport
{
    internal JObject Next;
    internal int Requests;
    internal bool Stopped;
    internal PveTransport(RuntimePaths paths,string session) {}
    internal void Stop(int wait) { Stopped=true; }
    internal int ReviewRow, ReviewReport;
    internal void RequestRefresh(string key,int targetHp=0,int serial=0,int limit=0,int reviewRow=0,int reportId=0)
    { ++Requests; ReviewRow=reviewRow; ReviewReport=reportId; }
    internal JObject TakeLatest() { var packet=Next; Next=null; return packet; }
}
