"""Conservative Revit category and IFC4 occurrence property mapping.

Keep the catalog independent of the native IFC runtime. The tests check these
tables against the IFC4 schema and property templates shipped with the worker.
"""
from unicodedata import normalize


_PROXY = "IfcBuildingElementProxy"

# Capture.cs writes the localized Category name, falling back to the OST token.
# Use exact category labels only. In particular, structural framing, foundations,
# generic models and equipment can each correspond to several different classes.
_CATEGORIES = (
    ("IfcWall", "OST_Walls", "Walls", "Wände", "Murs", "Muri"),
    ("IfcSlab", "OST_Floors", "Floors", "Geschossdecken", "Sols", "Pavimenti"),
    ("IfcSlab", "OST_StairsLandings", "Stair Landings", "Treppenpodeste",
     "Paliers d'escalier", "Pianerottoli"),
    ("IfcDoor", "OST_Doors", "Doors", "Türen", "Portes", "Porte"),
    ("IfcWindow", "OST_Windows", "Windows", "Fenster", "Fenêtres", "Finestre"),
    ("IfcColumn", "OST_Columns", "Columns", "Stützen", "Colonnes", "Pilastri"),
    ("IfcColumn", "OST_StructuralColumns", "Structural Columns", "Tragwerksstützen",
     "Poteaux porteurs", "Pilastri strutturali"),
    ("IfcBeam", "OST_Girder", "OST_Joist"),
    ("IfcMember", "OST_Purlin", "OST_HorizontalBracing", "OST_KickerBracing",
     "OST_VerticalBracing", "OST_TrussWeb", "OST_TrussChord"),
    ("IfcRoof", "OST_Roofs", "Roofs", "Dächer", "Toits", "Tetti"),
    ("IfcCovering", "OST_Ceilings", "Ceilings", "Abgehängte Decken", "Plafonds",
     "Controsoffitti"),
    ("IfcCovering", "OST_RoofSoffit", "Roof Soffits"),
    ("IfcCurtainWall", "OST_Curtain_Systems", "OST_CurtaSystem", "Curtain Systems",
     "Fassadensysteme", "Systèmes de murs-rideaux", "Sistemi di facciata continua"),
    ("IfcMember", "OST_CurtainWallMullions", "Curtain Wall Mullions", "Fassadenpfosten",
     "Meneaux de murs-rideaux", "Montanti di facciata continua", "Montanti facciata continua"),
    ("IfcPlate", "OST_CurtainWallPanels", "Curtain Panels", "Fassadenelemente",
     "Panneaux de murs-rideaux", "Pannelli di facciata continua", "Pannelli facciata continua"),
    ("IfcStair", "OST_Stairs", "Stairs", "Treppen", "Escaliers", "Scale"),
    ("IfcStairFlight", "OST_StairsRuns", "Stair Runs", "Treppenläufe",
     "Volées d'escalier", "Rampe di scale"),
    ("IfcRailing", "OST_StairsRailing", "Railings", "Geländer", "Garde-corps", "Ringhiere"),
    ("IfcRamp", "OST_Ramps", "Ramps", "Rampen", "Rampes d'accès", "Rampes d’accès", "Rampe inclinate"),
    ("IfcBuildingElementPart", "OST_Parts"),
    ("IfcPipeSegment", "OST_PipeCurves", "Pipes", "Rohre", "Canalisations", "Tuyaux",
     "Tubazioni", "Tubi"),
    ("IfcPipeSegment", "OST_FlexPipeCurves", "Flex Pipes", "Flexible Rohre",
     "Canalisations flexibles", "Tubazioni flessibili"),
    ("IfcPipeFitting", "OST_PipeFitting", "Pipe Fittings", "Rohrformteile",
     "Raccords de canalisation", "Raccordi tubazione"),
    ("IfcDuctSegment", "OST_DuctCurves", "Ducts", "Luftkanäle", "Gaines", "Condotti"),
    ("IfcDuctSegment", "OST_FlexDuctCurves", "Flex Ducts", "Flexible Luftkanäle",
     "Gaines flexibles", "Condotti flessibili"),
    ("IfcDuctFitting", "OST_DuctFitting", "Duct Fittings", "Luftkanalformteile",
     "Raccords de gaine", "Raccords de gaines", "Raccordi condotto", "Raccordi per condotto"),
    ("IfcAirTerminal", "OST_DuctTerminal", "Air Terminals", "Luftdurchlässe", "Luftdurchlass",
     "Bouches d'aération", "Bouches d’aération", "Bocchettoni"),
    ("IfcCovering", "OST_DuctInsulations", "OST_FabricationDuctworkInsulation",
     "Duct Insulations", "Luftkanaldämmungen", "Isolations de gaine", "Isolamenti condotto"),
    ("IfcCovering", "OST_DuctLinings", "OST_FabricationDuctworkLining",
     "Duct Linings", "Luftkanalauskleidungen", "Revêtements de gaine", "Rivestimenti condotto"),
    ("IfcCovering", "OST_PipeInsulations", "OST_FabricationPipeworkInsulation",
     "Pipe Insulations", "Rohrdämmungen", "Isolations de canalisation", "Isolamenti tubazione"),
    ("IfcCableCarrierSegment", "OST_CableTray", "Cable Trays", "Kabeltrassen",
     "Chemins de câbles", "Passerelle"),
    ("IfcCableCarrierSegment", "OST_Conduit", "Conduits", "Leerrohre",
     "Installationsrohre", "Tubes IRO", "Tubi protettivi"),
    ("IfcCableCarrierFitting", "OST_CableTrayFitting", "Cable Tray Fittings",
     "Kabeltrassen-Formstücke", "Kabeltrassenformteile", "Raccords de chemin de câbles",
     "Raccords de chemins de câbles", "Raccords de chemins de câble", "Raccordi passerella"),
    ("IfcCableCarrierFitting", "OST_ConduitFitting", "Conduit Fittings",
     "Leerrohrformteile", "Raccords de conduits", "Raccordi tubo protettivo"),
    ("IfcLightFixture", "OST_LightingFixtures", "Lighting Fixtures", "Leuchten",
     "Luminaires", "Apparecchi per illuminazione"),
    ("IfcFireSuppressionTerminal", "OST_Sprinklers", "Sprinklers", "Sprinkler", "Gicleurs"),
    ("IfcMedicalDevice", "OST_MedicalEquipment", "Medical Equipment", "Medizinische Ausstattung",
     "Équipement médical", "Attrezzatura medica"),
)


def _key(label):
    return normalize("NFC", label.strip()).casefold()


_BY_CATEGORY = {_key(label): cls for cls, *labels in _CATEGORIES for label in labels}


def map_class(raw):
    """Return the IFC class and mapping reason without changing capture data.

    Explicit classes still pass through native schema validation. A disagreement
    is reported for review while the explicit bridge classification is kept.
    """
    cls = raw["ifcClass"]
    label = raw["properties"].get("Category")
    matched = _BY_CATEGORY.get(_key(label)) if isinstance(label, str) else None
    if cls != _PROXY:
        if matched and matched != cls:
            return cls, "conflict"
        # Capture.cs exports every Structural Framing instance as a beam.
        # Braces cannot be distinguished from beams by this capture format.
        if cls == "IfcBeam" and not matched:
            return cls, "broad"
        return cls, "bridge"
    return (matched, "category") if matched else (_PROXY, "proxy")


# Only typed, single-value properties of Pset_<occurrence class>Common.
# Do not create type-specific sets on occurrences. fields.props preserves
# everything outside these sets in IFSee_Revit.
_GROUPS = (
    (("Reference", "FireRating", "IsExternal", "LoadBearing"),
     ("IfcBeam", "IfcBuildingElementProxy", "IfcChimney", "IfcColumn", "IfcMember",
      "IfcPlate", "IfcSlab", "IfcWall")),
    (("Reference", "FireRating", "IsExternal"),
     ("IfcCovering", "IfcCurtainWall", "IfcDoor", "IfcRamp", "IfcRoof", "IfcStair", "IfcWindow")),
    (("Reference", "LoadBearing"), ("IfcFooting", "IfcPile")),
    (("Reference", "IsExternal"), ("IfcRailing", "IfcShadingDevice")),
    (("Reference",),
     ("IfcDistributionChamberElement", "IfcOpeningElement", "IfcRampFlight",
      "IfcReinforcingBar", "IfcReinforcingMesh", "IfcStairFlight", "IfcTendon",
      "IfcTendonAnchor", "IfcTransportElement")),
)
_COMMON = {cls: frozenset(fields) for fields, classes in _GROUPS for cls in classes}
_EMPTY = frozenset()


def common_fields(cls):
    return _COMMON.get(cls, _EMPTY)
