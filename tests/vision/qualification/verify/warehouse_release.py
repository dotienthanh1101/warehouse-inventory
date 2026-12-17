"""Run the qualified nested-frame variant on a fresh labelled warehouse capture."""
import argparse
from contextlib import contextmanager
from pathlib import Path
import sys
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import nested
import warehouse
import independent


def run(path,validate_only):
    original = warehouse.combined_candidate.candidate
    validate = warehouse.validate

    @contextmanager
    def candidate():
        with original() as base:
            yield nested.Candidate(base)

    def check_fresh(file):
        result = validate(file)
        current = result[1].values()
        for _,raws,_ in independent.load().values():
            warehouse.reject_reuse(current,raws.values())
        for i,(member,*_) in enumerate(independent.tampar_entries()):
            warehouse.reject_reuse(current,[independent.t.member(member,'independent'+str(i))])
        return result

    with patch.object(warehouse.combined_candidate,'candidate',candidate),patch.object(warehouse,'validate',check_fresh):
        warehouse.run(path,validate_only)


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('file',type=Path)
    parser.add_argument('--validate-only',action='store_true')
    args = parser.parse_args()
    run(args.file,args.validate_only)
