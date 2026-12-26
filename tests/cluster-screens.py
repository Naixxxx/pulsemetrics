"""Capture historical Grafana dashboards and terminal views of one completed run."""
import json
import os
import shutil
import subprocess as sp
import sys
import time
from datetime import datetime
from pathlib import Path

from selenium import webdriver
from selenium.webdriver.firefox.service import Service
from selenium.webdriver.support.ui import WebDriverWait

run = Path(sys.argv[1]).resolve()
shots = run / 'screenshots'
shots.mkdir(exist_ok=True)
samples = sorted(run.glob('*/hpa.txt'))
timeline = run / 'scaling-timeline.tsv'
with timeline.open('w') as f:
    print('sample_UTC\tCPU/target\tHPA_replicas\tDeployment_ready/desired', file=f)
    for path in samples:
        hpa = path.read_text().splitlines()[1].split()
        deploy = next(s.split() for s in path.with_name('deployments.txt').read_text().splitlines()
                      if s.split()[:2] == ['pulsemetrics', 'pulsemetrics'])
        print(path.parent.name.split('-')[0] + 'Z', hpa[4], hpa[7], deploy[2], sep='\t', file=f)

# Separate virtual display: never capture the user's desktop or shell history.
x = sp.Popen(['Xvfb', '-displayfd', '1', '-screen', '0', '1440x1100x24', '-nolisten', 'tcp'], stdout=sp.PIPE)
try:
    env = dict(os.environ, DISPLAY=':' + x.stdout.readline().decode().strip())
    peak = max(samples, key=lambda p: int(p.read_text().splitlines()[1].split()[4].split('%')[0]))
    for label, path in [('timeline', timeline), ('verified-load', run/'summary.json'),
                        ('steady', run/'load-500.log'), ('peak', run/'load-1250.log'),
                        ('peak-cpu', peak.with_name('cpu.txt')), ('baseline', samples[0].with_name('deployments.txt')),
                        ('final-replicas', samples[-1].with_name('deployments.txt')),
                        ('alerts', samples[-1].with_name('alerts.json'))]:
        term = sp.Popen(['xterm', '-geometry', '145x48+0+0', '-fa', 'monospace', '-fs', '11',
                         '-bg', '#172331', '-fg', 'white', '-hold', '-e', 'sh', '-c',
                         'printf "Recorded evidence: %s\\n\\n" "$1"; tail -n 43 "$1"',
                         'sh', str(path.relative_to(run))], cwd=run, env=env)
        try:
            time.sleep(1)
            sp.run(['import', '-window', 'root', str(shots/(label+'.png'))], env=env, check=True, timeout=10)
        finally:
            term.terminate(); term.wait()
finally:
    x.terminate(); x.wait()

lines = (run/'status.log').read_text().splitlines()
def millis(marker):
    return int(datetime.fromisoformat(next(s.split()[0] for s in lines if marker in s)).timestamp()*1000)

kube = Path(__file__).resolve().parents[1]/'evidence/kind/kubeconfig'
proxy = sp.Popen(['kubectl', '--kubeconfig', kube, '-n', 'pulsemetrics', 'port-forward',
                  'svc/grafana', ':3000', '--address=127.0.0.1'], stdout=sp.PIPE, text=True)
try:
    base = 'http://' + proxy.stdout.readline().split()[2]
    opts = webdriver.FirefoxOptions(); opts.add_argument('-headless')
    with webdriver.Firefox(options=opts, service=Service(shutil.which('geckodriver'))) as browser:
        browser.set_window_size(1700, 1700)
        for uid in ('pulse-traffic', 'pulse-resources', 'pulse-analytics'):
            browser.get(f'{base}/d/{uid}/dashboard?from={millis("start: 50")}&to={millis("end: 125")}&kiosk')
            WebDriverWait(browser, 40).until(lambda b: b.find_elements('css selector', 'canvas'))
            time.sleep(3)
            browser.save_screenshot(str(shots/(uid+'.png')))
finally:
    proxy.terminate(); proxy.wait()
