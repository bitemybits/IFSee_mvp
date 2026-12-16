"""Read the staged IFC4 STEP file and evaluate optional, local IDS requirements."""

from io import BytesIO
from mmap import ACCESS_READ, mmap
from pathlib import Path
import re

import ifcopenshell
import ifcopenshell.validate as validation
from ifcopenshell.util.unit import get_property_unit, get_unit_symbol


# The native parser can recover silently from stray statements and missing delimiters.
# Check Revit's single DATA section and record boundaries without copying the whole file.
_GAP = rb"(?:\s++|/\*.*?\*/)*+"
_FIELDS = rb"\s*\((?:[^';=$*#]++|'[^']*+'|(?:#\d++|[$*])(?=\s*[,)]))*+;"
_HEADER = re.compile(_GAP.join((
    rb"ISO-10303-21;", rb"HEADER;", b"FILE_DESCRIPTION" + _FIELDS,
    b"FILE_NAME" + _FIELDS, b"FILE_SCHEMA" + _FIELDS, rb"ENDSEC;", rb"DATA;", b""
)), re.S)
_RECORD = re.compile(rb"#\d+\s*=\s*IFC\w+" + _FIELDS + _GAP, re.S)
_END = re.compile(rb"ENDSEC;" + _GAP + rb"END-ISO-10303-21;\s*", re.S)


def open_model(path: Path, schema: str) -> ifcopenshell.file:
    if schema != "IFC4" or path.suffix.lower() != ".ifc":
        raise ValueError("Expected an uncompressed IFC4 .ifc file")
    with path.open("rb") as stream, mmap(stream.fileno(), 0, access=ACCESS_READ) as data:
        header = _HEADER.match(data)
        if not header:
            raise ValueError("Invalid IFC STEP header")
        offset = header.end()
        while record := _RECORD.match(data, offset):
            offset = record.end()
        if not _END.fullmatch(data, offset):
            raise ValueError(f"Malformed or incomplete STEP file near byte {offset}")

    ifcopenshell.get_log()  # Clear diagnostics from any earlier file.
    model = ifcopenshell.open(path, readonly=True)
    if model.schema_identifier != schema or tuple(model.header.file_schema.schema_identifiers) != (schema,):
        raise ValueError(f"Expected FILE_SCHEMA {schema}, found {model.schema_identifier}")
    if len(model.by_type("IfcProject")) != 1 or not model.by_type("IfcProduct"):
        raise ValueError("Expected exactly one IfcProject and at least one IfcProduct")
    log = validation.json_logger()
    validation.validate(model, log)  # Includes GUID uniqueness, attribute types and cardinality.
    diagnostics = ifcopenshell.get_log()  # Includes errors deferred until attributes are read.
    if log.statements or diagnostics:
        message = log.statements[0]["message"] if log.statements else diagnostics
        raise ValueError(f"IFC validation failed. {message[:600]}")
    return model


def _read_value(model, definitions, rule):
    matching = [p for p in definitions if getattr(p, "Name", None) == rule["pset"]]
    if not matching:
        return None, None
    if len(matching) != 1 or not matching[0].is_a("IfcPropertySet"):
        raise ValueError("Duplicate or unsupported IFC property set")
    props = [p for p in matching[0].HasProperties if p.Name == rule["property"]]
    if not props:
        return None, None
    if len(props) != 1 or not props[0].is_a("IfcPropertySingleValue"):
        raise ValueError("Duplicate or unsupported IFC property")
    prop = props[0]
    value = prop.NominalValue
    if value is None:
        raise ValueError("IFC property has no nominal value")
    if isinstance(value.wrappedValue, str) and not prop.Unit and not rule.get("unit"):
        return value.wrappedValue, None
    length = value.is_a() in {"IfcLengthMeasure", "IfcPositiveLengthMeasure", "IfcNonNegativeLengthMeasure"}
    if not length and value.is_a() not in {"IfcReal", "IfcInteger", "IfcCountMeasure", "IfcNumericMeasure"}:
        raise ValueError(f"Unsupported value type {value.is_a()}")
    unit = get_property_unit(prop, model, use_cache=True)
    if unit is None:
        if rule.get("unit") or length:
            raise ValueError("Missing IFC length unit")
        return value.wrappedValue, None
    if not unit.is_a("IfcSIUnit") or unit.UnitType != "LENGTHUNIT" or unit.Name != "METRE":
        raise ValueError("Expected an SI length unit")
    symbol = get_unit_symbol(unit)
    if symbol not in {"m", "cm", "mm"}:
        raise ValueError(f"Unsupported IFC length unit {symbol}")
    return value.wrappedValue, symbol


def observe(model, global_id: str, rule: dict) -> dict:
    result = dict(ifcClass=None, instance=None, type=None, instanceUnit=None, typeUnit=None)
    try:
        obj = model.by_guid(global_id)
    except RuntimeError:
        return dict(result, problem="No IFC object with this GlobalId")
    result["ifcClass"] = obj.is_a()
    if not obj.is_a(rule["ifcClass"]) or not obj.is_a("IfcObject"):
        return dict(result, problem=f"Expected {rule['ifcClass']}, found {obj.is_a()}")
    if len(obj.IsTypedBy) > 1:
        return dict(result, problem="Ambiguous IFC type")
    types = obj.IsTypedBy[0].RelatingType.HasPropertySets if obj.IsTypedBy else ()
    instances = [r.RelatingPropertyDefinition for r in obj.IsDefinedBy]
    if any(p.is_a("IfcPropertySetDefinitionSet") for p in instances):
        return dict(result, problem="Unsupported grouped IFC property sets")
    # Never let a type lookup silently replace an occurrence override.
    for level, definitions in (("type", types or ()), ("instance", instances)):
        try:
            result[level], result[level + "Unit"] = _read_value(model, definitions, rule)
        except ValueError as error:
            result["problem"] = f"{level.capitalize()} property. {error}"
    return result


def run_ids(model, path: Path) -> list[dict]:
    from ifctester import ids
    from xmlschema import XMLResource, XMLSchema

    # Use only the bundled XSD and its local dependencies, never an IDS-supplied URL.
    schema = XMLSchema(Path(ids.__file__).with_name("ids.xsd"), allow="local", defuse="always")
    source = XMLResource(BytesIO(path.read_bytes()), allow="none", defuse="always")
    decoded = schema.decode(source, use_location_hints=False, strip_namespaces=True,
                            namespaces={"": "http://standards.buildingsmart.org/IDS"})
    document = ids.Ids().parse(decoded)
    document.validate(model, should_filter_version=True)
    applicable = [s for s in document.specifications if s.is_ifc_version]
    if not applicable:
        raise ValueError(f"No IDS specification applies to {model.schema_identifier}")

    issues = []
    for spec in applicable:
        if spec.status is None or not spec.applicability:
            raise ValueError(f"Incomplete IDS specification {spec.name}")
        if not spec.requirements and spec.minOccurs == 0 and spec.maxOccurs != 0:
            raise ValueError(f"Optional IDS specification has no requirements. {spec.name}")
        if spec.status:
            continue
        before = len(issues)
        if spec.maxOccurs == 0:
            for element in spec.applicable_entities:
                issues.append(dict(rule=spec.name, globalId=getattr(element, "GlobalId", ""),
                                   message="Prohibited object found"))
        elif not spec.applicable_entities:
            issues.append(dict(rule=spec.name, globalId="", message="No required object found"))
        else:
            for facet in spec.requirements:
                for failure in facet.failures:
                    rule = facet.to_string("requirement", spec, facet)
                    issues.append(dict(rule=spec.name, globalId=getattr(failure["element"], "GlobalId", ""),
                                       message=f"{rule}. {failure['reason']}"))
        if len(issues) == before:
            issues.append(dict(rule=spec.name, globalId="", message="IDS specification failed"))
    return issues
