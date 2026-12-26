"""Render the single-node lab resources as a kubectl List (run at repo root)."""
import json
from pathlib import Path

ns = 'pulsemetrics'
items = []


def obj(kind, name, api='v1', cluster=False, **fields):
    meta = {'name': name}
    if not cluster:
        meta['namespace'] = ns
    item = dict(apiVersion=api, kind=kind, metadata=meta, **fields)
    items.append(item)
    return item


def workload(name, image, port, *, args=None, env=None, mounts=None, probe=None,
             account=None, container=None, cpu='50m', nodeport=None, replicas=1):
    label = {'app': name}
    c = dict(name=container or name, image=image, imagePullPolicy='IfNotPresent',
             ports=[dict(containerPort=port)], resources=dict(requests=dict(cpu=cpu, memory='32Mi')))
    pod = dict(containers=[c], automountServiceAccountToken=bool(account))
    if account:
        pod['serviceAccountName'] = account
    if args:
        c['args'] = args
    if env:
        c['env'] = [dict(name=k, value=v) for k, v in env.items()]
    if mounts:
        pod['volumes'] = [dict(name=k, configMap=dict(name=k)) for k in mounts]
        c['volumeMounts'] = [dict(name=k, mountPath=v, readOnly=True) for k, v in mounts.items()]
    c['readinessProbe'] = dict(periodSeconds=5, **(dict(httpGet=dict(path=probe, port=port))
                                if probe else dict(tcpSocket=dict(port=port))))
    obj('Deployment', name, 'apps/v1', spec=dict(replicas=replicas, selector=dict(matchLabels=label),
        template=dict(metadata=dict(labels=label), spec=pod)))
    svc = dict(selector=label, ports=[dict(port=port, targetPort=port)])
    if nodeport:
        svc.update(type='NodePort', ports=[dict(port=80, targetPort=port, nodePort=nodeport)])
    obj('Service', name, spec=svc)
    return c


def access(name, rules):
    rbac = 'rbac.authorization.k8s.io/v1'
    obj('ServiceAccount', name)
    obj('ClusterRole', ns+'-'+name, rbac, cluster=True, rules=[dict(apiGroups=[group],
        resources=resources.split(), verbs=verbs.split()) for group, resources, verbs in rules])
    obj('ClusterRoleBinding', ns+'-'+name, rbac, cluster=True, roleRef=dict(apiGroup=rbac.split('/')[0],
        kind='ClusterRole', name=ns+'-'+name), subjects=[dict(kind='ServiceAccount', name=name, namespace=ns)])


obj('Namespace', ns, cluster=True)
workload('redis', 'redis:7.4-alpine', 6379)
workload(ns, 'pulsemetrics:local', 8080, container='api', cpu='100m', replicas=2,
         env=dict(HTTP_ADDR=':8080', REDIS_ADDR='redis:6379'), probe='/readyz')
obj('Service', 'api-pods', spec=dict(clusterIP='None', selector={'app': ns}, ports=[dict(port=8080)]))
obj('HorizontalPodAutoscaler', ns, 'autoscaling/v2', spec=dict(minReplicas=2, maxReplicas=5,
    scaleTargetRef=dict(apiVersion='apps/v1', kind='Deployment', name=ns), metrics=[dict(type='Resource',
    resource=dict(name='cpu', target=dict(type='Utilization', averageUtilization=70)))]))

read = 'get list watch'
access('ingress', [('', 'services secrets endpoints pods namespaces nodes configmaps', read),
    ('discovery.k8s.io', 'endpointslices', read), ('networking.k8s.io', 'ingresses ingressclasses', read),
    ('', 'events', 'create patch update')])
obj('IngressClass', ns, 'networking.k8s.io/v1', cluster=True, spec=dict(controller='nginx.org/ingress-controller'))
c = workload('ingress', 'nginx/nginx-ingress:5.3.0', 80, nodeport=30080, account='ingress',
    args=['-ingress-class='+ns, '-watch-namespace='+ns, '-enable-custom-resources=false',
          '-enable-leader-election=false', '-enable-snippets', '-report-ingress-status=false'])
c['env'] = [dict(name=n, valueFrom=dict(fieldRef=dict(fieldPath=p))) for n,p in
            [('POD_NAMESPACE','metadata.namespace'), ('POD_NAME','metadata.name')]]
backend = dict(service=dict(name=ns, port=dict(number=8080)))
rule = dict(host='localhost', http=dict(paths=[dict(path='/', pathType='Prefix', backend=backend)]))
ing = obj('Ingress', ns, 'networking.k8s.io/v1', spec=dict(ingressClassName=ns, rules=[rule]))
ing['metadata']['annotations'] = {'nginx.org/server-snippets': 'server_name 127.0.0.1;'}

access('prometheus', [('', 'nodes/proxy', 'get')])
obj('ConfigMap','prom-config', data={p.name:p.read_text() for p in
    [Path('deploy/prometheus.yml'), Path('monitoring/rules.yml')]})
workload('prometheus','prom/prometheus:v3.10.0',9090, probe='/-/ready', account='prometheus',
         mounts={'prom-config':'/etc/prometheus'})
obj('ConfigMap','alert-config', data={'alertmanager.yml': 'route:\n  receiver: local\nreceivers:\n- name: local\n'})
workload('alertmanager','prom/alertmanager:v0.30.1',9093,probe='/-/ready',mounts={'alert-config':'/etc/alertmanager'})
access('kube-state-metrics', [('', 'pods', read), ('apps','deployments',read),
    ('autoscaling','horizontalpodautoscalers',read)])
workload('kube-state-metrics','registry.k8s.io/kube-state-metrics/kube-state-metrics:v2.18.0',8080,
    args=['--resources=pods,deployments,horizontalpodautoscalers','--namespaces='+ns],account='kube-state-metrics')
obj('ConfigMap','dashboard-files',data={p.name:p.read_text() for p in sorted(Path('monitoring/dashboards').glob('*.json'))})
obj('ConfigMap','dashboard-provider',data={'provider.yaml': '''apiVersion: 1
providers:
- name: PulseMetrics
  type: file
  options:
    path: /etc/pulse-dashboards
'''})
obj('ConfigMap','datasource',data={'prometheus.yaml': '''apiVersion: 1
datasources:
- name: Prometheus
  uid: pulse-prometheus
  type: prometheus
  access: proxy
  url: http://prometheus:9090
  isDefault: true
'''})
workload('grafana','grafana/grafana:12.3.1',3000, probe='/api/health',
    env=dict(GF_AUTH_ANONYMOUS_ENABLED='true', GF_AUTH_ANONYMOUS_ORG_ROLE='Viewer',
             GF_SECURITY_DISABLE_INITIAL_ADMIN_CREATION='true', GF_ANALYTICS_REPORTING_ENABLED='false'),
    mounts={'dashboard-files':'/etc/pulse-dashboards','dashboard-provider':'/etc/grafana/provisioning/dashboards',
            'datasource':'/etc/grafana/provisioning/datasources'})
print(json.dumps(dict(apiVersion='v1',kind='List',items=items)))
