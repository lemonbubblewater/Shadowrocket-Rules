"""Read MagicRule lists and compare overlap signatures. No repository writes."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
from zipfile import ZipFile
from scripts.build import ROOT, parse

REMOTE = 'https://magicrule.pages.dev/data/_shared/artifacts/'
AGENT = 'Shadowrocket-Rules/1.0 (+https://github.com/lemonbubblewater/Shadowrocket-Rules)'
BASELINE = ROOT/'tests/upstream-baseline.json'
NONDOMAIN = {'USER-AGENT','URL-REGEX','PROCESS-NAME'}
DOMAINS = {'DOMAIN','DOMAIN-SUFFIX','DOMAIN-KEYWORD'}
TYPES = DOMAINS | NONDOMAIN | {'IP-CIDR','IP-CIDR6','IP-ASN'}
LIMIT = 20*1024*1024


def files():
    names = (ROOT/'scripts/upstream.txt').read_text().splitlines()
    if len(set(names))!=30 or len(names)!=30 or not all(
        re.fullmatch(r'[A-Za-z0-9]+_rules_[a-f0-9]{16}\.list',n) for n in names):
        raise ValueError('上游清单应包含 30 个不同的公开规则文件')
    return names


def download(name):
    # Use curl consistently on macOS and on the hosted runner. No redirects.
    try:
        proc = subprocess.run([
            'curl', '-q', '--proto', '=https', '--silent', '--show-error', '--fail',
            '--user-agent', AGENT,
            '--connect-timeout', '8', '--max-time', '25', '--retry', '2',
            '--max-filesize', str(LIMIT), '--write-out', '%{http_code}', REMOTE+name,
        ], stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=88)
    except (OSError,subprocess.TimeoutExpired) as exc:
        raise OSError(type(exc).__name__) from exc
    status = proc.stdout[-3:]
    if proc.returncode or proc.stdout[-3:] != b'200' or len(proc.stdout)>LIMIT+3:
        code = status.decode() if len(status)==3 and status.isdigit() else 'unknown'
        raise OSError(f'HTTP {code}, curl {proc.returncode}')
    return proc.stdout[:-3]


def digest(items):
    return hashlib.sha256('\n'.join(sorted(items)).encode()).hexdigest()[:24]


def inspect(data, rules):
    if not data:
        raise ValueError('empty list')
    exact, suffix, words, special = set(), set(), set(), set()
    index = {'DOMAIN':exact, 'DOMAIN-SUFFIX':suffix,'DOMAIN-KEYWORD':words}
    count = 0
    for raw in data.decode('utf-8-sig').splitlines():
        if not raw.strip() or raw.startswith('#'):
            continue
        kind,sep,value=raw.partition(',')
        if not sep or not value or kind not in TYPES:
            raise ValueError('unknown syntax')
        count+=1
        if kind in NONDOMAIN:
            special.add(raw)
        if kind in DOMAINS:
            index[kind].add(value.lower())
    if not count:
        raise ValueError('empty list')
    hits={}
    owners={r.name for r in rules if r.kind=='DOMAIN-SUFFIX'}
    children={k:set() for k in owners}
    # Index subdomains once, including future service entries below a local suffix.
    for kind, rows in (('DOMAIN',exact),('DOMAIN-SUFFIX',suffix)):
        for host in rows:
            labels=host.split('.')
            for j in range(1,len(labels)):
                parent='.'.join(labels[j:])
                if parent in owners:
                    children[parent].add(kind+','+host)
    for r in rules:
        found = set(children.get(r.name,())) if r.kind=='DOMAIN-SUFFIX' else set()
        if r.name in exact:
            found.add('DOMAIN,'+r.name)
        labels=r.name.split('.')
        for i in range(len(labels)):
            parent='.'.join(labels[i:])
            if parent in suffix:
                found.add('DOMAIN-SUFFIX,'+parent)
        found.update('DOMAIN-KEYWORD,'+w for w in words if w in r.name)
        if found:
            hits[r.wire]=digest(found)
    return {'count':count, 'hits':hits, 'special':digest(special), 'keywords':digest(words)}


def compare(name, old, new, active):
    alerts=[]
    if new is None:
        return [name+' 下载失败、为空或格式异常，无法判断本周变化']
    if new['count'] < old['count']*0.8:
        alerts.append(name+' 有效规则行数减少超过 20%')
    for key, title in [('special','进程、UA 或 URL'), ('keywords','域名关键词')]:
        if old[key]!=new[key]:
            alerts.append(name+' 的'+title+'有变更，请检查匹配范围')
    for r in active:
        if old['hits'].get(r.wire)!=new['hits'].get(r.wire):
            alerts.append(f'{name} 与 {r.wire} ({r.policy}) 的重叠变化')
    return alerts


def collect(snapshot=None):
    rules=parse((ROOT/'personal.txt').read_text(encoding='utf-8'))
    names=files()
    def one(name):
        try:
            if snapshot:
                with ZipFile(snapshot) as archive:
                    data=archive.read(name)
            else:
                data=download(name)
            return inspect(data,rules)
        except (ValueError,KeyError,OSError) as exc:
            detail = str(exc) if isinstance(exc, OSError) else '文件缺失或格式异常'
            print(f'{name}: {detail}', file=sys.stderr)
            return None
    with ThreadPoolExecutor(max_workers=5) as pool:
        return rules,dict(zip(names,pool.map(one,names)))


def main():
    cli=argparse.ArgumentParser()
    cli.add_argument('--snapshot',type=Path)
    cli.add_argument('--print-baseline',action='store_true')
    args=cli.parse_args()
    active,current=collect(args.snapshot)
    if args.print_baseline:
        if any(v is None for v in current.values()):
            raise ValueError('不能用不完整数据建立基准')
        print(json.dumps(current,indent=2,sort_keys=True))
        return
    old=json.loads(BASELINE.read_text())
    if set(old)!=set(current):
        raise ValueError('公开规则文件与审查基准不符')
    alerts=[]
    for name, data in current.items():
        alerts.extend(compare(name.split('_')[0],old[name],data,active))
    print('已读取 %s/30 份公共表，需检查 %s 项。' % (sum(x is not None for x in current.values()),len(alerts)))
    for line in alerts[:150]:
        print('- '+line)
    if alerts:
        raise SystemExit(1)


if __name__=='__main__':
    main()
