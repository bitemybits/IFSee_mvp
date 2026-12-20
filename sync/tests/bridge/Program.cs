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

  // Simulate the service accepting each completed inventory and writing its receipt.
  var rootPath=Path.Combine(tmp.FullName,"repeat");
  var receipts=Directory.CreateDirectory(Path.Combine(rootPath,"data","capture-base"));
  var type=new WallType{Id=new(21),UniqueId="T"};
  var first=Wall(11); first.Type=type.Id; first.UniqueId="A";
  var second=Wall(12); second.UniqueId="B";
  var model=new Document{PathName="Incremental.rvt",Elements={first,second,type}};
  string receipt=Path.Combine(receipts.FullName,ModelInfo.Identity(model).Id+".txt");
  int captureNumber=0;
  Dictionary<string,JsonElement> Sync(bool cuda=false) {
    if (Snapshot.Submit(model,rootPath,(_,_)=>false,out string error,cuda)!=QueueOutcome.Queued)
        throw new Exception(error);
    string job=Directory.GetDirectories(Path.Combine(rootPath,"inbox"),"*.ready").Single();
    var header=JsonSerializer.Deserialize<JsonElement>(File.ReadAllText(Path.Combine(job,"meta.json")));
    var initial=JsonSerializer.Deserialize<JsonElement>(File.ReadAllText(Path.Combine(job,"header.json")));
    foreach (var info in new[]{initial,header})
      if (info.TryGetProperty("ifcBackend",out var mode)!=cuda || (cuda && mode.GetString()!="cuda"))
        throw new Exception("Wrong backend on this capture");
    var spool=new FileInfo(Path.Combine(job,"elements.ndjson"));
    var rows=File.ReadLines(spool.FullName).Select(line=>JsonSerializer.Deserialize<JsonElement>(line))
      .ToDictionary(r=>r.GetProperty("key").GetString()!);
    var reused=rows.Values.Count(r=>r.TryGetProperty("reuse",out var flag) && flag.GetBoolean());
    if (header.GetProperty("captureBytes").GetInt64()!=spool.Length ||
        header.GetProperty("captureCount").GetInt32()!=rows.Count ||
        header.GetProperty("captureReused").GetInt32()!=reused ||
        header.GetProperty("captureId").GetString()!=Path.GetFileNameWithoutExtension(job) ||
        header.GetProperty("format").GetInt32()!=(reused>0?2:1) ||
        (reused>0 && header.GetProperty("captureBase").GetString()!=File.ReadAllText(receipt)))
      throw new Exception("Invalid capture envelope");
    File.WriteAllText(receipt,header.GetProperty("captureId").GetString()!);
    if (++captureNumber<=2 && Environment.GetEnvironmentVariable("IFSEE_TEST_SPOOL") is {Length:>0} dir)
      Directory.Move(job,Path.Combine(Directory.CreateDirectory(dir).FullName,Path.GetFileName(job)));
    else Directory.Delete(job,true);
    return rows;
  }
  Check(Sync().Values.All(r=>r.GetProperty("vertices").GetArrayLength()>0),"first sync reads all geometry");
  var repeated=Sync();
  Check(first.GeometryReads==1 && second.GeometryReads==1 && repeated.Values.All(r=>
      r.GetProperty("reuse").GetBoolean() && !r.TryGetProperty("vertices",out _) &&
      !r.TryGetProperty("indices",out _) && r.GetProperty("properties").GetProperty("Category").GetString()=="Walls"),
      "acknowledged repeat sends metadata and never opens unchanged geometry");
  model.Application.Edit(model,modified:[first.Id]); // Unsaved edit, VersionGuid deliberately unchanged.
  first.geometry=new(){new Mesh()};
  var edited=Sync();
  Check(first.GeometryReads==2 && second.GeometryReads==1 && edited["A"].GetProperty("vertices")[0].GetDouble()==0,
      "in-session edit only reads the dirty occurrence");
  first.VersionGuid=Guid.NewGuid();
  second.Name="Re-read metadata";
  var versioned=Sync();
  Check(versioned["A"].TryGetProperty("vertices",out _) && versioned["B"].GetProperty("reuse").GetBoolean() &&
        versioned["B"].GetProperty("name").GetString()==second.Name,"version change invalidates the mesh while reused metadata stays fresh");
  model.Application.Edit(model,modified:[type.Id]);
  Check(Sync()["A"].TryGetProperty("vertices",out _),"type edit refreshes its instance");
  first.UniqueId="C";
  Check(Sync()["C"].TryGetProperty("vertices",out _),"numeric ID reuse does not alias an old UID");
  var added=Wall(13); added.UniqueId="D";
  model.Elements.Remove(second);
  model.Elements.Add(added);
  model.Application.Edit(model,added:[added.Id],deleted:[second.Id]);
  var changed=Sync();
  Check(changed.Count==2 && !changed.ContainsKey("B") && changed["D"].TryGetProperty("vertices",out _),
      "inventory reflects additions and deletions");
  foreach (Exception fault in new Exception[]{new OperationCanceledException(),new IOException()}) {
    model.Application.Edit(model,modified:[added.Id]);
    added.Failure=fault;
    var result=Snapshot.Submit(model,rootPath,(_,_)=>false,out _);
    added.Failure=null;
    Check(result==(fault is IOException ? QueueOutcome.Failed : QueueOutcome.Cancelled) &&
          Sync()["D"].TryGetProperty("vertices",out _),"dirty occurrence survives "+result);
  }
  File.Delete(receipt);
  Check(Sync().Values.All(r=>r.TryGetProperty("vertices",out _)),"missing service receipt forces a full capture");
  File.WriteAllText(receipt,Guid.NewGuid().ToString("N"));
  Check(Sync().Values.All(r=>r.TryGetProperty("vertices",out _)),"different receipt cannot authorize reuse");
  string force=Path.Combine(rootPath,"force-full.flag");
  File.WriteAllText(force,"");
  Check(Sync().Values.All(r=>r.TryGetProperty("vertices",out _)),"forced capture bypasses acknowledged geometry");
  File.Delete(force);
  first.VersionGuid=Guid.Empty;
  Check(Sync()["C"].TryGetProperty("vertices",out _) && Sync()["C"].TryGetProperty("vertices",out _),
      "unknown element version is never a match");
  first.VersionGuid=Guid.NewGuid();
  Sync();
  var insert=new FamilyInstance{Id=new(19),UniqueId="Door",Host=first,geometry=new(){new Mesh()}};
  model.Elements.Add(insert);
  model.Application.Edit(model,added:[insert.Id]);
  var opening=Sync();
  Check(opening["C"].TryGetProperty("vertices",out _) && opening["D"].GetProperty("reuse").GetBoolean(),
      "new insert refreshes its host even when the host is visited first");
  model.Application.Edit(model,modified:[first.Id]);
  Check(Sync()["Door"].TryGetProperty("vertices",out _),"host change invalidates its insert");
  model.Application.Edit(model,modified:[type.Id]);
  Check(Sync()["Door"].TryGetProperty("vertices",out _),"host type change invalidates its insert");
  insert.Host=added;
  model.Application.Edit(model,modified:[insert.Id]);
  Check(Sync().Values.All(r=>r.TryGetProperty("vertices",out _)),"rehosting invalidates previous and new hosts");
  model.Elements.Remove(insert);
  model.Application.Edit(model,deleted:[insert.Id]);
  Check(Sync()["D"].TryGetProperty("vertices",out _),"deleted insert invalidates former host");
  var linked=new Document{PathName="Linked.rvt",IsModified=false,Elements={Wall(1)}};
  Link(model,8,linked,new(3));
  Sync();
  Check(Sync().Values.All(r=>r.GetProperty("reuse").GetBoolean()),"stable loaded link is reused");
  ((RevitLinkInstance)model.GetElement(new(8))!).T=new(-7,0,-1);
  var moved=Sync().Values.Single(r=>r.GetProperty("source").GetString()!="");
  Check(moved.GetProperty("vertices")[0].GetDouble()==-2.4384 && moved.GetProperty("indices")[1].GetInt32()==2,
      "changed link placement invalidates the old mesh and preserves reflection");
  linked.Version.VersionGUID=Guid.NewGuid();
  Check(Sync().Values.Single(r=>r.GetProperty("source").GetString()!="").TryGetProperty("vertices",out _),
      "linked revision change invalidates its cached meshes");
  var workset=new Workset();
  linked.IsWorkshared=true;
  linked.Worksets.Add(workset);
  Sync();
  workset.IsOpen=true;
  Check(Sync().Values.Single(r=>r.GetProperty("source").GetString()!="").TryGetProperty("vertices",out _),
      "changed workset visibility invalidates linked geometry");
  linked.IsModified=true;
  Check(Sync().Values.Single(r=>r.GetProperty("source").GetString()!="").TryGetProperty("vertices",out _),
      "unsaved linked document reads fresh geometry");
  ((RevitLinkInstance)model.GetElement(new(8))!).Doc=null;
  Check(Sync().Values.All(r=>r.GetProperty("source").GetString()==""),"unloaded link drops all linked rows");
  model.Application.Close(model);
  Check(Sync().Values.All(r=>r.TryGetProperty("vertices",out _)),"document closing retires the previous cache");
  Check(Sync(cuda:true).Values.All(r=>r.GetProperty("reuse").GetBoolean()),
      "Sync CUDA reuses the same confirmed geometry as Sync");
  Check(Sync().Values.All(r=>r.GetProperty("reuse").GetBoolean()),"regular Sync clears the per-job CUDA choice");
  File.Delete(receipt);
  Check(Sync(cuda:true).Values.All(r=>r.TryGetProperty("vertices",out _)),"full CUDA capture sets both job headers");
} finally {tmp.Delete(true);}
