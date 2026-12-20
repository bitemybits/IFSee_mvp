namespace IFSee.Sync { static class CaptureCommand { public static void CheckCancelled() {} } }
namespace Autodesk.Revit.Exceptions
{
 public class ApplicationException: Exception {}
 public class ArgumentException: ApplicationException {}
 public class InvalidObjectException: ApplicationException {}
 public class InternalException: ApplicationException {}
 public class InvalidOperationException: ApplicationException {}
 public class OperationCanceledException: ApplicationException {}
}
namespace Autodesk.Revit.DB
{
 enum ViewDetailLevel { Fine }
 enum WorksetKind { UserWorkset }
 enum CategoryType { Model }
 enum StorageType { Integer, String }
 enum AttachmentType { Overlay, Attachment }
 enum WallFunction { Exterior, Interior }
 enum BuiltInParameter { FIRE_RATING, ALL_MODEL_TYPE_MARK, ALL_MODEL_MARK, WALL_STRUCTURAL_SIGNIFICANT, FLOOR_PARAM_IS_STRUCTURAL }
 enum BuiltInCategory { OST_Walls,OST_Floors,OST_Doors,OST_Windows,OST_Columns,OST_StructuralColumns,OST_StructuralFraming,OST_Roofs,OST_Ceilings,OST_CurtainWallMullions,OST_CurtainWallPanels,OST_Furniture,OST_Casework,OST_Stairs,OST_StairsRuns,OST_StairsLandings,OST_StairsRailing,OST_Ramps,OST_PipeCurves,OST_PipeFitting,OST_DuctCurves,OST_DuctFitting,OST_DuctTerminal,OST_LightingFixtures,OST_PlumbingFixtures }
 class Disposable:IDisposable { public void Dispose() {} }
 class Options:Disposable { public ViewDetailLevel DetailLevel; public bool IncludeNonVisibleObjects, ComputeReferences; }
 class SolidOrShellTessellationControls:Disposable{ public double LevelOfDetail;}
 class Transform(double x=0,double y=0,double mx=1):Disposable {
    double X=>x; double Y=>y; double M=>mx;
    public XYZ Origin=>new(x,y,0);
    public XYZ BasisX=>new(mx,0,0); public XYZ BasisY=>new(0,1,0); public XYZ BasisZ=>new(0,0,1);
    public static Transform Identity=>new(); public bool HasReflection=>mx<0;
    public XYZ OfPoint(XYZ p)=>new(x+mx*p.X,y+p.Y,p.Z);
    public Transform Multiply(Transform t)=>new(x+mx*t.X,y+t.Y,mx*t.M);
 }
 class GeometryElement:List<GeometryObject>, IDisposable {public void Dispose() {}}
 class GeometryObject:Disposable{}
 class GeometryInstance:GeometryObject{
    public GeometryElement Symbol = new();
    public Transform Transform = new();
    public GeometryElement GetSymbolGeometry()=>Symbol;
 }
 record XYZ(double X,double Y,double Z);
 class Solid:GeometryObject{ public Faces Faces = new(); }
 class Faces:List<Face> { public int Size=>Count; public Face get_Item(int i)=>this[i]; }
 class Face { public bool NoColour=false; public ElementId MaterialElementId=>NoColour?throw new Autodesk.Revit.Exceptions.InvalidOperationException():new(0); public Mesh? Fallback = new(); public Mesh? Triangulate()=>Fallback; }
 static class SolidUtils { public static Func<TriangulatedSolidOrShell?> Tess = () => null; public static TriangulatedSolidOrShell? TessellateSolidOrShell(Solid s,SolidOrShellTessellationControls o)=>Tess(); }
 class TriangulatedSolidOrShell: Disposable { public List<Shell?> Children = []; public int ShellComponentCount=>Children.Count; public Shell? GetShellComponent(int n)=>Children[n]; }
 class Shell:Disposable { public XYZ[] V=[new(0,0,0),new(0,5,0),new(0,0,5)]; public Triangle? T=new(); public int VertexCount=>V.Length; public XYZ GetVertex(int n)=>V[n]; public int TriangleCount=>1; public Triangle? GetTriangle(int i)=>T; }
 class Triangle:Disposable { public int VertexIndex0 = 0; public int VertexIndex1=>1; public int VertexIndex2=>2; public int get_Index(int n)=>n; }
 class Mesh:GeometryObject{
   public int NumTriangles=>1; public List<XYZ> Vertices=>[new(0,0,0),new(1,0,0),new(0,1,0)];
   public ElementId MaterialElementId=>new(0); public Triangle get_Triangle(int i)=>new();
 }
 class Parameter { public bool HasValue=>true; public StorageType StorageType=>StorageType.String; public string AsString()=>"EI60"; public int AsInteger()=>1; }
 record ElementId(long Value);
 class Category{ public CategoryType CategoryType=>CategoryType.Model; public string Name=>"Walls"; public BuiltInCategory BuiltInCategory=>BuiltInCategory.OST_Walls; }
 record WorksetId(int Id);
 class Workset { public WorksetId Id=>new(1); public string Name="Docs"; public bool IsOpen=false; }
 class Element{
   public ElementId Id = new(0), LevelId = new(-1), Type = new(-1);
   public Guid VersionGuid { get; set; } = Guid.NewGuid();
   public string Name="A", UniqueId="A"; public Category Category=>new();
   public WorksetId WorksetId=new(1); public ElementId GetTypeId()=>Type;
   public Parameter? get_Parameter(BuiltInParameter p)=>p==BuiltInParameter.FIRE_RATING?new():null;
   public GeometryElement? geometry=null;
   public Exception? Failure;
   public int GeometryReads;
   public GeometryElement? get_Geometry(Options o) {
      GeometryReads++;
      return Failure is null ? geometry : throw Failure;
   }
 }
 class Wall:Element {}
 class Level:Element {}
 class Family:Element {}
 class ElementType:Element { public string FamilyName=>"Family"; }
 class WallType:ElementType { public WallFunction Function=>WallFunction.Interior; }
 class FamilyInstance:Element { public Element? Host { get; set; } }
 class Color { public byte Red=>99;public byte Green=>200;public byte Blue=>44; public bool IsValid=>true;}
 class Material:Element {public Color Value=new(); public Exception? ColorError; public Color Color=>ColorError is null ? Value : throw ColorError;}
 class Group:Element {}
 class AssemblyInstance:Element {}
 class SpatialElement:Element {}
 class RevitLinkInstance:Element {
   public Transform T=new(); public Document? Doc; public Document? GetLinkDocument()=>Doc;
   public Transform GetTransform()=>T;
 }
 class RevitLinkType:ElementType{ public bool IsNestedLink=false; public AttachmentType AttachmentType; }
 class FilteredElementCollector(Document d):Disposable{
   public FilteredElementCollector WhereElementIsNotElementType()=>this;
   public IEnumerable<Element> WhereElementIsViewIndependent()=>d.Elements.Where(e=>e is not ElementType);
 }
 class FilteredWorksetCollector(Document d):Disposable{public IEnumerable<Workset> OfKind(WorksetKind k)=>d.Worksets;}
 class DocumentVersion:Disposable{public Guid VersionGUID { get; set; } = Guid.NewGuid(); public int NumberOfSaves=>1;}
 class ModelPath { public string Name=""; public Guid GetModelGUID()=>Guid.Empty;public Guid GetProjectGUID()=>Guid.Empty;public bool ServerPath=false; }
 static class ModelPathUtils {public static string ConvertModelPathToUserVisiblePath(ModelPath p)=>p.Name;}
 class Document{
   public List<Element> Elements=new(); public List<Workset> Worksets=new(); public Element? GetElement(ElementId id)=>Elements.FirstOrDefault(e=>e.Id==id);
   public bool IsWorkshared=false, IsDetached=false, IsModelInCloud=false, IsModified=true;
   public string Title="Project", PathName="", Central="";
   static readonly ApplicationServices.Application App = new();
   public ApplicationServices.Application Application=>App; public Guid WorksharingCentralGUID=>throw new Exception("file based!");
   public ModelPath GetWorksharingCentralModelPath()=>new() {Name=Central};
   public ModelPath GetCloudModelPath()=>new();
   public Element ProjectInformation=>new() {UniqueId="ABC"};
   public DocumentVersion Version = new();
   public bool NoVersion; public static DocumentVersion GetDocumentVersion(Document d)=>d.NoVersion ? null! : d.Version;
 }
}
namespace Autodesk.Revit.DB.Events {
 class DocumentClosingEventArgs(Document doc):EventArgs { public Document Document=>doc; }
 class DocumentChangedEventArgs(Document doc,ElementId[] modified,ElementId[] added,ElementId[] deleted):EventArgs {
    public Document GetDocument()=>doc;
    public ICollection<ElementId> GetModifiedElementIds()=>modified;
    public ICollection<ElementId> GetAddedElementIds()=>added;
    public ICollection<ElementId> GetDeletedElementIds()=>deleted;
 }
}
namespace Autodesk.Revit.ApplicationServices {
 using DB;
 class Application {
    public string VersionNumber=>"2025";
    public event EventHandler<DB.Events.DocumentChangedEventArgs>? DocumentChanged;
    public event EventHandler<DB.Events.DocumentClosingEventArgs>? DocumentClosing;
    public void Close(Document document)=>DocumentClosing?.Invoke(this,new(document));
    public void Edit(Document document, ElementId[]? modified=null, ElementId[]? added=null, ElementId[]? deleted=null) =>
      DocumentChanged?.Invoke(this,new(document,modified??[],added??[],deleted??[]));
 }
}
