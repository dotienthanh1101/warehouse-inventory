"""Run the existing acceptance tool, explicitly labelling synthetic-image results."""
import argparse,hashlib,importlib.util,json,sys
from pathlib import Path
HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[1]
RUNNER_HASH='ab723f9a8a0c92ee6fcaee606b99d51ffae9d704a753eb2b152bcea2bad0de57'

def mark_synthetic(report):
 if report.get('status')=='measured_not_general_certification':report['status']='measured_synthetic_only'
 report['data_origin']='synthetic'
 report['acceptance_scope']='synthetic_images_only'
 report['real_camera_acceptance']=False
 report['physical_identity_scope']='Intended synthetic A/B/C/D identities from annotations; not verified identities of real physical objects.'
 note='Bộ ảnh mô phỏng: chỉ đánh giá trên ảnh mô phỏng, chưa nghiệm thu chất lượng camera/vật thật.'
 limits=report.setdefault('limits',[])
 if note not in limits:limits.insert(0,note)
 return report

def load_runner():
 path=HERE/'run.py'
 if not path.is_file() or hashlib.sha256(path.read_bytes().replace(b'\r\n',b'\n')).hexdigest()!=RUNNER_HASH:
  raise ValueError('Cong cu run.py khong khop ban da doi chieu; giu nguyen file, khong tu sua hash.')
 spec=importlib.util.spec_from_file_location('local_acceptance_synthetic_delegate',path)
 module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
 return module

def main():
 parser=argparse.ArgumentParser(description=__doc__)
 parser.add_argument('dataset',type=Path);parser.add_argument('--project',type=Path,default=ROOT)
 args=parser.parse_args()
 try:
  if args.dataset.stat().st_size>160*1024**2:raise ValueError('Dataset vuot 160 MiB.')
  with args.dataset.open(encoding='utf-8-sig') as stream:metadata=json.load(stream)
  if metadata.get('data_origin')!='synthetic':raise ValueError('Lenh nay chi dung cho dataset da ghi data_origin=synthetic.')
  del metadata
  module=load_runner();original=module.write_report
  def save_report(folder,report):return original(folder,mark_synthetic(report))
  module.write_report=save_report
  print('CHI DO ANH MO PHONG. Khong nghiem thu camera/vat that. Khong ghi kiem ke.',flush=True)
  result=module.evaluate(args.project.resolve(),args.dataset)
  if result['status']!='measured_synthetic_only':raise SystemExit(2)
 except (Exception,KeyboardInterrupt) as error:
  print('CHUA HOAN TAT:',str(error) if isinstance(error,ValueError) else type(error).__name__)
  raise SystemExit(1)
if __name__=='__main__':main()
