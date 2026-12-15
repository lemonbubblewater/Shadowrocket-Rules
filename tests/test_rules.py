import json
import unittest
from unittest.mock import patch

from scripts import build, drift


def sample(*rows):
    return '\n'.join('# 2026-12-15 | 用途\n'+row for row in rows)


class Validation(unittest.TestCase):
    def test_slot_precedence_in_both_source_orders(self):
        for a,b in zip(build.SLOTS, build.SLOTS[1:]):
            for typ in ['DOMAIN','DOMAIN-SUFFIX']:
                broad=f'DOMAIN-SUFFIX,example.com,{a}'
                narrow=f'{typ},n.example.com,{b}'
                for order in [(broad,narrow),(narrow,broad)]:
                    with self.assertRaises(ValueError):
                        build.parse(sample(*order))
                allowed=[f'{typ},n.example.com,{a}', f'DOMAIN-SUFFIX,example.com,{b}']
                for order in [allowed, allowed[::-1]]:
                    self.assertEqual([r.policy for r in build.parse(sample(*order))],[a,b])

    def test_exact_parent_is_not_suffix(self):
        a=build.parse(sample('DOMAIN,example.com,Global','DOMAIN,s.example.com,China'))
        self.assertFalse(a[0].matches(a[1].name))

    def test_boundary_and_exact_exception(self):
        a=build.parse(sample('DOMAIN,example.com,AI','DOMAIN-SUFFIX,example.com,Global',
                             'DOMAIN,notexample.com,China'))
        self.assertFalse(a[1].matches(a[2].name))
        self.assertTrue(a[1].matches('x.example.com'))

    def test_duplicates_and_redundancy(self):
        first='DOMAIN-SUFFIX,example.com,AI'
        for last in [first,'DOMAIN-SUFFIX,example.com,China','DOMAIN,example.com,China',
                     'DOMAIN,x.example.com,AI','DOMAIN-SUFFIX,y.example.com,AI']:
            with self.subTest(last=last), self.assertRaises(ValueError):
                build.parse(sample(first,last))

    def test_input_contract(self):
        for src in ['DOMAIN,no-note.com,AI','# 2026-02-30 | 错误日期\nDOMAIN,a.org,AI',
                    '# 2026-01-01 | \nDOMAIN,a.org,AI', '# token=abc\n'+sample('DOMAIN,a.org,AI')]:
            with self.assertRaises(ValueError): build.parse(src)
        for row in ['IP-CIDR,example.com,AI','[General]','DOMAIN,a.org,PROXY','DOMAIN,a.org,AI,x',
                    'DOMAIN,127.0.0.1,AI','DOMAIN,A.org,Global','DOMAIN,x.local,Global',
                    'DOMAIN,https://a.org,AI','DOMAIN,abc..test,China','DOMAIN-SUFFIX,com,Global']:
            with self.subTest(row=row), self.assertRaises(ValueError): build.parse(sample(row))

    def test_versions_and_summary(self):
        data=build.buckets(build.parse((build.ROOT/'personal.txt').read_text()))
        for sha in ['a'*40,'b'*40]:
            out=build.render(data,sha,'2026-12-15')
            self.assertEqual(len(out),4)
            for slot in build.SLOTS:
                body=out['personal-'+slot.lower()+'.list'].decode().splitlines()
                self.assertEqual(body[:3],['# commit: '+sha[:12],'# date: 2026-12-15 UTC',
                                           '# count: '+str(len(data[slot]))])
                self.assertEqual(body[3:],data[slot])
                self.assertTrue(all(line.count(',')==1 for line in body[3:]))
        self.assertEqual(build.changed(data,data),[])
        self.assertEqual(build.changed(data,{**data,'China':[],'Global':[]}),['Global','China'])

    def test_reference_routes(self):
        rules=build.parse((build.ROOT/'personal.txt').read_text())
        expected={'o207216.ingest.sentry.io':'AI','o33249.ingest.sentry.io':'AI',
                  'api.sentry.io':'Global','dashscope.aliyuncs.com':'China',
                  'dashscope-intl.aliyuncs.com':'AI','ws.cn-beijing.maas.aliyuncs.com':'China',
                  'ws.ap-southeast-1.maas.aliyuncs.com':'AI','hm.baidu.com':'REJECT',
                  'www.trae.cn':'China','www.trae.ai':'AI','swcdn.apple.com':'China',
                  'officecdn.microsoft.com':'China','account.apple.com':None,
                  'www.icloud.com.cn':'China','snap.com':None,'github.com':None}
        for host,policy in expected.items():
            self.assertEqual(next((r.policy for r in rules if r.matches(host)),None),policy,host)


class Monitor(unittest.TestCase):
    @patch('builtins.print')
    def test_report_distinguishes_unavailable_lists(self, log):
        drift.report({'Lan':None}, {'HTTP 404, curl 22':['Lan']}, [])
        summary = '\n'.join(c.args[0] for c in log.call_args_list)
        self.assertIn('无法判断',summary)
        self.assertIn('HTTP 404',summary)
        self.assertNotIn('0 项',summary)

    @patch('scripts.drift.subprocess.run')
    def test_download_status(self, run):
        run.return_value.returncode = 0
        run.return_value.stdout = b'DOMAIN,example.org\n200'
        self.assertEqual(drift.download('sample.list'), b'DOMAIN,example.org\n')
        for code, rc in [(b'403',22),(b'302',0),(b'000',6)]:
            run.return_value.stdout = b'untrusted response' + code
            run.return_value.returncode = rc
            with self.assertRaisesRegex(OSError, f'^HTTP {code.decode()}, curl {rc}$'):
                drift.download('sample.list')

    def test_public_sources(self):
        self.assertEqual(set(drift.files()),set(json.loads(drift.BASELINE.read_text())))

    def test_overlap_drift_and_missing(self):
        rules=build.parse(sample('DOMAIN-SUFFIX,apple.com.cn,China'))
        base=drift.inspect(b'DOMAIN,unrelated.com',rules)
        for added in [b'DOMAIN,abc.apple.com.cn', b'DOMAIN-SUFFIX,apple.com.cn',
                      b'DOMAIN-SUFFIX,com.cn', b'DOMAIN-KEYWORD,apple', b'PROCESS-NAME,Test']:
            new=drift.inspect(b'DOMAIN,unrelated.com\n'+added,rules)
            self.assertTrue(drift.compare('Example',base,new,rules))
            self.assertTrue(drift.compare('Example',new,base,rules))
        self.assertFalse(drift.compare('Example',base,base,rules))
        self.assertTrue(drift.compare('Example',base,None,rules))
        for blob in [b'<html>',b'',b'# empty']:
            with self.assertRaises(ValueError): drift.inspect(blob,rules)
