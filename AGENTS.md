# AGENTS.md — 个人分流规则维护指南

本仓库为**公开脱敏仓库**，日常仅编辑 `personal.txt`，由 GitHub Actions 校验并构建四份 Shadowrocket `RULE-SET` 列表发布至 GitHub Pages。

## 1. 编辑范围与安全红线

- **只改 `personal.txt`**：不要手改构建产物，也不要擅自放宽 `scripts/build.py` 或 `tests/test_rules.py` 的校验逻辑。若新规则命中 `tests/test_rules.py` 中 `test_reference_routes` 的回归锚点域名，必须先向用户确认，不得自行修改测试预期。
- **严禁提交隐私与设备信息**：本仓库所有文本（含注释与文档）均公开可见。**绝不写入**内网/公司内部域名、任何 IP 地址、机场或节点分组名称、订阅地址、证书、密钥或本机绝对路径。
- **拒收并转交本地 `Base.conf` 的场景**：
  1. 涉及内网域名、私人服务器 IP 或专有隐私地址；
  2. 需要指向 `REJECT` / `AI` / `Global` / `China` 四组之外的其他本地自定义策略组（如邮箱、流媒体或特定地区节点组）；
  3. 需要为下游公共广告表（`AdvertisingLite`）添加“误杀放行”的正常站点（因本仓库 `Global` 插槽靠前，广告放行应在设备本地 `Base.conf` 的 `AdvertisingLite` 紧上方维护）。

## 2. 策略槽位与类型选择

- **跨表真实优先级固定为 `REJECT > AI > Global > China`**（由设备本地主配置的 `RULE-SET` 插槽顺序决定，**调整 `personal.txt` 中的行序不会改变跨表优先级**）：
  - `REJECT`：精确广告与统计追踪拦截。**默认只用 `DOMAIN`**，除非用户明确确认独立域名整站均为广告，严禁对大型综合域名写 `DOMAIN-SUFFIX,...,REJECT`。
  - `AI`：境外 AI 服务、模型 API 与海外 AI 开发工具。
  - `Global`：不希望随 `AI` 切换地区的海外通用网站及支付、客服、监控等共享服务。
  - `China`：中国大陆服务、国内 AI 平台、国区更新与下载 CDN（默认直连）。
- **`DOMAIN` vs `DOMAIN-SUFFIX`**：
  - 独立品牌站点优先用 `DOMAIN-SUFFIX`；
  - 共享云厂商或大厂域名下的特定接口（如 `*.aliyuncs.com`、`*.amazonaws.com`、`*.akamaized.net`、`*.qq.com`、`*.baidu.com`）只对具体业务子域或精确主机写规则，严禁放宽到顶层共享后缀。

## 3. 严格语法与分段规范（`scripts/build.py` 强制校验）

1. **紧邻注释**：每条规则**紧挨着的上一行**必须是 `# YYYY-MM-DD | 用途说明`（用当天日期，中间不能隔空行，`#` 后及 `|` 两侧各留一个半角空格）。
2. **规则格式**：严格三列 `TYPE,lowercase-fqdn,POLICY`（仅限 `DOMAIN` 或 `DOMAIN-SUFFIX`，全小写公网域名，无空格、协议头、端口或路径）。
3. **分类归位**：按用途放入 `personal.txt` 既有分段（`# 广告和统计`、`# AI 专属例外`、`# 共享服务`、`# 海外开发工具`、`# 国内 AI`、`# 百炼与千问`、`# 国内模型和开发平台`、`# 苹果中国服务与更新`、`# Office 下载`），无匹配分段时再新建简短中文分类标题，勿无序堆在文件末尾。
4. **冲突与冗余**：
   - 禁止重复规则与同策略父子域冗余（新增 `DOMAIN-SUFFIX` 时须同步移除同策略下已被其覆盖的子域）；
   - 禁止高优先级宽后缀覆盖低优先级窄规则（例如 `AI` 已有后缀时，`China` 不能再写其子域）；
   - 允许“高优先级窄例外 + 低优先级宽后缀”，但跨表新增此类组合时应建议分两步发布（先发高优窄例外并确认设备刷新，再发低优宽后缀）。

## 4. 标准验证与发布顺序（顺序不可颠倒）

`scripts/build.py` 强制要求 Git 工作区干净（无未提交改动），请严格按以下顺序执行：

```sh
# 1. 编辑后先跑单元测试（工作区未提交时可正常校验语法与冲突）
python3 -B -m unittest discover -s tests -v

# 2. 测试全绿后提交
git add personal.txt
git commit -m "<简明中文变更说明>"

# 3. 在干净工作区做本地构建抽检（输出目录必须为空）
tmp_out="$(mktemp -d)" && python3 -B -m scripts.build --out "$tmp_out" && rm -rf "$tmp_out"

# 4. 推送触发 GitHub Pages 自动发布
git push origin main
```

- **多表变更提醒**：若 `scripts.build` 提示本次改动涉及 **≥2 张表**，回复用户时必须提醒其在各设备的 Shadowrocket 中刷新配置，并检查「规则集 URL」全部拉取成功且四表头部 12 位 `commit` 号一致。
