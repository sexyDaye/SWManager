import argparse
from pathlib import Path
from .runtime import Runner
p=argparse.ArgumentParser(description='독립 월드아레나 챌린지 검증 실행기')
p.add_argument('--account',required=True,choices=['account1','account2','account3'])
p.add_argument('--permit',required=True,type=Path)
p.add_argument('--state',required=True,type=Path)
p.add_argument('--matches',type=int,default=30)
p.add_argument('--adopt-calibration-match',action='store_true')
p.add_argument('--seconds',type=int,default=21600)
a=p.parse_args()
root=Path(__file__).resolve().parents[1]
Runner(root,a.account,a.permit,a.state,a.matches,a.adopt_calibration_match).run(a.seconds)
