"""Disposable fresh installation and restart test. Never deletes existing volumes.

Runs only when explicitly invoked with make fresh-check. Leaves the temporary
source, protected credentials and new test volumes available for inspection.
"""
from pathlib import Path
import os
import shutil
import subprocess
import tempfile
from uuid import uuid4

ROOT=Path(__file__).resolve().parents[1]
work=Path(tempfile.mkdtemp(prefix='trustmesh-clean-'))
project='trustmesh-clean-'+uuid4().hex[:8]
ignore=shutil.ignore_patterns('.local','.env','.venv','.git','.aws','.agents','.codex','node_modules','dist','__pycache__','.pytest_cache','evidence','test-results','playwright-report')
shutil.copytree(ROOT,work,dirs_exist_ok=True,ignore=ignore)
(work/'docs/evidence').mkdir(parents=True,exist_ok=True)
env={**os.environ,'COMPOSE_PROJECT_NAME':project,'TRUSTMESH_PORT':'18080','N8N_PORT':'15678',
     'OPENROUTER_API_KEY':'','OPENROUTER_MODEL':''}
compose=['docker','compose','--env-file','.local/compose.env']
output=ROOT/'docs/evidence/fresh-install.txt'
with output.open('w') as report:
    def run(command):
        process=subprocess.run(command,cwd=work,env=env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True)
        report.write(process.stdout);report.flush()
        # Do not print configuration or credentials. Commands do not dump secrets.
        print(process.stdout[-1800:],flush=True)
        if process.returncode:raise RuntimeError('Fresh-install command failed: '+command[0])
        return process.stdout
    try:
        run(['make','demo'])
        run(compose+['exec','-T','backend','python','scripts/smoke.py'])
        before=run(compose+['exec','-T','backend','python','scripts/restart_snapshot.py'])
        run(['make','demo'])
        after=run(compose+['exec','-T','backend','python','scripts/restart_snapshot.py'])
        assert before.strip()==after.strip(),'Run history or workflow IDs changed across restart'
        report.write('\nPASS: fresh four-service install, real n8n smoke, stable workflow IDs and preserved run history after restart.\n')
        print('PASS: fresh installation and restart persistence')
    finally:
        # Only this uniquely named temporary Compose project. No -v and no prune.
        subprocess.run(compose+['down'],cwd=work,env=env,check=False,stdout=report,stderr=subprocess.STDOUT)
        report.write(f'\nPreserved temporary checkout: {work}\nPreserved test project volumes: {project}\n')
print('Safe report: docs/evidence/fresh-install.txt')
