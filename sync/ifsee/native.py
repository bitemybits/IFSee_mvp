"""Pinned native IfcOpenShell adapter. Always run in a child process.

Only the staging copy is writable. No STEP input is needed. An interrupted
transaction can be discarded without touching a published revision.
"""
from __future__ import annotations

import gc
import json
import os
import sys
import time
from functools import cache
from pathlib import Path

import ifcopenshell as ifc
from .capture import encode, gid, digest
from .fields import props, value_type

VERSION = "0.9.0.post1"
FT_ROCKSDB = 3  # ifcopenshell::filetype in the pinned native wheel


def require(cond, message):
    if not cond:
        raise ValueError(message)


def progress(stage, phase, total=None):
    """Send bounded, stage-local progress on the private worker pipe.

    done counts completed elements. The optional label is for the next one.
    A failed notification must never invalidate the snapshot.
    """
    enabled = os.environ.get("IFSEE_PROGRESS") == "1" and sys.stdout is not None
    next_at = 0.

    def update(done=0, item=None, *, force=False):
        nonlocal next_at, enabled
        if not enabled:
            return
        now = time.monotonic()
        if not force and now < next_at:
            return
        detail = None
        if item is not None:
            if callable(item):
                item = item()
            label = item.get("name") or item.get("type") or item.get("uid") or ""
            detail = " · ".join(filter(None, (item.get("ifcClass"), label)))[:160]
        try:
            print("IFSEE " + json.dumps(dict(stage=stage, phase=phase, done=done,
                  total=total, detail=detail), ensure_ascii=True), flush=True)
        except (OSError, ValueError):
            enabled = False
        next_at = now + .35

    update()
    return update


def new_store(path):
    if path.exists():
        raise ValueError("Database già presente")
    # SWIG's public __init__ hides this overload. Fail closed on other versions.
    wrapper = ifc.ifcopenshell_wrapper
    native = wrapper._ifcopenshell_wrapper
    m = wrapper.file.__new__(wrapper.file)
    native.file_swiginit(m, native.new_file(ifc.schema_by_name("IFC4"), FT_ROCKSDB, str(path)))
    require(m.storage is not None and (path/"CURRENT").is_file(), "RocksDB non disponibile")
    m.header.file_description.description = ("IFSee Sync - IFC4 tessellated model",)
    m.header.file_name.originating_system = "IFSee Sync"
    m.header.file_name.name = "model.ifc"
    return m


def axes(m, origin):
    return m.create_entity("IfcAxis2Placement3D", Location=m.create_entity(
        "IfcCartesianPoint", tuple(float(v) for v in origin)))


def init_project(m, info):
    new = m.create_entity
    model = info["modelId"]
    axis = axes(m, (0, 0, 0))
    ctx = new("IfcGeometricRepresentationContext", ContextType="Model",
              CoordinateSpaceDimension=3, Precision=0.00001, WorldCoordinateSystem=axis)
    units = [new("IfcSIUnit", UnitType=k, Name=v) for k, v in [
        ("LENGTHUNIT", "METRE"), ("AREAUNIT", "SQUARE_METRE"), ("VOLUMEUNIT", "CUBIC_METRE")]]
    parent = new("IfcProject", GlobalId=gid(model, "project"), Name=info["name"][:255],
                 RepresentationContexts=[ctx], UnitsInContext=new("IfcUnitAssignment", Units=units))
    for cls, name in (("IfcSite", "Sito"), ("IfcBuilding", info["name"])):
        node = new(cls, GlobalId=gid(model, cls), Name=name[:255], CompositionType="ELEMENT")
        new("IfcRelAggregates", GlobalId=gid(model, cls, "aggregate"),
            RelatingObject=parent, RelatedObjects=[node])
        parent = node
    return {"building":parent.id(), "context":ctx.id(), "levels":{}, "products":{}}


def init_levels(m, info, index):
    levels = index["levels"]
    model = info["modelId"]
    for level in info["levels"]:
        storey = m.create_entity("IfcBuildingStorey", GlobalId=gid(model,"level",level),
                                 Name=(level or "Senza livello")[:255], CompositionType="ELEMENT")
        levels[level] = storey.id()
    m.create_entity("IfcRelAggregates", GlobalId=gid(model, "storeys"),
                    RelatingObject=m.by_id(index["building"]),
                    RelatedObjects=[m.by_id(i) for i in levels.values()])


def data_fingerprint(groups):
    def scalar(v):
        if type(v) is float:
            return format(v, ".12g")
        return str(v)
    return digest({s:{k:scalar(v) for k,v in group.items()} for s,group in groups})


def make_property(m, key, value):
    kind = value_type(value)
    v = str(value) if kind in ("IfcLabel", "IfcText") else value
    return m.create_entity("IfcPropertySingleValue", Name=key, NominalValue=m.create_entity(kind, v))


def triples(values):
    # One iterator groups consecutive components without three large slice copies.
    it = iter(values)
    return list(zip(it, it, it, strict=True))


def coords(shape):
    return triples(shape["vertices"])


def faces(shape):
    return triples([i+1 for i in shape["indices"]])


@cache
def validate_class(cls):
    # Cache successful checks only, never schema handles or model objects.
    definition = ifc.schema_by_name("IFC4").declaration_by_name(cls)
    ty = definition
    while ty and ty.name() != "IfcElement":
        ty = ty.supertype()
    require(ty is not None and not definition.is_abstract(), "Classe IFC non supportata: "+cls)


def create_product(m, index, row):
    new = m.create_entity
    item, shape = row["item"], row["mesh"]
    cls = item["ifcClass"]
    validate_class(cls)
    point = new("IfcCartesianPoint", item["origin"])
    placement = new("IfcLocalPlacement", RelativePlacement=new("IfcAxis2Placement3D", Location=point))
    points = new("IfcCartesianPointList3D", CoordList=coords(shape))
    triangles = new("IfcTriangulatedFaceSet", Coordinates=points, CoordIndex=faces(shape))
    rep = new("IfcShapeRepresentation", ContextOfItems=m.by_id(index["context"]),
              RepresentationIdentifier="Body", RepresentationType="Tessellation", Items=[triangles])
    if item.get("color"):
        rgb = item["color"]
        palette = index.setdefault("styles", {})
        if rgb not in palette:
            r, g, b = [int(rgb[i:i+2], 16)/255. for i in (1,3,5)]
            colour = new("IfcColourRgb", Red=r, Green=g, Blue=b)
            shading = new("IfcSurfaceStyleShading", SurfaceColour=colour)
            palette[rgb] = new("IfcSurfaceStyle", Name=rgb, Side="BOTH", Styles=[shading]).id()
        new("IfcStyledItem", Item=triangles, Styles=[m.by_id(palette[rgb])])
    body = new("IfcProductDefinitionShape", Representations=[rep])
    product = new(cls, GlobalId=item["guid"], Name=item["name"][:255] or None,
                  Tag=item["uid"][:255], ObjectPlacement=placement, Representation=body)
    # One containment relation per element makes elements independently replaceable.
    new("IfcRelContainedInSpatialStructure", GlobalId=gid(item["guid"], "contained"),
        RelatingStructure=m.by_id(index["levels"][item["level"]]), RelatedElements=[product])
    fields = {}
    for set_name, values in props(item):
        group = []
        for label, value in values.items():
            prop = make_property(m, label, value)
            fields[set_name, label] = prop.id()
            group.append(prop)
        pset = new("IfcPropertySet", GlobalId=gid(item["guid"], set_name),
                   Name=set_name, HasProperties=group)
        new("IfcRelDefinesByProperties", GlobalId=gid(item["guid"], set_name, "rel"),
            RelatedObjects=[product], RelatingPropertyDefinition=pset)
    return dict(id=product.id(), guid=item["guid"], color=item.get("color"), level=item["level"], cls=cls, shape=item["shape"],
                props=[[a,b,i] for (a,b), i in fields.items()])


def change_product(m, old, row):
    item = row["item"]
    incoming = {(s, k):v for s, group in props(item) for k,v in group.items()}
    if (old["cls"] != item["ifcClass"] or old["level"] != item["level"] or
            old.get("color") != item.get("color") or
            incoming.keys() != {(s,k) for s,k,i in old["props"]}):
        return False
    if old["shape"] != item["shape"]:
        require("mesh" in row, "Geometria modificata ma assente")
    obj = m.by_id(old["id"])
    obj.Name = item["name"][:255] or None
    obj.Tag = item["uid"][:255]
    point = obj.ObjectPlacement.RelativePlacement.Location
    if tuple(item["origin"]) != point.Coordinates:
        point.Coordinates = item["origin"]
    if old["shape"] != item["shape"]:
        face = obj.Representation.Representations[0].Items[0]
        face.Coordinates.CoordList = coords(row["mesh"])
        face.CoordIndex = faces(row["mesh"])
        old["shape"] = item["shape"]
    for s, k, i in old["props"]:
        v = incoming[s,k]
        value = m.by_id(i).NominalValue
        if value.is_a() != value_type(v):
            return False
        if value.is_a() in ("IfcLabel","IfcText"):
            v = str(v)
        if v != value.wrappedValue:
            value.wrappedValue = v
    return True


def build(base):
    info = json.loads((base/"request.json").read_bytes())
    db = base/"model.rdb"
    side = base/"index.json"
    progress("build_open", "Preparazione modello IFC")
    if info["incremental"]:
        index = json.loads(side.read_bytes())
        m = ifc.open(db)
        require(set(index["levels"]) == set(info["levels"]), "Livelli cambiati")

    else:
        m = new_store(db)
        index = init_project(m, info)
        init_levels(m, info, index)
    products = index["products"]
    if info["incremental"]:
        step = progress("patch", "Aggiornamento elementi IFC", info.get("patchCount"))
    else:
        step = progress("build", "Creazione elementi IFC", info.get("patchCount"))
    done = 0
    with (base/"patch.ndjson").open("rb") as stream:
        for line in stream:
            row = json.loads(line)
            key = row["item"]["key"]
            step(done, row["item"], force=done == 0 or len(line) >= 1024 * 1024)
            if info["incremental"]:
                require(change_product(m, products[key], row), "Modifica strutturale")
            else:
                products[key] = create_product(m, index, row)
            # Unchanged products keep the fingerprint from the previous index.
            # Every fingerprint is checked against the independent audit stream.
            products[key]["fields"] = data_fingerprint(props(row["item"]))
            done += 1
            del row
    require(done == info.get("patchCount", done), "Numero di modifiche IFC inatteso")
    require(len(products) == info.get("total", len(products)), "Conteggio prodotti IFC inatteso")
    step(done, force=True)
    # The pinned native GUID lookup can return a stale handle on reopened stores.
    # Our immutable per-snapshot map is authoritative. Never use .rdb.by_guid().
    step = progress("index", "Indicizzazione IFC", len(products))
    index["byGuid"] = {}
    for done, entry in enumerate(products.values()):
        step(done)
        index["byGuid"][entry["guid"]] = entry["id"]
    require(len(index["byGuid"])==len(products), "GlobalId duplicati")
    side.write_bytes(encode(index))
    step(len(products), force=True)


def verify(m, base):
    """Check persisted IDs, complete mapped fields and geometry against the canonical source."""
    index = json.loads((base/"index.json").read_bytes())["products"]
    require(m.schema_identifier=="IFC4" and len(m.by_type("IfcProject"))==1, "Progetto IFC4 non valido")
    require(len(m.by_type("IfcElement"))==len(index), "Conteggio elementi errato")
    total = len(index)
    step = progress("verify", "Verifica geometrie e proprietà", total)
    with (base/"verify.ndjson").open("rb") as stream:
        for done, line in enumerate(stream):
            item = json.loads(line)
            step(done, item, force=done == 0)
            entry = index.pop(item["key"])
            product = m.by_id(entry["id"])
            require(product.is_a()==item["ifcClass"] and product.GlobalId==item["guid"]
                    and (product.Name or "")==item["name"][:255] and product.Tag==item["uid"][:255],
                    "Identità IFC inattesa")
            require(tuple(item["origin"])==product.ObjectPlacement.RelativePlacement.Location.Coordinates,
                    "Posizione IFC non valida")
            face = product.Representation.Representations[0].Items[0]
            # Rehash actual native geometry (including triangle indices), never trust just the cache.
            shape = dict(vertices=[n for t in face.Coordinates.CoordList for n in t],
                         indices=[i-1 for t in face.CoordIndex for i in t])
            require(digest(shape) == item["shape"], "Geometria IFC diversa dalla sorgente")
            del shape
            groups = list(props(item))
            require(data_fingerprint(groups) == entry["fields"], "Impronta proprietà IFC inattesa")
            expected = {(s,k):v for s,group in groups for k,v in group.items()}
            for s,k,i in entry["props"]:
                value = m.by_id(i).NominalValue
                v = expected.pop((s,k))
                if value_type(v) in ("IfcLabel", "IfcText"):
                    v = str(v)
                require(value.is_a()==value_type(v) and value.wrappedValue==v,
                        "Proprietà non conservata: "+k)
            require(not expected, "Proprietà mancanti")
    require(not index, "Verifica IFC incompleta")
    step(total, force=True)


def publish(base, output):
    progress("publish_open", "Apertura modello IFC")
    from ifcopenshell import validate
    model = ifc.open(base/"model.rdb", readonly=True)
    progress("publish_write", "Scrittura file IFC")
    model.write(output)
    del model
    gc.collect()
    ifc.get_log()
    progress("publish_reopen", "Riapertura file IFC")
    restored = ifc.open(output, readonly=True)
    progress("publish_schema", "Verifica schema IFC")
    check = validate.json_logger()
    validate.validate(restored, check)
    require(not check.statements, "Verifica schema fallita: " + str(check.statements[:1])[:400])
    index = json.loads((base/"index.json").read_bytes())
    ids = set()
    expectations = {v["guid"]:v["fields"] for v in index["products"].values()}
    step = progress("publish_verify", "Verifica elementi pubblicati", len(expectations))
    for product in restored.by_type("IfcElement"):
        step(len(ids), lambda: {"ifcClass": product.is_a(), "name": product.Name}, force=not ids)
        require(product.GlobalId not in ids and len(product.ContainedInStructure)==1 and
                product.Representation and product.ObjectPlacement, "Oggetto IFC incompleto")
        require(index["byGuid"][product.GlobalId]==product.id()
                and restored.by_guid(product.GlobalId).id()==product.id(), "GlobalId IFC non valido")
        # Run this on STEP readback, independently of the native ID table.
        groups = [(rel.RelatingPropertyDefinition.Name,
                   {p.Name:p.NominalValue.wrappedValue for p in rel.RelatingPropertyDefinition.HasProperties})
                  for rel in product.IsDefinedBy]
        require(data_fingerprint(groups) == expectations[product.GlobalId],
                "Dati pubblicati diversi dalla versione verificata")
        ids.add(product.GlobalId)
    require(len(ids)==len(index["products"]), "Elementi IFC mancanti")
    step(len(ids), force=True)


if __name__ == "__main__":
    require(ifc.version == VERSION, "Usare IfcOpenShell " + VERSION)
    action, target, *args = sys.argv[1:]
    folder = Path(target)
    if action == "build":
        build(folder)
        progress("reopen", "Riapertura modello IFC")
        gc.collect()
        verify(ifc.open(folder/"model.rdb", readonly=True), folder)
    elif action == "publish":
        publish(folder, Path(args[0]))
    else:
        raise ValueError(action)
