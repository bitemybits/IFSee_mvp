"""Freeze the actual demo database and three checked IFC exports into a portable HTML."""
from pathlib import Path
import argparse
import base64
import html as markup
import gzip
import json
import re
import tempfile

from ifsee.capture import encode
from ifsee.demo import demo
from ifsee.quality import csv_report
from ifsee.store import Repository, APP

WEB = APP / "web"


def text(script):
    return (WEB/script).read_text(encoding="utf8")


def generate(out, viewer_dir=None):
    with tempfile.TemporaryDirectory() as tmp:
        repo = Repository(Path(tmp)/"data")
        fixtures = {}
        try:
            for v in range(1,4):
                revision = repo.ingest(*demo(v))
                uid = revision["id"]
                route = "/api/exports/"+uid+"/"
                quality = repo.quality(uid)
                fixtures[route+"preview"] = {"elements":list(repo.preview(uid))}
                fixtures[route+"quality"] = quality
                fixtures[route+"quality.csv"] = csv_report(quality).decode()
                fixtures[route+"model.ifc"] = repo.publish(uid).read_text(encoding="ascii")
                print(v,revision["count"],revision["quality"],flush=True)
            fixtures["/api/exports"] = repo.summary()
        finally:
            repo.close()
    payload = base64.b64encode(gzip.compress(encode(fixtures),compresslevel=9,mtime=0)).decode()
    html=text("index.html")
    html=re.sub(r'<link rel="stylesheet" href="./(.*?)">',lambda m:'<style>'+text(m[1])+'</style>',html)
    viewer=text("viewer.js").replace("export function","function")
    screener=text("screener.js").replace("export function","function").replace(
        "csv.href = url + '.csv';",
        """csv.href = URL.createObjectURL(new Blob([archive[url + '.csv']],{type:'text/csv;charset=utf-8'}));
        csv.download = 'IFSee-V0' + revision.version + '.csv';
        dialog.addEventListener('close', () => URL.revokeObjectURL(csv.href), {once:true});""")
    app=text("app.js").replace("import('./viewer.js')","viewerModule").replace(
        "import('./screener.js')","screenModule").replace("'Server locale'","'Demo offline'").replace(
        "La pubblicazione avviene al primo download della versione e ha un tempo separato.",
        "I tempi sono stati misurati durante la creazione della demo. I tre file IFC sono incorporati nella pagina.").replace(
        "timer = setTimeout(poll, active.length || downloads.size ? 1200 : (document.hidden ? 15000 : 4000));","")
    if viewer_dir:
        source = (viewer_dir/"viewer.js").read_bytes()
        licenses = (viewer_dir/"licenses.txt").read_text(encoding="utf-8")
        html = html.replace("</body>", '<template id="thatopen-licenses"><pre>' +
                            markup.escape(licenses) + '</pre></template></body>')
        packed = base64.b64encode(gzip.compress(source, compresslevel=9, mtime=0)).decode()
        app = """
let bundled;
async function thatOpenModule(){
  if (!bundled) {
    const bytes = Uint8Array.from(atob('__ENGINE__'), c=>c.charCodeAt(0));
    const body = new Blob([bytes]).stream().pipeThrough(new DecompressionStream('gzip'));
    const module = new Blob([await new Response(body).arrayBuffer()], {type:'text/javascript'});
    const url = URL.createObjectURL(module);
    try { bundled = await import(url); } finally { URL.revokeObjectURL(url); }
  }
  return bundled;
}
""".replace("__ENGINE__", packed) + app.replace("import('./thatopen/viewer.js')","thatOpenModule()").replace(
            "if (location.protocol !== 'file:') {", "{").replace(
            "localStorage.getItem('ifsee.engine') === 'thatopen'", "localStorage.getItem('ifsee.engine') !== 'ifsee'")
    script="""
const packed = Uint8Array.from(atob('__PAYLOAD__'), c=>c.charCodeAt(0));
const archive = await new Response(new Blob([packed]).stream().pipeThrough(new DecompressionStream('gzip'))).json();
const fetch = async function(path, options={}){
  if(!Object.hasOwn(archive,path)) return new Response('',{status:404});
  const data=archive[path];
  return new Response(typeof data==='string'?data:JSON.stringify(data));
};
const viewerModule = (()=>{__VIEWER__
return {createViewer};})();
const screenModule = (()=>{__SCREEN__
return {openScreener};})();
__APP__
""".replace('__PAYLOAD__',payload).replace('__VIEWER__',viewer).replace('__SCREEN__',screener).replace('__APP__',app)
    assert '</script' not in script
    html=html.replace('<script src="./app.js" type="module"></script>', '<script type="module">'+script+'</script>')
    html=html.replace('<span class="if-area">Esportazioni</span>', '<span class="if-area">Esportazioni · Demo</span>')
    out.write_text(html,encoding="utf8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("--viewer-dir", type=Path, help="Bundle That Open and the license notices")
    args = parser.parse_args()
    generate(args.out, args.viewer_dir)
