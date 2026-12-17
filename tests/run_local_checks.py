"""Run maintained local checks in separate processes; fixtures never use warehouse data."""
import argparse,json,os,subprocess,sys,tempfile,time
from pathlib import Path

def run(command,root,log,env=None,timeout=180):
    log.parent.mkdir(parents=True,exist_ok=True)
    with log.open('w',encoding='utf-8') as f:
        p=subprocess.Popen(command,cwd=root,env=env,stdout=f,stderr=subprocess.STDOUT)
        started=time.monotonic();notice=started
        try:
            while p.poll() is None:
                if time.monotonic()-started>timeout:raise TimeoutError('Check timeout: '+log.name)
                if time.monotonic()-notice>15:
                    print('Dang kiem tra:',log.name,flush=True);notice=time.monotonic()
                time.sleep(.1)
        except BaseException:
            p.kill();p.wait();raise
    if p.returncode:
        print(log.read_text(encoding='utf-8',errors='replace')[-4500:],flush=True)
        raise RuntimeError('Check failed: '+log.name)
    print('PASS:',log.name,flush=True)

def main():
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(errors='backslashreplace')
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--project',type=Path,default=Path(__file__).resolve().parents[1]);parser.add_argument('--report-dir',type=Path,required=True);parser.add_argument('--ui',action='store_true')
    args=parser.parse_args();root=args.project.resolve();out=args.report_dir.resolve();out.mkdir(parents=True,exist_ok=True)
    env={k:v for k,v in os.environ.items() if not k.startswith('WAREHOUSE_')};env.update(PYTHONDONTWRITEBYTECODE='1',PYTHONUTF8='1')
    env['PYTHONPATH']=str(root)+os.pathsep+env.get('PYTHONPATH','')
    commands=[('backend',[sys.executable,'-B','-m','unittest','discover','-s','tests/backend','-v']),
              ('vision',[sys.executable,'-B','-m','unittest','discover','-s','tests/vision/tests','-v']),
              ('structure',[sys.executable,'-B','-m','unittest','discover','-s','tests/structure','-v']),
              ('integrity',[sys.executable,'-B','tools/check_local_integrity.py','--project',str(root),'--report-dir',str(out)]),
              ('sessions',[sys.executable,'-B','tests/sessions/check_session_insights.py','--project',str(root)]),
              ('diagnostic_defaults',[sys.executable,'-B','tools/acceptance.py','diagnose','--project',str(root),'--check','--historical-check']),
              ('real_dataset',[sys.executable,'-B','tests/vision/run_real.py','--project',str(root),'--validate','tests/vision/datasets/real_camera_20261117.json','--without-markers','--current-set'])]
    results=[]
    try:
        for name,command in commands:
            run(command,root,out/(name+'.log'),env);results.append(name)
        if args.ui:
            # Stay inside the frontend package so Node resolves the same React instance.
            with tempfile.TemporaryDirectory(dir=root/'frontend', prefix='.qa-build-') as build:
                run(['node','tests/frontend/compile.mjs','frontend',build],root,out/'compile.log',env)
                for name,script in [('dom','dom.mjs'),('camera','camera.mjs')]:
                    settings={**env,'QA_REPORT':str(out/(name+'.json')),
                              'QA_BUILD_URL':Path(build).as_uri()+'/'}
                    settings.pop('QA_ENTRY',None)
                    run(['node','tests/frontend/'+script],root,out/(name+'.log'),settings)
            run(['node','tests/frontend/weekly_unit.mjs','frontend/src/features/dashboard',str(out/'weekly.json')],root,out/'weekly.log',env)
            results.extend(['dom','camera','weekly'])
        report={'status':'passed','checks':results,'scope':'Real local service/API/React checks with isolated fixture storage/auth. No physical camera, CUDA inference or live PostgreSQL load benchmark.'}
    except Exception as error:
        report={'status':'failed','checks_completed':results,'error_type':type(error).__name__};(out/'checks.json').write_text(json.dumps(report,indent=2));raise
    (out/'checks.json').write_text(json.dumps(report,indent=2));return 0
if __name__=='__main__':raise SystemExit(main())
