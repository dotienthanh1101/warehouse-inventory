"""Stable CLI for CV acceptance; uses the maintained tests/vision tools."""
from pathlib import Path
import runpy
import sys

ROOT=Path(__file__).resolve().parents[1]
COMMANDS={'real':'run_real.py','synthetic':'run_synthetic.py','diagnose':'diagnose_detector.py','label':'run.py',
          'history':'history.py','compare':'compare_detector.py'}
def main():
    if len(sys.argv)<2 or sys.argv[1] not in COMMANDS:
        print('Usage: python tools/acceptance.py {real|synthetic|diagnose|label|history|compare} [arguments]')
        return 2
    command=sys.argv.pop(1);folder=ROOT/'tests/vision';sys.path.insert(0,str(folder));sys.path.insert(0,str(ROOT))
    runpy.run_path(str(folder/COMMANDS[command]),run_name='__main__')
    return 0
if __name__=='__main__':raise SystemExit(main())
