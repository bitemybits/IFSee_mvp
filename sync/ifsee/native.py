"""Pinned native IfcOpenShell adapter. Always run in a child process.

Only the staging copy is writable. No STEP input is needed. An interrupted
transaction can be discarded without touching a published revision.
"""
from __future__ import annotations

from contextlib import closing, nullcontext
import gc
import json
from math import isclose
import os
import sys
import time
from functools import cache
from pathlib import Path

import ifcopenshell as ifc
from .accelerator import MeshConverter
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


TEXT_TYPES = ("IfcLabel", "IfcText", "IfcIdentifier")


def make_property(m, key, value, group, item):
    kind = value_type(value, group, key, item)
    v = str(value) if kind in TEXT_TYPES else value
    return m.create_entity("IfcPropertySingleValue", Name=key, NominalValue=m.create_entity(kind, v))


def triples(values):
    # One iterator groups consecutive components without three large slice copies.
    it = iter(values)
    return list(zip(it, it, it, strict=True))


def coords(shape):
    return triples(shape["vertices"])


def faces(shape):
    if "ifcIndices" in shape:
        return triples(shape["ifcIndices"])
    return triples([i+1 for i in shape["indices"]])


@cache
def validate_class(cls):
    # Cache successful checks only, never schema handles or model objects.
    definition = ifc.schema_by_name("IFC4").declaration_by_name(cls)
    ty = definition
    while ty and ty.name() != "IfcElement":
        ty = ty.supertype()
    require(ty is not None and not definition.is_abstract(), "Classe IFC non supportata: "+cls)


class MeshInputs:
    """Decode packed shapes lazily. Keep offsets, never a second in-memory model."""

    def __init__(self, stream):
        self.stream = stream
        self.size = os.fstat(stream.fileno()).st_size if stream is not None else 0
        self.checked = {}
        self.converter = MeshConverter()

    def close(self):
        self.converter.close()

    def load(self, row, reused=False):
        expected = row["item"]["shape"]
        if "meshRef" in row:
            require("mesh" not in row and row["meshRef"] == expected and self.stream is not None,
                    "Riferimento mesh non valido")
            start, length = row["meshOffset"], row["meshLength"]
            require(type(start) is int and type(length) is int
                    and start >= 0 and length > 0 and start + length <= self.size,
                    "Intervallo mesh non valido")
            if reused and self.checked.get(expected) == (start, length):
                return None
            self.stream.seek(start)
            data = self.stream.read(length)
            require(len(data) == length, "Mesh incompleta")
            shape, converted = self.converter.prepare(data)
        else:
            require("mesh" in row, "Geometria modificata ma assente")
            shape = row["mesh"]
        require(digest(shape) == expected, "Impronta mesh non valida")
        if "meshRef" in row:
            if converted is not None:
                del shape["indices"]
                shape["ifcIndices"] = converted
            self.checked[expected] = (start, length)
        return shape


def tessellation(m, index, item, shape):
    new = m.create_entity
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
    return rep


ZERO = (0., 0., 0.)


def representation_map(m, index, row, meshes, maps):
    # A colour is attached to the face set. Never share across different finishes.
    item = row["item"]
    key = (item["shape"], item.get("color"))
    shape = meshes.load(row, reused=key in maps)
    if key not in maps:
        rep = tessellation(m, index, item, shape)
        maps[key] = m.create_entity("IfcRepresentationMap", MappingOrigin=axes(m, ZERO),
                                    MappedRepresentation=rep).id()
    return m.by_id(maps[key])


def attach_properties(m, product, item, additions, existing=None):
    # Each generated property set belongs to one occurrence. Append without
    # removing entities from a reopened RocksDB model.
    fields = []
    for name, values in additions:
        group = []
        for key, value in values.items():
            prop = make_property(m, key, value, name, item)
            fields.append([name, key, prop.id()])
            group.append(prop)
        if existing and name in existing:
            pset = existing[name]
            pset.HasProperties = (*pset.HasProperties, *group)
        else:
            pset = m.create_entity("IfcPropertySet", GlobalId=gid(item["guid"], name),
                                   Name=name, HasProperties=group)
            m.create_entity("IfcRelDefinesByProperties", GlobalId=gid(item["guid"], name, "rel"),
                            RelatedObjects=[product], RelatingPropertyDefinition=pset)
    return fields


def create_product(m, index, row, meshes, maps):
    new = m.create_entity
    item = row["item"]
    cls = item["ifcClass"]
    validate_class(cls)
    placement = new("IfcLocalPlacement", RelativePlacement=axes(m, item["origin"]))
    source_id = None
    if row.get("shared"):
        source = representation_map(m, index, row, meshes, maps)
        source_id = source.id()
        transform = new("IfcCartesianTransformationOperator3D",
                        LocalOrigin=new("IfcCartesianPoint", ZERO), Scale=1.)
        mapped = new("IfcMappedItem", MappingSource=source, MappingTarget=transform)
        rep = new("IfcShapeRepresentation", ContextOfItems=m.by_id(index["context"]),
                  RepresentationIdentifier="Body", RepresentationType="MappedRepresentation", Items=[mapped])
    else:
        rep = tessellation(m, index, item, meshes.load(row))
    body = new("IfcProductDefinitionShape", Representations=[rep])
    product = new(cls, GlobalId=item["guid"], Name=item["name"][:255] or None,
                  Tag=item["uid"][:255], ObjectPlacement=placement, Representation=body)
    # One containment relation per element makes elements independently replaceable.
    new("IfcRelContainedInSpatialStructure", GlobalId=gid(item["guid"], "contained"),
        RelatingStructure=m.by_id(index["levels"][item["level"]]), RelatedElements=[product])
    fields = attach_properties(m, product, item, props(item))
    return dict(id=product.id(), guid=item["guid"], color=item.get("color"), level=item["level"], cls=cls, shape=item["shape"],
                origin=item["origin"], mapId=source_id, props=fields)


def change_product(m, index, old, row, meshes, maps):
    item = row["item"]
    incoming = {(s, k):v for s, group in props(item) for k,v in group.items()}
    if (old["cls"] != item["ifcClass"] or old["level"] != item["level"] or
            old.get("color") != item.get("color") or
            not all((s,k) in incoming for s, k, i in old["props"])):
        return False
    obj = m.by_id(old["id"])
    name, tag = item["name"][:255] or None, item["uid"][:255]
    if obj.Name != name:
        obj.Name = name
    if obj.Tag != tag:
        obj.Tag = tag
    point = obj.ObjectPlacement.RelativePlacement.Location
    if tuple(item["origin"]) != point.Coordinates:
        point.Coordinates = item["origin"]
    old["origin"] = item["origin"]
    if old["shape"] != item["shape"]:
        target = obj.Representation.Representations[0].Items[0]
        if old.get("mapId") is not None:
            # Copy on write. Changing the shared source would also change the
            # geometry of every sibling, including ones outside this patch.
            require(target.is_a() == "IfcMappedItem" and target.MappingSource.id() == old["mapId"],
                    "Istanza IFC inattesa")
            source = representation_map(m, index, row, meshes, maps)
            target.MappingSource = source
            old["mapId"] = source.id()
        else:
            require(target.is_a()=="IfcTriangulatedFaceSet", "Geometria IFC inattesa")
            shape = meshes.load(row)
            target.Coordinates.CoordList = coords(shape)
            target.CoordIndex = faces(shape)
        old["shape"] = item["shape"]
    for s, k, i in old["props"]:
        v = incoming.pop((s,k))
        value = m.by_id(i).NominalValue
        if value.is_a() != value_type(v, s, k, item):
            return False
        if value.is_a() in TEXT_TYPES:
            v = str(v)
        if v != value.wrappedValue:
            value.wrappedValue = v
    if incoming:
        existing = {r.RelatingPropertyDefinition.Name: r.RelatingPropertyDefinition for r in obj.IsDefinedBy}
        require(set(existing) == {s for s, k, i in old["props"]}, "Gruppi di proprietà IFC inattesi")
        additions = {}
        for (s,k),v in incoming.items():
            additions.setdefault(s, {})[k] = v
        old["props"].extend(attach_properties(m, obj, item, additions.items(), existing))
        old["extended"] = True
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
    maps = {(v["shape"], v.get("color")): v["mapId"] for v in products.values() if v.get("mapId")}
    packed = base/"meshes.bin"
    with ((base/"patch.ndjson").open("rb") as stream,
          (packed.open("rb") if packed.is_file() else nullcontext(None)) as binary,
          closing(MeshInputs(binary)) as meshes):
        for line in stream:
            row = json.loads(line)
            key = row["item"]["key"]
            heavy = (len(line) >= 1024 * 1024 or
                     (row.get("meshLength", 0) >= 1024 * 1024 and row.get("meshRef") not in meshes.checked))
            step(done, row["item"], force=done == 0 or heavy)
            if info["incremental"]:
                require(change_product(m, index, products[key], row, meshes, maps), "Modifica strutturale")
            else:
                products[key] = create_product(m, index, row, meshes, maps)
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
    return meshes.converter.stats


def check_axes(placement):
    require(placement.is_a() == "IfcAxis2Placement3D" and placement.Axis is None
            and placement.RefDirection is None, "Orientamento IFC inatteso")
    return placement.Location.Coordinates


def product_face(product, entry, exact_origin=None):
    # The Revit transform was already baked into the local vertices. Only
    # translation belongs on the occurrence. Both map transforms are identities.
    placement = product.ObjectPlacement
    require(placement.PlacementRelTo is None, "Posizione IFC relativa inattesa")
    origin = check_axes(placement.RelativePlacement)
    if exact_origin is not None:
        require(tuple(exact_origin) == origin, "Posizione IFC non valida")
    elif "origin" in entry:
        # STEP text may round the final digits of a double.
        require(len(origin) == 3 and all(isclose(a, b, rel_tol=1e-14, abs_tol=1e-9)
                for a, b in zip(entry["origin"], origin, strict=True)), "Posizione STEP non valida")
    rep, = product.Representation.Representations
    if entry.get("mapId") is not None:
        mapped, = rep.Items
        require(rep.RepresentationType == "MappedRepresentation" and mapped.is_a() == "IfcMappedItem",
                "Istanza IFC mancante")
        source, transform = mapped.MappingSource, mapped.MappingTarget
        require(source.id() == entry["mapId"] and check_axes(source.MappingOrigin) == ZERO,
                "Origine istanza IFC non valida")
        require(transform.is_a() == "IfcCartesianTransformationOperator3D"
                and transform.LocalOrigin.Coordinates == ZERO and transform.Scale == 1.
                and transform.Axis1 is None and transform.Axis2 is None and transform.Axis3 is None,
                "Trasformazione istanza IFC non valida")
        rep = source.MappedRepresentation
    face, = rep.Items
    require(rep.RepresentationType == "Tessellation" and face.is_a() == "IfcTriangulatedFaceSet",
            "Geometria IFC inattesa")
    return face


def verify(m, base):
    """Check persisted IDs, complete mapped fields and geometry against the canonical source."""
    index = json.loads((base/"index.json").read_bytes())["products"]
    require(m.schema_identifier=="IFC4" and len(m.by_type("IfcProject"))==1, "Progetto IFC4 non valido")
    require(len(m.by_type("IfcElement"))==len(index), "Conteggio elementi errato")
    total = len(index)
    checked_faces = {}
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
            face = product_face(product, entry, item["origin"])
            # Hash actual persisted vertices and triangles once per native face.
            # Compare the result to the canonical source for *every* occurrence.
            face_id = face.id()
            if face_id not in checked_faces:
                shape = dict(vertices=[n for t in face.Coordinates.CoordList for n in t],
                             indices=[i-1 for t in face.CoordIndex for i in t])
                checked_faces[face_id] = digest(shape)
                del shape
            require(checked_faces[face_id] == item["shape"] == entry["shape"],
                    "Geometria IFC diversa dalla sorgente")
            groups = list(props(item))
            require(data_fingerprint(groups) == entry["fields"], "Impronta proprietà IFC inattesa")
            expected = {(s,k):v for s,group in groups for k,v in group.items()}
            if entry.get("extended"):
                attached = [(pset.Name, prop.Name, prop.id()) for rel in product.IsDefinedBy
                            for pset in [rel.RelatingPropertyDefinition] for prop in pset.HasProperties]
                require(sorted(attached) == sorted(map(tuple, entry["props"])),
                        "Gruppi di proprietà IFC incompleti")
            for s,k,i in entry["props"]:
                value = m.by_id(i).NominalValue
                v = expected.pop((s,k))
                kind = value_type(v, s, k, item)
                if kind in TEXT_TYPES:
                    v = str(v)
                require(value.is_a()==kind and value.wrappedValue==v,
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
    expectations = {v["guid"]:v for v in index["products"].values()}
    step = progress("publish_verify", "Verifica elementi pubblicati", len(expectations))
    for product in restored.by_type("IfcElement"):
        step(len(ids), lambda: {"ifcClass": product.is_a(), "name": product.Name}, force=not ids)
        require(product.GlobalId not in ids and len(product.ContainedInStructure)==1 and
                product.Representation and product.ObjectPlacement, "Oggetto IFC incompleto")
        require(index["byGuid"][product.GlobalId]==product.id()
                and restored.by_guid(product.GlobalId).id()==product.id(), "GlobalId IFC non valido")
        entry = expectations[product.GlobalId]
        level = product.ContainedInStructure[0].RelatingStructure
        require(product.is_a() == entry["cls"] and level.is_a() == "IfcBuildingStorey"
                and level.id() == index["levels"][entry["level"]]
                and level.Name == (entry["level"] or "Senza livello")[:255],
                "Classe o livello STEP inatteso")
        product_face(product, entry)
        # Run this on STEP readback, independently of the native ID table.
        groups = [(rel.RelatingPropertyDefinition.Name,
                   {p.Name:p.NominalValue.wrappedValue for p in rel.RelatingPropertyDefinition.HasProperties})
                  for rel in product.IsDefinedBy]
        require(data_fingerprint(groups) == entry["fields"],
                "Dati pubblicati diversi dalla versione verificata")
        ids.add(product.GlobalId)
    require(len(ids)==len(index["products"]), "Elementi IFC mancanti")
    step(len(ids), force=True)


if __name__ == "__main__":
    require(ifc.version == VERSION, "Usare IfcOpenShell " + VERSION)
    action, target, *args = sys.argv[1:]
    folder = Path(target)
    if action == "build":
        start = time.perf_counter()
        stats = build(folder)
        built = time.perf_counter()
        progress("reopen", "Riapertura modello IFC")
        gc.collect()
        verify(ifc.open(folder/"model.rdb", readonly=True), folder)
        if stats["requested"] != "cpu" or os.environ.get("IFSEE_IFC_REPORT") == "1":
            stats.update(buildSeconds=built - start, verifySeconds=time.perf_counter() - built)
            print("IFSEE_BACKEND " + json.dumps(stats), flush=True)
    elif action == "publish":
        publish(folder, Path(args[0]))
    else:
        raise ValueError(action)
