import argparse
import errno
import json
import socket
import threading
import webbrowser
from http.client import HTTPConnection, HTTPException

import uvicorn

from backend.server import OpenRequest, app, load


def running(port):
    conn = HTTPConnection("127.0.0.1", port, timeout=1)
    try:
        conn.request("GET", "/api/health", headers={"X-Analyzer": "1"})
        res = conn.getresponse()
        return (
            res.status == 200
            and json.loads(res.read(1024)).get("app") == "slam-analyzer"
        )
    except (OSError, HTTPException, ValueError, AttributeError):
        return False
    finally:
        conn.close()


def main():
    parser = argparse.ArgumentParser(description="SLAM Analyzer")
    parser.add_argument("directory", nargs="?", default="")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args()
    if args.directory:
        load(OpenRequest(path=args.directory))
    with socket.socket() as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            sock.bind(("127.0.0.1", args.port))
        except OSError as exc:
            if exc.errno != errno.EADDRINUSE:
                raise
            if not args.directory and running(args.port):
                url = f"http://127.0.0.1:{args.port}/"
                print("SLAM Analyzer 已在运行", url)
                if not args.no_browser:
                    webbrowser.open(url)
                return
            parser.error(f"端口 {args.port} 已占用。可用 --port 0 自动分配空闲端口。")
        url = f"http://127.0.0.1:{sock.getsockname()[1]}/"
        print("SLAM Analyzer", url, flush=True)
        if not args.no_browser:
            threading.Timer(0.8, webbrowser.open, args=(url,)).start()
        uvicorn.Server(uvicorn.Config(app, access_log=False)).run(sockets=[sock])


if __name__ == "__main__":
    main()
