#!/usr/bin/python3 -I
"""Restricted SSH command: install one GigaChat key; no shell, no sudo."""
import fcntl
import hmac
import json
import os
import re
import stat
import sys
import urllib.request
from pathlib import Path

TARGET=Path("/etc/marketradar-gigachat/credentials")
URL="https://api.aistudio.giga.chat/v1/models"

def main():
    if len(sys.argv)!=1:
        return 64
    raw=sys.stdin.buffer.read(4097)
    if not re.fullmatch(rb"[!-~]{1,4096}",raw):
        print("KEY INSTALL REFUSED: invalid input",file=sys.stderr)
        return 65
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self,*args,**kwargs): return None
    opener=urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect())
    try:
        # Validate reachability and authorization on the actual VPS before
        # storing anything. No completion or paid fallback is requested.
        req=urllib.request.Request(URL,headers={"Authorization":"Bearer "+raw.decode("ascii")})
        with opener.open(req,timeout=20) as r:
            data=json.loads(r.read(2_000_000))
        if not any(x.get("id")=="GigaChat-4-37B-A4B" for x in data.get("data",[])):
            raise ValueError()
    except Exception:
        print("KEY INSTALL REFUSED: API model authorization from VPS not confirmed",file=sys.stderr)
        return 69
    fd=os.open(TARGET,os.O_RDWR|os.O_NOFOLLOW)
    with os.fdopen(fd,"r+b") as f:
        st=os.fstat(f.fileno())
        if not stat.S_ISREG(st.st_mode) or st.st_uid!=os.getuid() or st.st_mode&0o027:
            return 77
        fcntl.flock(f,fcntl.LOCK_EX)
        old=f.read(4097)
        if old:
            if not hmac.compare_digest(old,raw):
                print("KEY INSTALL REFUSED: rotation requires VPS administrator",file=sys.stderr)
                return 77
        else:
            f.seek(0)
            f.write(raw)
            f.truncate()
            f.flush()
            os.fsync(f.fileno())
    print("GIGACHAT KEY INSTALLED; VPS MODEL CATALOG VERIFIED")
    return 0

if __name__=="__main__":
    sys.exit(main())
