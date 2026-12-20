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
    common, extra = {}, {}
    for k, value in sorted(item["properties"].items()):
        if item["ifcClass"] in COMMON and (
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


def value_type(v):
    if isinstance(v, bool):
        return "IfcBoolean"
    if isinstance(v, float):
        return "IfcReal"
    if isinstance(v, int) and abs(v) < 2**31:
        return "IfcInteger"
    return "IfcLabel" if len(str(v)) <= 255 else "IfcText"
