"""Stable local project commands: catalog and maintained test runner."""
import argparse,subprocess,sys
from pathlib import Path
from datetime import datetime
ROOT=Path(__file__).resolve().parents[1]
def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('command',choices=['audit','check']);p.add_argument('--ui',action='store_true');args=p.parse_args()
    if args.command=='audit':
        from project_catalog import generate
        generate(ROOT);return 0
    out=ROOT/'docs/test_reports'/datetime.now().strftime('%Y%m%d_%H%M%S');out.mkdir(parents=True,exist_ok=True)
    command=[sys.executable,'-B',str(ROOT/'tests/run_local_checks.py'),'--project',str(ROOT),'--report-dir',str(out)]
    if args.ui:command.append('--ui')
    return subprocess.run(command,cwd=ROOT).returncode
if __name__=='__main__':raise SystemExit(main())
