using Autodesk.Revit.DB;
using IFSee.Sync;
using System.Text.Json;
void Check(bool value,string label){ if(!value)throw new Exception(label); Console.WriteLine("OK "+label); }
Document host = new(){IsWorkshared=true,PathName="Local_1.rvt",Central="fs/CENTRAL.rvt",Worksets={new Workset()}};
Document local = new(){IsWorkshared=true,PathName="Local_2.rvt",Central="fs/central.RVT"};
Check(ModelInfo.Identity(host)==ModelInfo.Identity(local),"file based central keys shared despite different local path");
local.IsDetached=true;
Check(ModelInfo.Identity(host)!=ModelInfo.Identity(local),"detached key distinct");
Check(ModelInfo.Identity(local)==ModelInfo.Identity(local),"detached session identity stable");
Document a=new(){PathName="L1.rvt"}, b=new(){PathName="L2.rvt"},c=new(){PathName="ignored.rvt"};
var triangle = new GeometryInstance{ Transform=new(1,0), Symbol={ new Mesh() } };
Element Wall(int id)=>new Wall {Id=new(id),UniqueId="sameUID",geometry=new(){triangle}};
host.Elements.Add(Wall(1)); a.Elements.Add(Wall(1)); b.Elements.Add(Wall(1)); c.Elements.Add(Wall(1));
void Link(Document h,int id,Document? ch,Transform tr,bool overlay=false)
{
 h.Elements.Add(new RevitLinkType { Id=new(100+id), AttachmentType=overlay?AttachmentType.Overlay:AttachmentType.Attachment});
 h.Elements.Add(new RevitLinkInstance {Id=new(id),UniqueId=$"link{id}",Doc=ch,T=tr, Type=new(100+id)});
}
Link(host,2,a,new(10,0),true);
Link(host,3,a,new(-10,0,-1));
Link(host,4,null,new());
Link(a,5,b,new(2,7));
Link(a,6,c,new(999),true);
using var capture=new Capture(); using var stream=new MemoryStream();
capture.Read(host,stream);
Check(capture.Count==5,"one host, two placements, two attachments; nested overlay omitted");
Check(capture.Links.Count==5,"unloaded link recorded");
Check(capture.Warnings.Count==2,"closed workset and unloaded link warnings");
File.WriteAllBytes("elements.ndjson",stream.ToArray());
var meta=ModelInfo.Header(host,DateTimeOffset.UtcNow);
meta["warnings"]=capture.Warnings;meta["links"]=capture.Links;meta["captureSeconds"]=0.8;
File.WriteAllText("meta.json",JsonSerializer.Serialize(meta));

Solid solid = new(){Faces={new Face(){NoColour=true}}};
MeshBuilder Read(GeometryObject item, Transform? t=null) {
 var builder=new MeshBuilder();
 builder.Append(new(){item}, t??new(), new());
 return builder;
}
void Throws<T>(Action action, string label) where T : Exception {
 try { action(); throw new Exception("Unexpected success: "+label); }
 catch(T) { Check(true,label); }
}
var expected = Read(new Mesh());
var onlyFallback = Read(solid);
Check(onlyFallback.FellBack && onlyFallback.Indices.Count==3 && onlyFallback.Material is null,"null shell fallback, optional material unavailable");
foreach(var broken in new Shell?[]{null,new(){T=null},new(){V=[null!,new(0,0,0),new(1,0,1)]},new(){V=[new(0,0,double.NaN),new(0,0,0),new(1,0,1)]},new(){T=new(){VertexIndex0=-1}},new(){T=new(){VertexIndex0=3}},new(){T=new(){VertexIndex0=1}}}) {
 SolidUtils.Tess=()=>new(){Children=[new Shell(), broken]};
 var builder = Read(new Mesh()); builder.Append(new(){solid},new(),new());
 Check(builder.FellBack && builder.Vertices.SequenceEqual(expected.Vertices) && builder.Indices.SequenceEqual(expected.Indices.Concat(expected.Indices)), "late malformed shell rolled back, preceding mesh intact");
}
SolidUtils.Tess=()=>new(){Children=[new Shell()]};
var valid=Read(solid);
Check(!valid.FellBack && valid.Indices.Count==3,"valid shell retained");
var nested = new GeometryInstance(){Transform=new(1,0), Symbol={new GeometryInstance(){Transform=new(3,4),Symbol={new Mesh()}}}};
var placed=Read(nested,new(9,1,-1));
Check(placed.Indices.SequenceEqual((int[])[0,2,1]) && placed.Vertices[0]==1.524 && placed.Vertices[1]==1.524,"mirror parity and translation composition");
SolidUtils.Tess=()=>throw new Autodesk.Revit.Exceptions.InvalidOperationException();
Check(Read(solid).FellBack,"unsupported shell falls back");
solid.Faces.Add(new(){Fallback=null});
Throws<InvalidDataException>(()=>Read(solid),"null second face triangulation fails whole element");
Throws<InvalidDataException>(()=>Read(new GeometryInstance(){Symbol=null!}),"null symbol error");
Throws<InvalidDataException>(()=>Read(new GeometryInstance(){Transform=null!}),"null placement error");
Throws<InvalidDataException>(()=>Read(null!),"null item error");
SolidUtils.Tess=()=>throw new Autodesk.Revit.Exceptions.OperationCanceledException();
Throws<Autodesk.Revit.Exceptions.OperationCanceledException>(()=>Read(solid),"API cancellation propagated");
SolidUtils.Tess=()=>throw new OperationCanceledException();
Throws<OperationCanceledException>(()=>Read(solid),"user cancellation propagated");
SolidUtils.Tess=()=>throw new OutOfMemoryException();
Throws<OutOfMemoryException>(()=>Read(solid),"OOM propagated");
SolidUtils.Tess=()=>throw new NullReferenceException();
Throws<NullReferenceException>(()=>Read(solid),"programming bug propagated");

// Exercise the same publication and cleanup logic as the add-in, with fake API handles.
SolidUtils.Tess=()=>null;
var tmp=Directory.CreateTempSubdirectory("IFSee-capture-");
try {
  (QueueOutcome outcome,string message,string log,string[] ready) Submit(Document d, bool? accept=null) {
    string root=Path.Combine(tmp.FullName,Guid.NewGuid().ToString("N"));
    var result=Snapshot.Submit(d,root,(n,path)=>{
        if(accept is null || n!=1 || !File.Exists(path)) throw new Exception("Unexpected review");
        return accept.Value;
    },out string msg);
    string inbox=Path.Combine(root,"inbox");
    if (Directory.GetDirectories(inbox,"*.partial").Length!=0) throw new Exception("Leaked partial directory");
    string log=File.ReadAllText(Directory.GetFiles(Path.Combine(root,"diagnostics"),"capture-*.log").Single());
    return (result,msg,log,Directory.GetDirectories(inbox,"*.ready"));
  }
  var optional=Wall(1);
  optional.LevelId=null!; optional.Type=null!; optional.WorksetId=null!;
  var material=new Material{Id=new(0),Value=null!};
  var sample=new Document{Elements={optional,material},PathName="Example.rvt",NoVersion=true,IsWorkshared=true, Worksets={new()}};
  var ok=Submit(sample);
  Check(ok.outcome==QueueOutcome.Queued && ok.ready.Length==1 && ok.log.Contains("QUEUED") &&
         File.ReadAllLines(Path.Combine(ok.ready[0],"elements.ndjson")).Length==1,"null material color, type, level, workset and document version retain geometry");
  material.ColorError=new NullReferenceException("color read");
  var color=Submit(sample);
  Check(color.outcome==QueueOutcome.Queued && color.log.Contains("OPTIONAL | material color") && color.log.Contains("optionalErrors=1"),"optional property failure logged, mesh kept");
  material.ColorError=null;
  var noColorId=Submit(new Document{Elements={new Wall{Id=new(55),geometry=new(){new Solid{Faces={new Face{NoColour=true}}}}}}});
  Check(noColorId.outcome==QueueOutcome.Queued && noColorId.log.Contains("OPTIONAL | material ID"),"missing material ID reported without dropping tessellated element");
  var broken=new Document{PathName="bad.rvt",Elements={new Wall{Id=new(47831),Failure=new NullReferenceException("geometry read")}}};
  Link(sample,7,broken,new());
  var cancelled=Submit(sample,false);
  Check(cancelled.outcome==QueueOutcome.Cancelled && cancelled.ready.Length==0 && cancelled.log.Contains("CANCELLED at review"),"declining incomplete capture publishes nothing");
  Check(cancelled.log.Contains("read geometry | host/7 | element 47831 | OST_Walls") && cancelled.log.Contains("System.NullReferenceException") && cancelled.log.Contains("get_Geometry"),"durable stack, link instance, element, category and stage");
  var accepted=Submit(sample,true);
  Check(accepted.outcome==QueueOutcome.Queued && accepted.ready.Length==1 &&
        File.ReadAllText(Path.Combine(accepted.ready[0],"meta.json")).Contains("47831"),"explicitly approved incomplete snapshot includes omission warning");
  var empty=Submit(broken);
  Check(empty.outcome==QueueOutcome.Failed && empty.ready.Length==0 && empty.log.Contains("FAILED") && empty.message.Contains("capture-"),"empty capture never publishes and keeps diagnostic");
  var badPlacement=new Document{PathName="host.rvt",Elements={Wall(8)}};
  Link(badPlacement,8+1,a,null!);
  var missing=Submit(badPlacement,false);
  Check(missing.outcome==QueueOutcome.Cancelled && missing.log.Contains("link transform") && missing.ready.Length==0,"missing placement cannot silently move a linked model to the origin");
  foreach (var err in new Exception[]{new Autodesk.Revit.Exceptions.OperationCanceledException(), new OperationCanceledException(),new IOException("disk failure")}) {
    var failed=Submit(new Document{Elements={Wall(1),new Wall{Id=new(33),Failure=err}}});
    Check(failed.outcome==(err is IOException ? QueueOutcome.Failed : QueueOutcome.Cancelled) && failed.ready.Length==0 && failed.log.Contains("element 33"),"no queue on "+err.GetType().FullName);
  }
  using var badOutput=new MemoryStream(Array.Empty<byte>(),false);
  using var writer=new Capture();
  Throws<NotSupportedException>(()=>writer.Read(host,badOutput),"output stream failure propagates");
} finally {tmp.Delete(true);}
