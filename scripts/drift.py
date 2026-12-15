"""Read MagicRule lists and compare overlap signatures. No repository writes."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
from pathlib import Path
import re
import subprocess
from collections import defaultdict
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
            '--http1.1', '--compressed', '--user-agent', AGENT,
            '--header', 'Accept: text/plain, */*;q=0.1',
            '--connect-timeout', '8', '--max-time', '25', '--retry', '2',
            '--max-filesize', str(LIMIT), '--write-out', '%{http_code}', REMOTE+name,
        ], stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=88)
    except (OSError,subprocess.TimeoutExpired) as exc:
        raise OSError(type(exc).__name__) from exc
    status = proc.stdout[-3:]
    if proc.returncode or status != b'200' or len(proc.stdout)>LIMIT+3:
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
            return inspect(data,rules), None
        except (ValueError,KeyError,OSError) as exc:
            detail = str(exc) if not snapshot and isinstance(exc, OSError) else '文件缺失或格式异常'
            return None, detail
    errors = defaultdict(list)
    current = {}
    with ThreadPoolExecutor(max_workers=3) as pool:
        for name, (data, error) in zip(names, pool.map(one,names)):
            current[name] = data
            if error:
                errors[error].append(name.split('_')[0])
    return rules, current, errors


def report(current, errors, alerts):
    ok = sum(v is not None for v in current.values())
    print(f'成功读取 {ok}/{len(current)} 份公共表。')
    if ok:
        print(f'已读取的表中有 {len(alerts)} 项需要复核。')
    else:
        print('未能获取任何公共表，本次无法判断规则是否变化。')
    if errors:
        print('以下规则表未参与比较，请核对下载状态。')
        for detail, names in errors.items():
            print(f'- {detail}（{len(names)} 份） ' + '、'.join(names))
    for line in alerts[:150]:
        print('- '+line)


def main():
    cli=argparse.ArgumentParser()
    cli.add_argument('--snapshot',type=Path)
    cli.add_argument('--print-baseline',action='store_true')
    args=cli.parse_args()
    active,current,errors=collect(args.snapshot)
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
        if data is not None:
            alerts.extend(compare(name.split('_')[0],old[name],data,active))
    report(current,errors,alerts)
    if errors or alerts:
        raise SystemExit(1)


if __name__=='__main__':
    main()
