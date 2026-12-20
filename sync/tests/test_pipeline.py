"""Real RocksDB, native IFC and local HTTP tests. No Revit runtime required."""
from concurrent.futures import ThreadPoolExecutor
import copy
import csv
import http.client
from io import StringIO
import json
from pathlib import Path
import shutil
import tempfile
import threading
import unittest
from unittest.mock import patch

import ifcopenshell as ifc
from ifcopenshell import geom, validate
from ifsee.capture import timestamp, gid
from ifsee.demo import demo
from ifsee.store import Repository
from ifsee.server import LocalServer, ingest_next
from ifsee.quality import csv_report

FIX = Path(__file__).parent / "fixtures"


def example():
    meta = dict(format=1, modelId="model-X", name="Edificio É", revision="01", startedAt=timestamp(),
                workshared=False, warnings=[], links=[], captureSeconds=0.456)
    item = dict(uid="xx",key="xx",name="Parete",type="A",ifcClass="IfcWall",source="",level="P0",
                properties={"LoadBearing":False,"Reference":"R1","FireRating":"EI30","Index":0},
                vertices=[0,0,0,2,0,0,0,1,0],indices=[0,1,2])
    return meta,[item,dict(copy.deepcopy(item), key="yy",uid="yy")]


class Pipeline(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name)
        self.repo = Repository(self.path/"data")

    def tearDown(self):
        self.repo.close()
        self.temp.cleanup()

    def test_incremental_move_property_geometry_and_history(self):
        meta, rows = example()
        first = self.repo.ingest(meta, rows)
        self.assertTrue((self.repo.models / first["id"] / "model.rdb"/"CURRENT").exists())
        self.assertEqual([],list(self.path.rglob("*.ifc")))
        self.assertEqual(first["quality"]["failed"],0)
        self.assertGreaterEqual(first["seconds"], meta["captureSeconds"])
        rows[1]["properties"]["FireRating"]="EI60"
        rows[1]["vertices"]=[1,0,0,4,0,0,1,1,0]
        second = self.repo.ingest(meta, rows)
        self.assertEqual((second["mode"],second["modified"],second["unchanged"]), ("incremental",1,1))
        third = self.repo.ingest(meta, rows)
        self.assertEqual((third["mode"],third["snapshot"]), ("reused",second["id"]))
        self.repo.close()
        self.repo = Repository(self.path/"data")
        self.assertEqual(len(self.repo.summary()["exports"]),3)
        for item, rating, offset, span in [(second, "EI60",1.,3.),(first, "EI30",0.,2.)]:
            path = self.repo.publish(item["id"])
            self.assertTrue(path.read_bytes().startswith(b"ISO-10303-21;"))
            m=ifc.open(path)
            w=m.by_guid(gid("model-X","product","yy"))
            self.assertEqual(w.ObjectPlacement.RelativePlacement.Location.Coordinates[0],offset)
            self.assertEqual(w.Representation.Representations[0].Items[0].Coordinates.CoordList[1][0],span)
            self.assertEqual({p.Name:p.NominalValue.wrappedValue for r in w.IsDefinedBy
                for p in r.RelatingPropertyDefinition.HasProperties}["FireRating"],rating)
            self.assertGreater(self.repo.get(item["id"])["ifcSeconds"],0)
        path.write_bytes(b"damaged")
        self.assertGreater(self.repo.publish(first["id"]).stat().st_size,1000)

    def test_structure_and_profiles(self):
        meta,rows = example()
        first = self.repo.ingest(meta, rows)
        del rows[1]["properties"]["FireRating"]
        rows[1]["name"]="=1+1"
        second = self.repo.ingest(meta, rows)
        self.assertEqual(second["mode"],"rebuilt")
        self.assertEqual(second["quality"]["affected"],1)
        self.assertTrue(self.repo.publish(second["id"]).exists())
        check = self.repo.quality(second["id"])
        self.assertEqual(check["issues"][0]["missing"],["fire"])
        csvrow = list(csv.reader(StringIO(csv_report(check).decode('utf-8-sig')),delimiter=';'))[1]
        self.assertEqual(csvrow[0],"'=1+1")
        self.repo.rules.write_text(json.dumps(dict(name="Custom",rules=[
            dict(id="code",label="Indice",field="properties.Index",classes=[])])))
        third=self.repo.ingest(meta,rows)
        self.assertEqual(third["quality"]["percent"],100)
        self.assertEqual(self.repo.quality(second["id"]),check)
        removed=self.repo.ingest(meta, rows[:1])
        self.assertEqual(removed["removed"],1)
        self.assertEqual(len(ifc.open(self.repo.publish(removed["id"])).by_type("IfcWall")),1)
        self.assertEqual(len(ifc.open(self.repo.publish(first["id"])).by_type("IfcWall")),2)

    def test_spool_worksharing_repeated_nested_and_mirrored_links(self):
        inbox=self.path/"inbox"
        inbox.mkdir()
        job=inbox/("d"*32+".partial")
        shutil.copytree(FIX,job)
        self.assertFalse(ingest_next(self.repo,inbox))
        job.rename(job.with_suffix(".ready"))
        self.assertTrue(ingest_next(self.repo,inbox))
        rec=self.repo.summary()["exports"][0]
        self.assertTrue(rec["workshared"] and rec["unsaved"])
        self.assertTrue(rec["warnings"])
        self.assertEqual(sum(link["loaded"] for link in rec["links"]),4)
        data=list(self.repo.preview(rec["id"]))
        self.assertEqual(len({x["guid"] for x in data}),5)
        self.assertEqual(len({x["uid"] for x in data}),1)
        self.assertEqual(len({tuple(x["vertices"]) for x in data}),5)
        m=ifc.open(self.repo.publish(rec["id"]))
        self.assertEqual(len(m.by_type("IfcWall")),5)
        settings=geom.settings()
        settings.set("use-world-coords",True)
        for item in data:
            s=geom.create_shape(settings, m.by_guid(item["guid"]))
            xyz=s.geometry.verts
            expected=item["vertices"]
            for dim in range(3):
                self.assertAlmostEqual(min(xyz[dim::3]),min(expected[dim::3]),7)
                self.assertAlmostEqual(max(xyz[dim::3]),max(expected[dim::3]),7)
        shutil.copytree(FIX, job.with_suffix(".ready"))
        self.assertTrue(ingest_next(self.repo,inbox))
        self.assertEqual(len(self.repo.ids),1)

    def test_isolated_failure(self):
        meta, rows=example()
        with self.assertRaises(ValueError):
            self.repo.ingest(meta,rows+rows)
        with self.assertRaises(ValueError):
            self.repo.ingest(meta,[dict(rows[0],indices=[1,2,3])])
        old=self.repo.ingest(meta,rows)
        rows[0]["name"]="Changed"
        with patch("ifsee.store.native",side_effect=RuntimeError("failure")):
            with self.assertRaises(RuntimeError):
                self.repo.ingest(meta,rows)
        self.assertEqual(self.repo.ids,[old["id"]])
        self.assertFalse(list(self.repo.stage.iterdir()))
        self.assertTrue(self.repo.publish(old["id"]).exists())

    def test_actual_demo(self):
        for version in (1,2,3):
            meta,rows=demo(version)
            rec=self.repo.ingest(meta,rows)
            m=ifc.open(self.repo.publish(rec["id"]))
            log=validate.json_logger()
            validate.validate(m, log, express_rules=True)
            self.assertFalse(log.statements,str(log.statements[:2]))
            self.assertEqual(len(m.by_type("IfcElement")),len(rows))
            self.assertGreater(len(m.by_type("IfcStyledItem")),0)
            self.assertEqual(rec["quality"]["failed"], sum(len(o["missing"]) for o in self.repo.quality(rec["id"])["issues"]))
            settings=geom.settings()
            for product in m.by_type("IfcElement"):
                shape=geom.create_shape(settings,product)
                self.assertTrue(shape.geometry.verts and shape.geometry.faces)
        self.assertEqual(rec["quality"]["failed"],6)

    def test_all_bridge_classes(self):
        meta,(row,_)=example()
        classes=("Wall Slab Door Window Column Beam Roof Covering Member Plate Furniture Stair StairFlight "
                 "Railing Ramp PipeSegment PipeFitting DuctSegment DuctFitting AirTerminal LightFixture "
                 "SanitaryTerminal BuildingElementProxy").split()
        rec=self.repo.ingest(meta,[dict(row,key=c,uid=c,ifcClass="Ifc"+c) for c in classes])
        path = self.repo.publish(rec["id"])
        m=ifc.open(path)
        self.assertEqual(len(m.by_type("IfcElement")),len(classes))

    def test_local_api_and_concurrent_download(self):
        meta,rows=example()
        rec=self.repo.ingest(meta,rows)
        api="/api/exports/"+rec["id"]+"/"
        def get(url,**headers):
            c=http.client.HTTPConnection('127.0.0.1',server.server_port,timeout=50)
            c.request("GET",url,headers=headers)
            res=c.getresponse()
            data=res.read()
            c.close()
            return res.status,data
        with LocalServer(0,self.repo) as server:
            t=threading.Thread(target=server.serve_forever)
            t.start()
            try:
                self.assertEqual(get('/')[0],200)
                self.assertEqual(get('/../profile.json')[0],404)
                self.assertEqual(get('/api/exports', Host="external.invalid")[0],403)
                self.assertEqual(get('/api/exports', Origin="https://example.com")[0],403)
                self.assertEqual(json.loads(get(api+"quality")[1])["total"],12)
                self.assertEqual(len(json.loads(get(api+"preview")[1])["elements"]),2)
                with ThreadPoolExecutor(2) as pool:
                    a,b=pool.map(get,[api+"model.ifc"]*2)
                    self.assertEqual(a[0],200)
                    self.assertEqual(a,b)
            finally:
                server.shutdown()
                t.join()


if __name__ == "__main__":
    unittest.main()
