// Headless layout probes only. Text widths approximate the game's font.
// No screen, OS process, renderer or real Unity APIs.
using System;
using System.Collections.Generic;
using System.Linq;
namespace UnityEngine {
 public class Object { public static void DontDestroyOnLoad(Object o){} public static void Destroy(Object o){} }
 public class Texture:Object {public int width=60,height=90;}
 public class Sprite:Object {public Texture texture;public Rect rect;}
 public enum RenderTextureFormat { RGB111110Float, RGB565 }
 public class RenderTexture:Texture {
    public static RenderTexture active;
    public static int Live;
    public Texture Source;
    public RenderTextureFormat format;
    private bool created;
    public RenderTexture(int w,int h,int depth,RenderTextureFormat f){width=w;height=h;format=f;}
    public bool Create(){created=true;Live++;return true;}
    public bool IsCreated()=>created;
    public void Release(){if(created)Live--;created=false;}
 }
 public static class Graphics {
    public static int Blits;
    public static void Blit(Texture t,RenderTexture output){RenderTexture.active=output;output.Source=t;Blits++;}
 }
 public static class SystemInfo {
    public static bool Float=true, Packed=true;
    public static bool SupportsRenderTextureFormat(RenderTextureFormat f)=>f==RenderTextureFormat.RGB111110Float?Float:Packed;
 }
 public class Component:Object {public GameObject gameObject; public Transform transform=>gameObject.transform; }
 public class GameObject:Object {
    public bool activeSelf=true; public bool activeInHierarchy=>activeSelf && (transform.parent==null || transform.parent.gameObject.activeInHierarchy);
    public string name;
    public RectTransform transform;
    public List<Component> parts=new List<Component>();
    public static int Total;
    public GameObject(string n, params Type[] ignore){Total++;name=n; transform=new RectTransform{gameObject=this};}
    public T AddComponent<T>() where T:Component,new(){var v=new T{gameObject=this};parts.Add(v);return v;}
    public T GetComponent<T>() where T:Component=>parts.OfType<T>().FirstOrDefault();
    public void SetActive(bool flag){activeSelf=flag;}
 }
 public class Transform:Component {
    public Vector3 localScale=Vector3.one; public Transform parent; public List<Transform> children=new List<Transform>();
    public void SetParent(Transform p,bool world){parent?.children.Remove(this);parent=p;p?.children.Add(this);}
    public void SetAsLastSibling(){SetParent(parent,false);}
 }
 public class RectTransform:Transform {public Vector2 anchorMin,anchorMax,pivot,anchoredPosition,sizeDelta;public Rect rect=>new Rect{xMax=sizeDelta.x,yMax=sizeDelta.y};}
 public static class RectTransformUtility {
    public static bool ScreenPointToLocalPointInRectangle(RectTransform r,Vector2 pos,object camera,out Vector2 p) {p=pos;return true;}
 }
 public struct Vector2 {
    public float x,y; public Vector2(float a,float b){x=a;y=b;}
    public float sqrMagnitude=>x*x+y*y;
    public static Vector2 zero=>new Vector2(0f,0f);
    public static Vector2 operator +(Vector2 a,Vector2 b)=>new Vector2(a.x+b.x,a.y+b.y);
    public static Vector2 operator -(Vector2 a,Vector2 b)=>new Vector2(a.x-b.x,a.y-b.y);
    public static Vector2 operator /(Vector2 a,float g)=>new Vector2(a.x/g,a.y/g);
    public static Vector2 operator *(Vector2 a,float g)=>new Vector2(a.x*g,a.y*g);
    public static implicit operator Vector3(Vector2 a)=>new Vector3(a.x,a.y,0);
 }
 public struct Vector3 {
    public float x,y,z; public Vector3(float a,float b,float c=0){x=a;y=b;z=c;}
    public static Vector3 one=>new Vector3(1,1,1);
    public static Vector3 operator *(Vector3 a,float g)=>new Vector3(a.x*g,a.y*g,a.z*g);
 }
 public struct Rect {
    public float xMin,yMin,xMax,yMax;
    public Rect(float x,float y,float w,float h){xMin=x;yMin=y;xMax=x+w;yMax=y+h;}
    public float width=>xMax-xMin;public float height=>yMax-yMin; public Vector2 center=>new Vector2(width/2,height/2);
 }
 public static class Mathf {
    public const float PI=(float)Math.PI;public static float Sin(float a)=>(float)Math.Sin(a);public static float Cos(float a)=>(float)Math.Cos(a);
    public static float Min(float a,float b)=>Math.Min(a,b); public static float Max(float a,float b)=>Math.Max(a,b);
    public static float Abs(float a)=>Math.Abs(a); public static int RoundToInt(float a)=>(int)Math.Round(a); public static int CeilToInt(float a)=>(int)Math.Ceiling(a);
    public static float Clamp(float a,float l,float h)=>Math.Min(h,Math.Max(l,a));public static float Clamp01(float a)=>Clamp(a,0,1);
 }
 public struct Color32 {
    public byte r,g,b,a;
    public Color32(byte R,byte G,byte B,byte A){r=R;g=G;b=B;a=A;}
    public string Hex=>string.Format("#{0:X2}{1:X2}{2:X2}{3:X2}",r,g,b,a);
 }
 public struct Color { public Color32 value; public static implicit operator Color(Color32 c)=>new Color{value=c}; public static implicit operator Color32(Color c)=>c.value; public static Color Lerp(Color a,Color b,float m)=>m<.5f?a:b; }
 public enum FontStyle{Normal,Bold}
 public enum TextAnchor{MiddleLeft,MiddleRight,MiddleCenter,UpperLeft,UpperRight,LowerLeft,LowerRight}
 public enum HorizontalWrapMode{Overflow,Wrap}
 public enum VerticalWrapMode{Overflow,Truncate}
 public enum RenderMode{ScreenSpaceOverlay}
 public class Font:Object {public static int Created; public void RequestCharactersInTexture(string s, int size, FontStyle style){} public static Font CreateDynamicFontFromOSFont(string[] names,int size){Created++;return new Font();}}
 public class Canvas:Component {public float scaleFactor=1;public int sortingOrder;public RenderMode renderMode;}
 public class CanvasGroup:Component { public float alpha; }
 public static class Screen {public static int width=1920,height=1080;}
 public static class Time {public static float unscaledTime=1;}
 public struct TextGenerationSettings {public int fontSize; public bool resizeTextForBestFit;}
 public class TextGenerator {public float GetPreferredWidth(string value,TextGenerationSettings s)=>value.Sum(c=>c==' '?0.31f:c<128?.57f:1f)*s.fontSize;}
}
namespace UnityEngine.EventSystems {
 public class PointerEventData { public enum InputButton{Left,Right};public InputButton button;public bool dragging;public int clickCount;public Vector2 delta,position;public object pressEventCamera; }
 public interface IPointerClickHandler{} public interface IPointerEnterHandler{}public interface IPointerExitHandler{}public interface IPointerDownHandler{} public interface IPointerUpHandler{}public interface IDragHandler{}
}
namespace UnityEngine.UI {
 public class VertexHelper {
    public int currentVertCount;
    public void Clear(){currentVertCount=0;}
    public void AddVert(Vector3 p,Color32 c,Vector2 uv){
        if(float.IsNaN(p.x+p.y) || float.IsInfinity(p.x+p.y)) throw new Exception("Nonfinite vertex");
        currentVertCount++;
    }
    public void AddTriangle(int a,int b,int c){
        if(a<0 || b<0 || c<0 || Math.Max(a,Math.Max(b,c))>=currentVertCount) throw new Exception("Invalid vertex");
    }
 }
 public class MaskableGraphic:Component { public RectTransform rectTransform=>gameObject.transform; public Color color;public bool raycastTarget; public void SetVerticesDirty(){} protected virtual void OnPopulateMesh(VertexHelper v){} protected virtual void OnDisable(){} }
 public class RawImage:MaskableGraphic {public Texture texture;public Rect uvRect;}
 public class Image:MaskableGraphic {public Sprite sprite;public bool preserveAspect;}
 public class GraphicRaycaster:Component {}
 public class Text:MaskableGraphic {
    public Font font; public int fontSize,resizeTextMinSize,resizeTextMaxSize;public FontStyle fontStyle;
    public TextAnchor alignment;public bool supportRichText,resizeTextForBestFit;
    public HorizontalWrapMode horizontalOverflow; public VerticalWrapMode verticalOverflow;
    public string text; public float pixelsPerUnit=>1;public TextGenerator cachedTextGeneratorForLayout=new TextGenerator();
    public TextGenerationSettings GetGenerationSettings(Vector2 v)=>new TextGenerationSettings{fontSize=fontSize,resizeTextForBestFit=resizeTextForBestFit};
 }
}
internal class BppDock {
  public bool Slot(float now,float scale,int w,int h,out UnityEngine.Vector2 pos,out float side){pos=new UnityEngine.Vector2(1710,-45);side=52;return true;}
}
internal sealed class CardArtSource {
    internal static Func<string,int,string,UnityEngine.RenderTexture> FetchFrame;
    internal UnityEngine.RenderTexture LoadMonsterFrame(string id,int index,string tier)=>FetchFrame?.Invoke(id,index,tier);
    internal static Func<string,int,System.Threading.Tasks.Task<UnityEngine.Sprite>> FetchMonster;
    internal System.Threading.Tasks.Task<UnityEngine.Sprite> LoadMonster(string id,int index,out UnityEngine.Vector3 placement){
        placement=new UnityEngine.Vector3(.005f,.015f,2.74f);
        return FetchMonster?.Invoke(id,index);
    }
    internal static Func<string,System.Threading.Tasks.Task<UnityEngine.Texture>> Fetch;
    internal System.Threading.Tasks.Task<UnityEngine.Texture> Load(string id){return Fetch?.Invoke(id);}
}
