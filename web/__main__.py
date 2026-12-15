"""Start the RRBP DocGen web server:   python -m web   [--host 0.0.0.0] [--port 8000]

Environment variables:
    RRBP_DOCGEN_HOME   data folder (database, templates, letterheads, outputs, backups)
    DOCGEN_HOST        default 0.0.0.0 (reachable from other PCs on the office network)
    DOCGEN_PORT        default 8000
"""
import argparse
import os
import socket

import uvicorn


def lan_ip() -> str:
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("10.255.255.255", 1))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return "127.0.0.1"


def main():
    ap = argparse.ArgumentParser(description="RRBP DocGen web server")
    ap.add_argument("--host", default=os.environ.get("DOCGEN_HOST", "0.0.0.0"))
    ap.add_argument("--port", type=int, default=int(os.environ.get("DOCGEN_PORT", "8000")))
    a = ap.parse_args()
    print(f"\n  RRBP DocGen web  |  RRBP Advisors  |  www.rrbp.in\n"
          f"  On this PC:            http://localhost:{a.port}\n"
          f"  From other office PCs: http://{lan_ip()}:{a.port}\n"
          f"  Press Ctrl+C to stop.\n", flush=True)
    uvicorn.run("web.app:app", host=a.host, port=a.port, proxy_headers=True, forwarded_allow_ips="*",
                log_level="warning")


if __name__ == "__main__":
    main()
