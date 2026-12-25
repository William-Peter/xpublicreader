"""Install the runtime skill files; optional pinned Agent Reach dependency."""
import argparse, hashlib, json, os, pathlib, shutil, subprocess, tempfile, urllib.request
ROOT=pathlib.Path(__file__).resolve().parent
FILES=("SKILL.md","agents/openai.yaml","references/retrieval.md","scripts/xread.py","scripts/muse_adapter.py","scripts/vendor/muse_x_thread.py","scripts/vendor/MUSE_LICENSE.txt")
def install(dest):
    dest=dest.expanduser().resolve()
    if dest.exists(): raise SystemExit("Destination already exists; no overwrite.")
    dest.mkdir(parents=True)
    for rel in FILES:
        out=dest/rel
        out.parent.mkdir(parents=True,exist_ok=True)
        shutil.copyfile(ROOT/rel,out)
    print("Skill installed:",dest)
def install_agent_reach():
    uv=shutil.which("uv")
    if not uv: raise SystemExit("Install uv from https://docs.astral.sh/uv/ first.")
    dep=json.loads((ROOT/"dependencies.json").read_text(encoding="utf-8"))["optional"]["agent_reach"]
    with tempfile.TemporaryDirectory(prefix="xpublicreader-dep-") as td:
        wheel=pathlib.Path(td)/dep["wheel"].rsplit("/",1)[-1]
        with urllib.request.urlopen(dep["wheel"],timeout=60) as res: content=res.read(32*1024*1024+1)
        if len(content)>32*1024*1024 or hashlib.sha256(content).hexdigest()!=dep["sha256"]:
            raise SystemExit("Agent Reach wheel checksum mismatch; stopped.")
        wheel.write_bytes(content)
        subprocess.run([uv,"tool","install",str(wheel)],check=True)
def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--dest",type=pathlib.Path,default=pathlib.Path(os.environ.get("CODEX_HOME",str(pathlib.Path.home()/".codex")))/"skills"/"xpublicreader")
    p.add_argument("--with-agent-reach",action="store_true")
    a=p.parse_args();install(a.dest)
    if a.with_agent_reach:install_agent_reach()
if __name__=="__main__":main()
