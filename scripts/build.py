"""Build the four public Shadowrocket rule sets. Python 3.9+, standard library."""
import argparse
import datetime as dt
import hashlib
import itertools
import json
import os
from pathlib import Path
import re
import subprocess
from typing import NamedTuple

ROOT = Path(__file__).resolve().parents[1]
SLOTS = ('REJECT', 'AI', 'Global', 'China')
LABEL = r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?'
HOST = re.compile(rf'(?:{LABEL}\.)+[a-z][a-z0-9-]{{0,61}}[a-z0-9]')
COMMENT = re.compile(r'# (\d{4}-\d{2}-\d{2}) \| (\S.*)')
UNSAFE = re.compile(r'(?i)https?://|(?:\d{1,3}\.){3}\d{1,3}|(?:gh[pousr]_|github_pat_)|'
                    r'BEGIN .*KEY|(?:token|password|passphrase|secret|ca-p12)\s*[=:]|'
                    r'\[(?:script|mitm|proxy|general|host|rule)|RULE-SET,|URL-REGEX,')


class Rule(NamedTuple):
    kind: str
    name: str
    policy: str
    line: int

    def matches(self, host):
        return host == self.name or (
            self.kind == 'DOMAIN-SUFFIX' and host.endswith('.' + self.name))

    @property
    def wire(self):
        return f'{self.kind},{self.name}'


def validate_pairs(rules):
    # Compare in effective slot order, never in source order.
    ordered = sorted(rules, key=lambda r: SLOTS.index(r.policy))
    for earlier, later in itertools.combinations(ordered, 2):
        error = f'L{earlier.line} {earlier.policy} / L{later.line} {later.policy}'
        if earlier.wire == later.wire:
            raise ValueError(f'{error}: 重复匹配条件')
        if earlier.policy == later.policy:
            if earlier.matches(later.name) or later.matches(earlier.name):
                raise ValueError(f'{error}: 同策略存在冗余覆盖')
        elif earlier.kind == 'DOMAIN-SUFFIX' and earlier.matches(later.name):
            raise ValueError(f'{error}: 高优先级后缀完全覆盖后面的规则')
    return ordered


def parse(text):
    found, prev = [], ''
    for n, line in enumerate(text.splitlines(), 1):
        if UNSAFE.search(line) or any(ord(x) < 32 for x in line):
            raise ValueError(f'L{n}: 包含敏感标记或控制字符')
        if line and not line.startswith('#'):
            note = COMMENT.fullmatch(prev)
            if not note:
                raise ValueError(f'L{n}: 前一行必须有 # YYYY-MM-DD | 用途')
            dt.date.fromisoformat(note[1])
            cols = line.split(',')
            if len(cols) != 3 or cols[0] not in ('DOMAIN','DOMAIN-SUFFIX') or cols[2] not in SLOTS:
                raise ValueError(f'L{n}: 类型、列数或策略非法')
            host = cols[1]
            if len(host)>253 or not HOST.fullmatch(host) or host.endswith(('.local','.lan','.internal','.localhost','.home.arpa')):
                raise ValueError(f'L{n}: 请使用小写的完整公网域名')
            found.append(Rule(*cols, n))
        prev = line
    if not found:
        raise ValueError('清单为空')
    return validate_pairs(found)


def buckets(rules):
    return {slot: [r.wire for r in rules if r.policy == slot] for slot in SLOTS}


def changed(before, after):
    return [k for k in SLOTS if before.get(k) != after[k]]


def render(data, sha, day):
    if not re.fullmatch('[0-9a-f]{40}', sha):
        raise ValueError('需要完整的源码提交 SHA')
    dt.date.fromisoformat(day)
    files = {}
    for slot, lines in data.items():
        if not lines:
            raise ValueError(f'{slot} 为空，停止发布')
        header = f'# commit: {sha[:12]}\n# date: {day} UTC\n# count: {len(lines)}\n'
        files[f'personal-{slot.lower()}.list'] = (header+'\n'.join(lines)+'\n').encode()
    return files


def git(*args):
    return subprocess.check_output(['git', *args], cwd=ROOT, text=True).strip()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--out', type=Path, default=ROOT/'dist')
    parser.add_argument('--before', default='')
    args = parser.parse_args()
    source = (ROOT/'personal.txt').read_text(encoding='utf-8')
    data = buckets(parse(source))
    sha = git('rev-parse','HEAD')
    if git('status','--porcelain','--','personal.txt','scripts','tests','.github'):
        raise ValueError('源码存在未提交改动，不能使用 HEAD 标记产物')
    day = dt.datetime.fromtimestamp(int(git('show','-s','--format=%ct','HEAD')),dt.timezone.utc).date().isoformat()
    files = render(data, sha, day)
    base = args.before
    if not re.fullmatch('[0-9a-f]{40}',base) or base == '0'*40:
        base = git('rev-list','--parents','-n','1','HEAD').split()[1:2]
        base = base[0] if base else ''
    old = {}
    if base and subprocess.run(['git','cat-file','-e',base+':personal.txt'],cwd=ROOT,stderr=subprocess.DEVNULL).returncode == 0:
        try:
            old = buckets(parse(git('show',base+':personal.txt')))
        except (subprocess.CalledProcessError, ValueError):
            print('无可用上一版，按首次发布提示。')
    edits = changed(old,data)
    summary = [f'## {sha[:12]} · {day} UTC', '按规则正文比较，变更表数为 '+str(len(edits))+'。', '、'.join(edits) or '仅更新版本信息。']
    if len(edits)>=2:
        summary.append('**本次涉及多表，请人工核对 Shadowrocket「规则集 URL」提取全部成功，且四表 commit 一致。**')
    summary.append('每次部署的四个文件头同步刷新。若涉及跨表调整，请核对两台设备上的实际命中。')
    print('\n'.join(summary))
    if os.getenv('GITHUB_STEP_SUMMARY'):
        with open(os.environ['GITHUB_STEP_SUMMARY'],'a',encoding='utf-8') as f:
            f.write('\n\n'.join(summary)+'\n')
    dest=args.out
    dest.mkdir(parents=True,exist_ok=True)
    if any(dest.iterdir()):
        raise ValueError('输出目录必须为空，避免夹带其他文件')
    (dest/'rules').mkdir()
    manifest={'commit':sha,'date_utc':day,'files':{}}
    for name, blob in files.items():
        (dest/'rules'/name).write_bytes(blob)
        manifest['files'][name]={'count':len(blob.splitlines())-3,'sha256':hashlib.sha256(blob).hexdigest()}
    (dest/'version.json').write_text(json.dumps(manifest, indent=2)+'\n',encoding='utf-8')


if __name__=='__main__':
    main()
