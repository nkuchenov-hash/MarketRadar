"""Regression guard against reintroducing known product-specific shortcuts.

These literals are regression evidence only. They are never imported by the
runtime. This is a supplemental static check, not a proof of semantic quality
or a substitute for review of previously unseen hardcoded values.
"""
from pathlib import Path
import re
import subprocess

ROOT=Path(__file__).resolve().parents[1]
RUNTIME_ROOTS=("server/","deploy/","android/app/src/main/","extension/","extension-preview/","web/","live-preview/")
SUFFIXES={".py",".java",".kt",".js",".mjs",".cjs",".ts",".html",".xml",".json"}
# Reject known case-specific markers, manufacturer tables and test-product
# defaults. General UI platform detection and marketplace names are excluded.
KNOWN_SHORTCUTS=re.compile(
    r"(?i)\b(?:yndx|00059|00652|00553|00558|polaris|gilette|gillette|proglide|"
    r"wirlss|tinton\s+life|gartenn|noxlab|samsung|xiaomi|philips|"
    r"айфон|самсунг|филипс|сяоми|crocs|джиббитс[а-я]*|крокс[а-я]*|хинкал[а-я]*|"
    r"алис[а-я]*|чайник[а-я]*|электрочайник[а-я]*|kettle|"
    r"лезви[а-я]*|бритв[а-я]*|кассет[а-я]*|лампочк[а-я]*|"
    r"пылесос[а-я]*|наушник[а-я]*|колонк[а-я]*|speaker)\b"
)
def is_runtime(path):
    # Explicit fixture consumed by the standalone Ozon probe, never the
    # /search service. Concrete test products belong only in this scope.
    if path=="deploy/ozon-probe-config.json":return False
    if not path.startswith(RUNTIME_ROOTS):return False
    if Path(path).suffix not in SUFFIXES:return False
    if re.search(r"(^|/)(?:test[^/]*|probe[^/]*|fixture[^/]*|evaluate-retail-acceptance[^/]*|edge-standard-check[^/]*)(?:/|$)",path,re.I):return False
    return True

def violations():
    paths=subprocess.check_output(["git","ls-files","-z"],cwd=ROOT).decode().split("\0")
    result=[]
    for path in paths:
        if not is_runtime(path):continue
        for line_no,line in enumerate((ROOT/path).read_text(encoding="utf-8").splitlines(),1):
            if match:=KNOWN_SHORTCUTS.search(line):
                result.append(f"{path}:{line_no}: {match.group(0)}")
    return result

def test_no_known_product_shortcuts_in_runtime():
    found=violations()
    assert not found, "Product-specific runtime literals forbidden by AGENTS.md:\n"+"\n".join(found)

if __name__=="__main__":
    test_no_known_product_shortcuts_in_runtime()
    print("Known-product runtime literal scan passed; semantic review still required.")
