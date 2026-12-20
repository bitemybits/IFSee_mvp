"""Start the local IFSee appliance. Ctrl+C drains the active sync before shutdown."""
import argparse
import http.client
import json
import logging
from logging.handlers import RotatingFileHandler
import os
from pathlib import Path
import threading
import webbrowser

from .server import LocalServer, watch
from .store import Repository


def seed(repo):
    from .demo import demo
    try:
        for v in range(1,4):
            uid = f"{v:032x}"
            if uid not in repo.ids:
                repo.ingest(*demo(v),uid=uid)
    except Exception as e:
        logging.exception("Demo")
        repo.failure("Demo", str(e)[:320])


def main():
    cli = argparse.ArgumentParser(description="IFSee Sync")
    cli.add_argument("--home", type=Path, default=Path(os.environ.get("LOCALAPPDATA", Path.home()/".local/share"))/"IFSee"/"Sync")
    cli.add_argument("--port",type=int)
    cli.add_argument("--demo",action="store_true")
    cli.add_argument("--bridge",action="store_true",help="Non aprire il browser")
    args=cli.parse_args()
    root = args.home.absolute()
    if args.demo:
        root = root/"demo"
    root.mkdir(parents=True,exist_ok=True)
    port = args.port or (8742 if args.demo else 8741)
    url=f"http://127.0.0.1:{port}/"
    try:
        httpd=LocalServer(port)
    except OSError:
        conn=http.client.HTTPConnection("127.0.0.1",port,timeout=4)
        try:
            conn.request("GET","/api/health")
            if json.loads(conn.getresponse().read(256)).get("app") != "IFSee":
                raise RuntimeError("Porta in uso")
        finally:
            conn.close()
        if not args.bridge:
            webbrowser.open(url)
        return
    with httpd:
        logging.basicConfig(level=logging.INFO, handlers=[
            RotatingFileHandler(root/"ifsee.log",maxBytes=2000000,backupCount=3,encoding="utf8"),
            logging.StreamHandler()], format="%(asctime)s %(levelname)s %(message)s")
        repo = Repository(root/"data", background=True)
        httpd.repo = repo
        stop = threading.Event()
        if args.demo:
            task=threading.Thread(target=seed,args=(repo,))
        else:
            httpd.inbox=root/"inbox"
            task=threading.Thread(target=watch,args=(repo,httpd.inbox,stop))
        task.start()
        print("IFSee Sync ·",url,flush=True)
        try:
            if not args.bridge:
                threading.Timer(.35,webbrowser.open,args=(url,)).start()
            httpd.serve_forever(poll_interval=.2)
        except KeyboardInterrupt:
            pass
        finally:
            stop.set()
            task.join()
            httpd.server_close()
            repo.close()


if __name__=="__main__":
    main()
