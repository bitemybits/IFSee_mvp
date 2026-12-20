"""Three small, deterministic captures of a fictional Swiss office pavilion.

The same structural module is placed twice. Its original element UIDs repeat,
but every occurrence gets its own instance-qualified key. Coordinates are
already in the host's metre-based XYZ system, as in the Revit capture.
"""
from datetime import datetime, timezone
from math import cos, pi, sin


def _box(x, y, z, xx, yy, zz):
    if xx <= x or yy <= y or zz <= z:
        raise ValueError("Invalid demo cuboid")
    points = [(x, y, z), (xx, y, z), (xx, yy, z), (x, yy, z),
              (x, y, zz), (xx, y, zz), (xx, yy, zz), (x, yy, zz)]
    faces = [0, 2, 1, 0, 3, 2, 4, 5, 6, 4, 6, 7, 0, 1, 5, 0, 5, 4,
             1, 2, 6, 1, 6, 5, 2, 3, 7, 2, 7, 6, 3, 0, 4, 3, 4, 7]
    return points, faces


def _crown(x, y, z, r):
    """Faceted planting for the two small landscaped areas."""
    points, faces = [(x, y, z - r)], []
    n = 7
    for row, (height, width) in enumerate(((-.56, .84), (.13, 1), (.78, .60))):
        for i in range(n):
            a = (i + .5 * row) * 2 * pi / n
            points.append((x + r * width * cos(a), y + r * width * sin(a), z + height * r))
    points.append((x, y, z + 1.12 * r))
    for i in range(n):
        a, b = 1 + i, 1 + (i + 1) % n
        faces.extend((0, b, a, a + 2*n, b + 2*n, len(points) - 1))
        for j in (0, n):
            faces.extend((a+j, b+j, a+j+n, b+j, b+j+n, a+j+n))
    return points, faces


def demo(version: int) -> tuple[dict, list[dict]]:
    if version not in (1, 2, 3):
        raise ValueError("Il modello dimostrativo comprende tre versioni.")
    meta = {
        "format": 1, "modelId": "demo-pavilion", "name": "Padiglione Léman",
        "revision": f"DEMO-0{version}", "workshared": True, "demo": True,
        "startedAt": datetime.now(timezone.utc).isoformat(),
        "captureSeconds": 0., "warnings": [],
        "links": [{"key": f"str-{k}", "name": f"Struttura.rvt · {k}", "loaded": True}
                  for k in ("A", "B")],
    }
    elements = []
    levels = ["00 · Piano terra", "01 · Uffici", "02 · Attico", "03 · Copertura"]
    concrete, white, rail = "#dedcd5", "#f6f4ee", "#314349"
    wood, cedar = "#bf703c", "#e29a54"
    glass = ["#5c868d", "#789fa6", "#83aeb5", "#6797a2"]

    # Synthetic Revit fields for exercising the category and coverage report.
    categories = dict(Beam="Telaio strutturale", Column="Pilastri strutturali",
                      Slab="Pavimenti", Wall="Muri", Window="Finestre", Door="Porte",
                      Railing="Ringhiere", StairFlight="Rampe di scale",
                      FurnishingElement="Arredi", BuildingElementProxy="Modelli generici",
                      Plate="Modelli generici", DiscreteAccessory="Accessori",
                      Member="Montanti facciata continua")

    def add(uid, cls, name, level, colour, *parts, source="", rating=None,
            bearing=None, reference=True, kind=None):
        props = dict(Category=categories[cls], Family=name, Mark=uid,
                     Workset="Struttura" if source else "Architettura")
        if reference:
            props["Reference"] = uid.upper()
        if rating is not None:
            props["FireRating"] = rating
        if bearing is not None:
            props["LoadBearing"] = bearing
        v, t = [], []
        for xyz, triangles in parts:
            start = len(v) // 3
            v.extend(round(c, 5) for pt in xyz for c in pt)
            t.extend(start + i for i in triangles)
        elements.append({
            "key": f"{source}/{uid}" if source else uid, "uid": uid, "source": source,
            "name": name, "type": kind if kind is not None else name,
            "ifcClass": "Ifc" + cls, "level": levels[level],
            "vertices": v, "indices": t, "color": colour, "properties": props,
        })

    b = _box
    add("site", "Slab", "Basamento", 0, "#aaa9a1", b(-2.45, -4.1, -.33, 19, 12.1, -.04))
    add("court", "Slab", "Corte in pietra", 0, "#e3dfd4", b(-2.45, -4.1, -.04, 19, 12.1, 0))
    add("entry", "StairFlight", "Scala d'ingresso", 0, "#cbc8bc",
        *(b(5.6, -2.21 + i*.48, 0, 10, -1.75 + i*.48, .15*(i+1)) for i in range(4)))
    add("path", "Slab", "Lastre pedonali", 0, "#f7f5ef",
        *(b(5.6 + i*1.11, -4.07, 0, 6.68 + i*1.11, -2.25, .012) for i in range(4)))
    add("terrace", "Slab", "Terrazza d'ingresso", 0, concrete, b(-.45, -.31, 0, 16.85, 10.2, .6),
        bearing=True)
    add("canopy", "Plate", "Pensilina d'ingresso", 0, rail, b(6.22,.57,3.22,10.09,1.388,3.32))
    add("handles", "DiscreteAccessory", "Maniglioni in acciaio", 0, "#d2d2c8",
        b(7.92,1.296,1.20,7.99,1.388,2.32), b(8.21,1.296,1.20,8.28,1.388,2.32))
    for k, (x, y, xx, yy) in enumerate(((-2.1,-3.7,4.8,-.77), (10.8,-3.7,18.6,-.77),
                                        (17.4,.4,18.6,11.4), (-1.9,1.6,-1,10.7))):
        add(f"bed{k}", "BuildingElementProxy", "Aiuola", 0, "#98aa78", b(x, y, 0, xx, yy, .11))
    add("hedges", "BuildingElementProxy", "Siepi d'ingresso", 0, "#7a9557",
        b(1.31,-3.13,.11,3.99,-2.64,.61), b(11.23,-3.31,.11,15.67,-2.71,.57))
    for k, (x, y, h, r) in enumerate(((-1.02,-2.1,2.8,1.17),(1.18,-2.43,1.9,.78),
                                        (17.4,-2.12,2.45,1.1),(18.12,8.68,2.78,1.18))):
        add(f"trunk{k}", "BuildingElementProxy", "Tronco", 0, "#755439",
            b(x-.08, y-.08, .11, x+.08, y+.08, h-.88*r))
        add(f"tree{k}", "BuildingElementProxy", "Chioma", 0, ["#6f955a","#91a754"][k%2],
            _crown(x,y,h,r))
    # Two placements of the same linked module. Deliberately repeat its native IDs.
    for instance, x in (("str-A", 1.), ("str-B", 8.65)):
        for floor, z in enumerate((.6, 4.2)):
            for i in range(2):
                for j in range(2):
                    a, c = x + i*6.4, 1.65 + j*7.1
                    add(f"c{floor}-{i}{j}", "Column", "Pilastro 30 × 30", floor, concrete,
                        b(a, c, z, a+.3, c+.3, z+3.08), source=instance, bearing=True)
                add(f"b{floor}-{i}", "Beam", "Trave in calcestruzzo", floor, concrete,
                    b(x+i*6.4, 1.65, z+3.08, x+i*6.4+.3, 9.05, z+3.25),
                    source=instance, bearing=True)

    # Each pane is independent. Mullions are grouped per elevation and floor.
    for floor, z in enumerate((.6, 4.2, 7.8)):
        left, front = [(0.,1.42),(.1,.45),(4.65,1.32)][floor]
        right, back, head = 16.2, 9.68, z+3.25
        line = -.8 if floor != 2 else .24
        start = -.84 if floor != 2 else 3.78
        add(f"slab{floor+1}", "Slab", "Solaio a sbalzo", floor+1, white,
            b(start, line, head, 17.16, 10.48, head+.35), bearing=True)
        add(f"soffit{floor}", "Plate", "Fascia di coronamento", floor, "#485352",
            b(left-.09, front-.17, head-.18, right+.09, back+.12, head))
        for side in ("south", "east", "north", "west"):
            horizontal = side in ("south", "north")
            fixed = {"south":front,"east":right,"north":back,"west":left}[side]
            a, end = (left, right) if horizontal else (front, back)
            n = ((12 if floor != 2 else 8) if horizontal else 6)
            pitch = (end-a)/n

            def panel(lo, hi, half, bottom=z, top=head-.18):
                if horizontal:
                    return b(lo, fixed-half, bottom, hi, fixed+half, top)
                return b(fixed-half, lo, bottom, fixed+half, hi, top)

            # The north and west elevations contain an opaque service enclosure.
            stop = 2 if side == "west" else 3 if side == "north" else 0
            if stop:
                rated = floor == 0 or (version >= 2 and side == "north")
                add(f"w-{floor}-{side}", "Wall", "Parete perimetrale", floor, "#e1dcd2",
                    panel(a, a+pitch*stop, .145), rating="REI60" if rated else None,
                    bearing=False if floor != 2 or side != "west" else None)
            for j in range(stop, n):
                opening = floor == 0 and side == "south" and j in (5,6)
                shade = glass[(j//2 + floor + (side=="east")) % len(glass)]
                add(f"panel-{floor}-{side}-{j}", "Door" if opening else "Window",
                    "Porta vetrata" if opening else "Vetrata a tutta altezza", floor,
                    "#2c4750" if opening else shade, panel(a+j*pitch+.034, a+(j+1)*pitch-.034, .032),
                    rating=("EI30" if opening and (j==5 or version==3) else None),
                    reference=(side != "east" or j != 3 or (floor == 1 and version == 3)))
            add(f"frame-{floor}-{side}", "Member", "Montanti in alluminio", floor, rail,
                *(panel(a+j*pitch-.034,a+j*pitch+.034,.074) for j in range(stop,n+1)))
            add(f"rail-{floor}-{side}", "Member", "Traversi di facciata", floor, rail,
                panel(a+pitch*stop,end,.087,z+.015,z+.10),
                panel(a+pitch*stop,end,.087,z+2.49,z+2.54))
        # Interior partitions, core, furniture and shafts are visible in section.
        add(f"core{floor}", "Wall", "Setto del nucleo", floor, concrete,
            b(10.1, 5.02, z, 10.34, 9.56, head-.18), rating="REI90", bearing=True)
        add(f"partition{floor}", "Wall", "Parete sala riunioni", floor, "#edece4",
            b(10.34, 5.02, z, 12.8, 5.17, head-.18), b(13.82, 5.02, z, 16.14, 5.17, head-.18),
            b(12.8, 5.02, z+2.3, 13.82, 5.17, head-.18), bearing=False,
            rating="EI60" if version>1 else None)
        offset = .15 if version == 3 and floor == 1 else 0
        add(f"door{floor}", "Door", "Porta sala riunioni", floor, wood,
            b(12.8,5.06,z,13.82,5.13,z+2.3), rating="EI30" if floor != 2 else None)
        add(f"desk{floor}", "FurnishingElement", "Tavolo in rovere", floor, "#c89a71",
            b(11.6+offset,6.6,z+.7,14.6+offset,7.7,z+.78),
            *(b(11.9+offset+i*2.3,6.75,z,12+offset+i*2.3,7.55,z+.7) for i in range(2)))
        for idx, (x, n) in enumerate((((.5,9),(10.3,12)), ((.5,15),(13.,9)), ((5.,11),))[floor]):
            add(f"screen-{floor}-{idx}", "Member", "Frangisole in larice", floor,
                cedar if (idx+floor)%2 else wood,
                *(b(x+i*.29,front-.48,z+.045,x+.105+i*.29,front-.12,head-.06) for i in range(n)))
        if floor < 2 or version == 3:
            add(f"east-{floor}", "Member", "Frangisole est", floor, cedar,
                *(b(right+.11,back-.34-i*.28,z+.045,right+.55,back-.23-i*.28,head-.06)
                  for i in range(12)))
        if floor == 1:
            add("portal", "Wall", "Portale in calcestruzzo", floor, concrete,
                b(5.33, -.68, z, 5.56, .28, z+3.25), bearing=True, rating="REI60")
            add("gallery-bed", "BuildingElementProxy", "Fioriera della loggia", floor, white,
                b(9.98,-.64,4.2,12.56,-.1,4.57))
            add("gallery-hedge", "BuildingElementProxy", "Siepe della loggia", floor, "#749456",
                b(10.01,-.61,4.57,12.53,-.13,5.))

    # Roof garden and the gallery on the west end of the penthouse.
    add("deck", "Plate", "Pedana in legno", 2, "#c39561", b(-.44,-.35,7.8,4.4,10,7.85))
    add("fence", "Railing", "Parapetto della terrazza", 2, rail,
        b(-.44,-.35,8.83,4.4,-.29,8.9), b(-.44,-.29,8.83,-.38,10,8.9),
        b(-.38,9.94,8.83,4.4,10,8.9),
        *(b(-.44, -.35+i*1.14, 7.85, -.39, -.30+i*1.14, 8.83) for i in range(10)),
        *(b(.75+i*1.19, -.35, 7.85, .80+i*1.19, -.30, 8.83) for i in range(4)))
    add("border", "Plate", "Coronamento del tetto", 3, "#f7f6f1",
        b(3.78,.24,11.4,17.16,.44,11.63), b(3.78,10.28,11.4,17.16,10.48,11.63),
        b(3.78,.44,11.4,3.98,10.28,11.63), b(16.96,.44,11.4,17.16,10.28,11.63))
    add("roof", "Plate", "Ghiaia di copertura", 3, "#bcbdb4", b(3.98,.44,11.4,16.96,10.28,11.46))
    if version == 1:
        add("vent", "BuildingElementProxy", "Impianto provvisorio", 3, "#80898e",
            b(6.7,5.7,11.46,10.2,8.6,12.15), reference=False)
    if version >= 2:
        add("green", "Plate", "Tetto verde", 3, "#95a96c", b(4.42,.85,11.46,16.52,3.12,11.54))
        for k in range(2):
            add(f"planter{k}", "BuildingElementProxy", "Fioriera", 2, white,
                b(.1,.16+6.5*k,7.85,3.68,.98+6.5*k,8.35))
            add(f"hedge{k}", "BuildingElementProxy", "Siepe", 2, "#738e52",
                b(.2,.25+6.5*k,8.35,3.58,.89+6.5*k,8.85))
    if version == 3:
        for row in range(2):
            add(f"solar{row}", "Plate", "Pannelli fotovoltaici", 3, "#3f606c",
                *(b(5.04+i*1.24,4.66+row*2.26,11.49,6.21+i*1.24,6.54+row*2.26,11.66)
                  for i in range(8)))
    return meta, elements
