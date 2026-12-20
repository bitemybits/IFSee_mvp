"""Binary mesh storage and preview tests. Optional desktop exercise via --chromium PATH."""
import base64
import math
from pathlib import Path
import struct
import sys
import unittest
from zlib import crc32

from ifsee.capture import digest, normalize
from ifsee.demo import demo, _box
from ifsee.mesh import binary_preview, pack, unpack


def boxes():
    rows, meshes = [], {}
    for index, (x, width) in enumerate([(-4.,2.), (0.,1.), (4.,2.)]):
        pts, faces = _box(x-width/2, -1., 0., x+width/2, 1., 1.)
        raw = dict(uid=f"id{index}", key=f"box{index}", source="", ifcClass="IfcWall",
                   level="L0", name=f"Muro {index}", type="T", properties={"Index":index},
                   vertices=[xyz for point in pts for xyz in point], indices=faces)
        item, shape = normalize(raw, "preview", set())
        rows.append(item)
        meshes[item["shape"]] = pack(shape)
    return rows, meshes


class MeshTests(unittest.TestCase):
    def test_canonical_roundtrip(self):
        meta, rows = demo(1)
        for row in rows:
            item, shape = normalize(row, meta["modelId"], {link["key"] for link in meta["links"]})
            packed = pack(shape)
            self.assertEqual(len(packed),16+8*len(shape["vertices"])+4*len(shape["indices"]))
            self.assertEqual(digest(unpack(packed)),item["shape"])

    def test_invalid_data(self):
        shape = dict(vertices=[0.,0.,0.,1.,0.,0.,0.,1.,-0.], indices=[0,1,2])
        packed = pack(shape)
        self.assertEqual(struct.unpack_from("<4sII",packed), (b"IFM1",3,1))
        self.assertEqual(digest(unpack(packed)),digest(shape))
        for indices in [[False,1,2], [0,1], [0,1,3], [0,1,-1]]:
            with self.assertRaises(ValueError):
                pack(dict(shape,indices=indices))
        for bad in [None, b"", packed[:-1], packed+b"x", b"oops"+packed[4:], packed[:-1]+b"x"]:
            with self.assertRaises(ValueError):
                unpack(bad)

    def test_packed_and_python_validation_agree(self):
        # Immutable bytes use the C++ companion when installed. Mutable buffers
        # always exercise Python, including when both use the same valid CRC.
        packed = pack(dict(vertices=[-2.e9,0.,0.,1.,0.,0.,0.,2.e9,-0.], indices=[0,1,2]))
        self.assertEqual(digest(unpack(packed)), digest(unpack(bytearray(packed))))
        for position, kind, value in [(16,"<d",math.inf), (24,"<d",math.nan), (32,"<d",-math.inf),
                                      (80,"<d",2.e9+1), (16,"<d",-2.e9-1),
                                      (-12,"<I",0xffffffff), (-4,"<I",3)]:
            blob = bytearray(packed)
            struct.pack_into(kind, blob, position, value)
            struct.pack_into("<I",blob,12,crc32(blob[16:]))
            for buf in (blob, bytes(blob)):
                with self.assertRaises(ValueError):
                    unpack(buf)

    def test_preview_loads_each_shape_once(self):
        rows, meshes = boxes()
        loads = []
        def fetch(shape):
            loads.append(shape)
            return meshes[shape]
        body = b"".join(binary_preview(rows, fetch))
        self.assertEqual(rows[0]["shape"], rows[2]["shape"])
        self.assertNotEqual(rows[0]["origin"], rows[2]["origin"])
        self.assertEqual(loads, list(meshes))
        self.assertEqual(body[:4],b"IFP1")
        self.assertEqual(body[-8:],struct.pack("<II",0,3))
        for data in meshes.values():
            self.assertEqual(body.count(data),1)
        for invalid in [rows+[rows[0]], [dict(rows[0], origin=[1,2])]]:
            with self.assertRaises(ValueError):
                b"".join(binary_preview(invalid, fetch))
        with self.assertRaises(ValueError):
            b"".join(binary_preview(rows,lambda key:None))


def check_browser(chromium):
    """Exercise fragmented responses, instance picking, isolation and both renderers."""
    from playwright.sync_api import sync_playwright
    web = Path(__file__).resolve().parents[1]/"web"
    rows, meshes = boxes()
    data = base64.b64encode(b"".join(binary_preview(rows,meshes.__getitem__))).decode()
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=chromium,
            args=["--use-gl=angle","--use-angle=swiftshader","--enable-unsafe-swiftshader"])
        for software in [False,True]:
            page = browser.new_page(viewport=dict(width=900,height=600))
            errors = []
            page.on("pageerror",lambda e:errors.append(str(e)))
            page.set_content('<body style="margin:0"><div id="model" style="width:900px;height:600px"></div></body>')
            page.add_style_tag(path=web/"viewer.css")
            page.add_script_tag(content=(web/"viewer.js").read_text(encoding="utf8").replace("export function","function"))
            page.evaluate("""async ({b64, software})=>{
              if(software) {
                const get = HTMLCanvasElement.prototype.getContext;
                HTMLCanvasElement.prototype.getContext=function(t,...args){
                  return t==='webgl2' ? null : get.call(this,t,...args);
                };
              }
              const body=Uint8Array.from(atob(b64),x=>x.charCodeAt(0));
              const stream=bytes=>new Response(new ReadableStream({start(c){
                for(let i=0;i<bytes.length;i+=11)c.enqueue(bytes.subarray(i,i+11));
                c.close();
              }}));
              for(const invalid of [body.slice(0,-8),body.slice(0,120),body.slice(1),new Uint8Array([...body,1])]){
                let failed=false;
                try {await loadBinaryPreview(stream(invalid));} catch {failed=true;}
                if(!failed) throw Error('Accepted incomplete stream');
              }
              const data=await loadBinaryPreview(stream(body));
              if(data.elements[0].vertices!==data.elements[2].vertices)throw Error('Duplicate mesh');
              const scene=prepare(data.elements,!software);
              if(scene.groups.length!==(software?0:1))throw Error('Instance groups');
              if(scene.vertices.length!==(software?3:2)*8*4)throw Error('Shared vertices');
              window.app=createViewer(document.querySelector('#model'),data);
              if(!software && !document.querySelector('canvas').getContext('webgl2')) throw Error('WebGL2 missing');
            }""",dict(b64=data,software=software))
            page.locator('[data-act=top]').click()
            page.wait_for_timeout(300)
            for i,x in enumerate((151,450,749)):
                page.mouse.click(x,300)
                assert page.locator(".ifv-info strong").inner_text()==f"Muro {i}",(software,i)
            light = page.screenshot(clip=dict(x=10,y=150,width=30,height=30))
            page.evaluate("""()=>{document.documentElement.dataset.theme='dark';
                window.dispatchEvent(new Event('ifsee-theme'));}""")
            page.wait_for_timeout(180)
            dark = page.screenshot(clip=dict(x=10,y=150,width=30,height=30))
            assert dark!=light
            for i in (0,2,1):
                assert page.evaluate("key=>app.focus(key)",f"box{i}")
                page.wait_for_timeout(160)
                page.mouse.click(330,300)
                assert page.locator(".ifv-info").is_visible()
                assert page.locator(".ifv-info strong").inner_text()==f"Muro {i}"
            assert not errors, errors
            page.evaluate("app.destroy()")
            if not software:
                # A failed GPU allocation leaves the canvas blank without a JS exception.
                page.evaluate("""()=>{
                  const proto=WebGL2RenderingContext.prototype, upload=proto.bufferData;
                  proto.bufferData=function(){proto.bufferData=upload; this.bufferData(-1,0,0);};
                  window.app=createViewer(document.querySelector('#model'),{elements:[
                    {key:'a',vertices:[0,0,0,1,0,0,0,1,0],indices:[0,1,2]}
                  ]});
                }""")
                assert 'memoria video' in page.locator('.ifv-message').inner_text(timeout=2000)
                assert not page.locator('canvas').count()
                page.evaluate("app.destroy()")
            page.close()
        browser.close()
    print("PASS fragmented mesh stream, GPU and software picking, isolation and theme redraw")


if __name__ == "__main__":
    if len(sys.argv)==3 and sys.argv[1]=="--chromium":
        check_browser(sys.argv[2])
    else:
        unittest.main()
