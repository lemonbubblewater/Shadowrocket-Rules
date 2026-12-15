# Shadowrocket 个人分流规则

日常只编辑 [personal.txt](personal.txt)。GitHub Actions 校验后将四份规则集作为一次 GitHub Pages 部署发布。各设备自行决定策略组的节点，仓库不提供节点订阅或完整配置。

[核对当前版本及四表 SHA-256](https://lemonbubblewater.github.io/Shadowrocket-Rules/version.json) · [构建记录](https://github.com/lemonbubblewater/Shadowrocket-Rules/actions/workflows/publish.yml) · [上游巡检](https://github.com/lemonbubblewater/Shadowrocket-Rules/actions/workflows/weekly.yml)

## 在本地配置中引用

先确认本地存在 AI、Global、China 这三个策略组。REJECT 使用内置策略。在 `[Rule]` 中分开插入以下四行，保留中间已有的其他规则。已接入的设备无需重复添加。

| 插入位置 | 引用 |
| --- | --- |
| Lan 之后 | `RULE-SET,https://lemonbubblewater.github.io/Shadowrocket-Rules/rules/personal-reject.list,REJECT` |
| 共享服务例外之后、YouTube 之前 | `RULE-SET,https://lemonbubblewater.github.io/Shadowrocket-Rules/rules/personal-ai.list,AI` |
| 紧跟上一行、仍在 YouTube 之前 | `RULE-SET,https://lemonbubblewater.github.io/Shadowrocket-Rules/rules/personal-global.list,Global` |
| TikTok 之后、GlobalAI 之前 | `RULE-SET,https://lemonbubblewater.github.io/Shadowrocket-Rules/rules/personal-china.list,China` |

## 编辑与校验

每条规则前一行写日期和用途。日期为纳入或修改这份清单的日期。以下使用示例域名。

```text
# 2026-12-15 | 示例中的 AI 专用接口
DOMAIN,assistant.example.org,AI
# 2026-12-15 | 示例站点的其他子域
DOMAIN-SUFFIX,example.org,Global
```

- 跨表顺序由本地主配置决定，固定为 **REJECT → AI → Global → China**。源文件中调整行序不能改变跨表顺序。允许优先级高的精确例外或更窄的子域，禁止重复、同策略冗余及前置宽后缀遮蔽后续规则。主机名使用小写，精确域名不匹配子域。
- 如果需要调整内置回归样例的归属，同步评审 [测试预期](tests/test_rules.py)。当前保持四个位置。若将来确需大量广告放行，再评估在 AdvertisingLite 正前方单独增加一组。
- 源文件和注释也公开。请勿提交设备配置、内部域名、地址、节点信息或任何凭据。发布文件只有三行版本头及两列规则。
- 合并到 main 后，查看构建摘要。列表头包含同一个源码提交的前 12 位、提交日期（UTC）和各自条数。跨表调整后，在每台设备刷新并查看「规则集 URL」，检查全部成功和四表版本一致。客户端分别缓存文件，可能短暂混用新旧版本。
- 迁移域名时，先评估新旧列表不一致的影响。高优先级窄例外应先发布并确认设备已刷新，再发布低优先级宽后缀。需要回退时还原源码变更并重新部署，或在设备上切回之前的完整本地配置。

## 测试与上游监测

在已提交、无本地修改的仓库根目录运行。Python 3.9 以上，联网巡检还使用 curl。构建目标必须为空目录。

```sh
python3 -B -m unittest discover -s tests -v
python3 -B -m scripts.build --out "$(mktemp -d)"
python3 -B -m scripts.drift
```

每周一 01:17 UTC（北京时间 09:17）计划读取 [30 份 MagicRule 表](scripts/upstream.txt)，也可手动运行。比较每条个人规则涉及的精确域名、父子后缀和关键词交集，并监测关键词、进程、User-Agent 和 URL 规则变化，检查下载失败及规则数量异常下降。交集变化表示需要复核，不能直接推断最终连接路径。检查不模拟客户端缓存、IP、GeoIP 和应用进程匹配。

巡检只读规则，出现问题时创建或跟进同一个 Issue。首次基准为 2026-12-14 的公共表快照。新加的个人规则如果与公共表重叠也可能触发提示。人工作出判断后，可以使用 `python3 -B -m scripts.drift --print-baseline` 输出候选基准，与 `tests/upstream-baseline.json` 比较并单独提交经过确认的差异。巡检不会自行改动源码或基准。
