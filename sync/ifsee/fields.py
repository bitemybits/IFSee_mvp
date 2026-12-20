"""Pure IFC property mapping shared by the catalog and the native worker."""


COMMON = {"IfcWall", "IfcDoor", "IfcWindow", "IfcSlab", "IfcColumn", "IfcBeam",
          "IfcPlate", "IfcRoof", "IfcMember", "IfcCurtainWall", "IfcCovering",
          "IfcStair", "IfcRailing", "IfcRamp"}


def props(item):
    # No invented values. Empty fields remain visible to the screener.
    audit = {"UniqueId":item["uid"], "Source":item["source"] or "Host",
             "Level":item["level"], "Type":item["type"]}
    if item.get("hostKey"):
        audit["HostKey"] = item["hostKey"]
    yield "IFSee_Identity", audit
    typed = item.get("mappingVersion") == 2
    if typed:
        from .mapping import common_fields
        allowed = common_fields(item["ifcClass"])
    common, extra = {}, {}
    for k, value in sorted(item["properties"].items()):
        if (k in allowed if typed else item["ifcClass"] in COMMON) and (
            (k in ("IsExternal", "LoadBearing") and type(value) is bool) or
            (k in ("Reference", "FireRating") and isinstance(value, str) and len(value) <= 255)
        ):
            common[k] = value
        else:
            extra[k] = value
    if common:
        yield "Pset_" + item["ifcClass"][3:] + "Common", common
    if extra:
        yield "IFSee_Revit", extra


def value_type(v, group=None, key=None, item=None):
    if (key == "Reference" and group and group.startswith("Pset_")
            and item and item.get("mappingVersion") == 2):
        return "IfcIdentifier"
    if isinstance(v, bool):
        return "IfcBoolean"
    if isinstance(v, float):
        return "IfcReal"
    if isinstance(v, int) and abs(v) < 2**31:
        return "IfcInteger"
    return "IfcLabel" if len(str(v)) <= 255 else "IfcText"
