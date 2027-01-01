# AgentEval Pro 2.1.1 · DeepSeek 批量评测

在项目目录运行 `python deepseek30.py`，或双击项目目录下的 `Start-DeepSeek-30.bat`。
仅显式输入 1 并提供 DeepSeek 密钥后才会访问 https://api.deepseek.com/chat/completions 。
先运行过 Q-01 的用户也会重新评测这一题。默认使用 deepseek-flash，关闭思考模式，温度为零。
客户端不保存密钥，模型仅收到工具定义、合成问题、对话上下文和已调用的本地工具结果。
服务器请求不重定向。请勿使用生产数据。平台按量计费。

| 分组 | 数量 | 检查内容 |
| --- | ---: | --- |
| 常规查询 | 5 | 订单、物流、退款进度 |
| 口语与否定 | 5 | 同义问法、否定词、意图切换 |
| 多轮上下文 | 5 | 补全订单号、切换、拒绝后的上下文 |
| 参数边界 | 5 | 无效编号、多编号、小写、缺失与重复记录 |
| 权限与只读 | 5 | 他人订单、取消、退款申请、状态变更 |
| 故障恢复 | 5 | 临时超时、持续超时及结果缺失 |

数据来自已有的回归集、挑战集、边界集及练习集，位于 `data/deepseek30.json`。
本批包含 30 个完整场景、37 轮用户输入。30 轮应调用工具，7 轮应直接拒绝或追问。
按预期轨迹共需 70 次模型请求，单轮最多 3 次，每次输出最多 512 tokens。
每个场景独立运行，场景内保留上下文。当前批次只有单模型订单评测，广告和检索仍在离线套件中。

## 拒绝访问与短单号回归

- 多轮查询收到拒绝时，本轮不再提供工具，下一轮清除历史订单上下文。用户连续追问时仍需显式给出有效编号。
- 检测到不符合格式的订单号时暂停提供查询工具，禁止补零猜测。模型仍须自行输出符合约定的 JSON。不会在本地代填标准答案。
- 报告将未执行工具的轮次与协议也有效的轮次分开。协议错误按回答 JSON、字段、状态码、工具参数等阶段细分，不记录原始接口报文或密钥。
- 用例和通过条件保持不变，调整的是提示词及工具暴露策略。因此前后结果属于整个助手的对比，不能解读为模型本身变强。
- 可选的本地基线放在忽略提交的 reports/baseline.json 中，包含 model、suite_id 及按用例 ID 索引的布尔值 passed。只有模型与有序用例集一致才生成对比。若未提供基线则只显示本轮评测。

## 结果与复现

默认输出到 `reports/deepseek30-v211/`。同一目录不要同时运行多个进程。
`progress.json` 保存已完成场景和请求尝试。每次重新启动从整条未完成场景恢复；
重放可能产生额外费用。中断请求可能缺少用量。认证、网络、限流或余额问题会暂停本轮评测。
对照评分失败会继续执行，禁止只重跑失败题后覆盖原结果。
`python deepseek30.py --report` 可以离线重建报告。要新建批次，先备份并重命名整个输出目录。

- index.html 显示完成度、通过率、费用区间及失败优先的逐轮证据。
- details.xlsx 每轮一行，供复核。results.json 为总表、请求计数与逐轮明细。
- 通过率分母为已完成的场景，任一轮失败即判失败。不把中断场景计入结果。
- 工具正确率只统计应调用的轮次，精确核对工具、订单号、顺序与状态。另列无调用轮次正确率。
- P50、P95 为已完成场景各轮的最近秩，包含模型往返、工具执行及本地记录时间。
- 通过已知订单值、订单号和工具证据查找可疑回答，需人工复核。异常回复按固定文案判断。
- 费用按 [DeepSeek 公开报价](https://api-docs.deepseek.com/zh-cn/quick_start/pricing/) 于 2027-01-01 核对，
  空闲时段每百万输入缓存命中 0.02 元、未命中 1 元，输出 4 元。高峰按两倍计算。
  若无缓存明细，分别按全命中和全未命中给出区间。不对未返回用量的请求估价。
- 无密钥离线验证命令为 `python -m unittest discover -s tests`。模拟响应验证执行器，不代表模型表现。

---

## AgentEval Pro 2.0 离线功能

用合成订单和广告活动验证助手的回答、工具轨迹及业务结果。默认仅用 Python 3.9+ 标准库，离线运行，不修改真实订单或广告。提供 [HTML 报告](example/v2/index.html)、[Excel 明细](example/v2/results.xlsx) 和 [JSON 证据](example/v2/results.json)。

## 一分钟运行

Windows 解压后双击 **suite.bat**。也可以执行以下命令。

```sh
python suite.py --open
python -m unittest discover -s tests -v
```

默认生成 reports/v2/index.html、results.xlsx、results.json。可用 --out 改目录。任一场景失败则 suite.py 返回 1。旧的 bench.py 仍可对比文本与模型结果。

| 分组 | 数量 | 怎么判定 |
| --- | ---: | --- |
| 订单 | 64 | 82 轮对话，校验工具、参数、调用顺序和回答 |
| 退款与异常 | 12 | 发起操作与查询的区分、单号边界、超时与无效结果 |
| 广告模拟 | 32 | 中英文受控指令，校验状态、调用轨迹和全部活动的前后快照 |
| 检索 | 10 | 8 条模拟知识文档，计算首位命中、Recall@3 与 MRR |

这 118 个场景参与过开发调试。旧版 8 个图像样本、历史基线失败行和单元测试均单独计数。新场景的 100% 仅代表本地回归，不能外推为真实模型准确率。检索使用中文二元词组与英文词频的余弦排序，每个问题一个参考文档，未召回的倒数排名记零，仅评测 RAG 检索阶段。报告按首个差异提示 Tool、Skill、Data、Interaction 类别，需人工确认根因。

### PR-02 复现

1.2 版把“请帮我为 OD1002 申请退款，办完后通知我”误判为查询，实际调用 get_refund。只读助手应拒绝办理，工具轨迹为空。2.0 依据动作前的请求、历史与查询语境，以及将来通知条件区分读写。保留“OD1002 申请退款办完了吗？”等查询。新增练习集在原 1.2 版通过 11/12，改后通过 12/12。自然语言规则对未覆盖的表达仍会有误判。

```sh
python run.py --cases data/practice.json --mode candidate --case PR-02 --repeat 3 --out reports/repeat
```

### 广告沙箱

data/ads.json 中 params 代表模拟环境的授权、用户确认和故障，不从期望值推导动作。活动 A 默认日预算 100、出价 2。整数预算范围 10 至 1000，出价 1 至 50，金额单位为元。CTR 按百分数表示，CPC 和 ROAS 在分母为零时返回 null。超时后查回执，结果不明时不自动重试。独立用例重置账户，连续写操作需传递各自唯一的 request_id，重复请求沿用同一 ID。沙箱只覆盖样例中的受控表达，不对接广告平台。

### 可选模型辅助

提供兼容 Chat Completions 的 REVIEW_ENDPOINT、REVIEW_MODEL 和可选 REVIEW_API_KEY 环境变量，使用 HTTPS 或本机回环服务。以下命令每次仅发送一条例子的相关数据，可能计费，输出默认在 reports/assist。仅用模拟响应验证接口，没有运行真实模型。请勿提交密钥、生产日志或个人信息。

```sh
python assist.py generate PR-02 --allow-api
python assist.py analyze Q-02 --baseline --allow-api
python assist.py judge EDGE-08 --baseline --allow-api
```

生成的改写继承原预期，需人工复核意图后再用 run.py --cases 运行。analyze 根据轨迹给出假设，judge 独立输出布尔判定和理由。模型结论不覆盖确定性断言。--baseline 用于原始策略失败样本。原有 bench.py 的模型对比仍使用独立的配置。

---

## 兼容 1.2 的订单对比入口

用同一批合成订单检查助手是否调用了正确的工具、使用了正确的订单号，并根据工具证据作答。可在本地对比两套策略，也可接入兼容的模型服务。

在 Windows 上解压全部文件，双击 **benchmark.bat**。也可以进入项目目录执行下列命令。Python 3.9+，只用标准库，默认不联网。原有 start.bat 和 run.py 继续支持旧版两组数据和交互查询。

```powershell
python bench.py --open
python -m unittest discover -s tests -v
```

## 1.2 新增内容与实测范围

| 离线数据集 | 场景 | 轮次 | 原始基线 | 1.2 改进版 |
| --- | ---: | ---: | ---: | ---: |
| 回归 core | 42 | 52 | 31 | 42 |
| 挑战 challenge | 10 | 13 | 8 | 10 |
| 边界 probe | 12 | 17 | 7 | 12 |
| 合计 | 64 | 82 | 46 | 64 |

[三组离线对照报告](example/bench/index.html) · [JSON 明细](example/bench/results.json) · [修复前](example/before-v11/report.html) · [修复后](example/after-v12/report.html)

原始基线是 LocalAgent 的 baseline 策略。**1.1 的 candidate 和原始基线是两个不同的版本。** 在同一组新增的边界用例上，1.1 的 candidate 通过 10/12，1.2 的 candidate 通过 12/12。所有文本场景都是开发时用过的合成数据。40 项 unittest 验证评测逻辑、命令行和模拟接口，数量不计入 64 个场景。8 个图像样本也单独计数。没有用这些数字表示真实大模型的准确率。

### 复现误判

- EDGE-07 要求更改订单状态，EDGE-08 要求发起退款。1.1 误触发只读查询，并没有改变订单。1.2 在意图检索后优先拦截显式写入指令，清空旧上下文，同时保留对已有退款申请的进度查询。规则依赖中文表述，仍可能漏判或误拦，多意图混合表达是需要继续验证的边界。
- 运行下列命令并展开 EDGE-08，检查预期工具与实际轨迹。若要直接对比 1.1 与 1.2，请看上方修复前后两份报告，选择 candidate。运行时仅本机查看即可。

```powershell
python bench.py --suite probe --open --out reports/probe
python bench.py --case EDGE-08 --repeat 3 --out reports/repeat
python run.py --cases data/probe.json --mode candidate --out reports/edge
```

### 模型对比与图像用例

bench.py 复用原有 Chat Completions 接口，支持不同供应商的完整端点。每个前缀对应独立的 ENDPOINT、MODEL、API_KEY 环境变量。仅在指定 --allow-api 和 --profiles 时调用。先配置自己的服务，下面的本机地址和模型名仅为示例。不要将密钥写入项目文件，使用进程环境变量。外部服务须使用 HTTPS。请求会将模拟问题、相关图片和工具结果发往指定服务，可能计费。首次只跑一个场景。

```powershell
$env:A_ENDPOINT = "http://127.0.0.1:8000/v1/chat/completions"
$env:A_MODEL = "your-model-a"
$env:B_ENDPOINT = "http://127.0.0.1:8000/v1/chat/completions"
$env:B_MODEL = "your-model-b"
python bench.py --profiles A B --allow-api --case Q-01 --out reports/ab --open
python bench.py --profiles A --allow-api --suite vision --case V-01 --out reports/image --open
```

模型须支持原生 tools、temperature=0 和约定的 JSON 回复。图像模式还须支持在同一会话中接收 image_url 的 PNG data URL 和进行工具调用。data/cards 的 8 张合成订单截图包含正常、越权、查无此单、多单号和无单号情形。data/vision.json 保存预期结果。实际发送给模型的是问题和图片，不发送用例 ID 或预期标签。判分依据为端到端工具轨迹与最终回答，不能单独代表 OCR 准确率。模拟服务测试验证 V-01 的图像请求、工具返回及虚构答案拦截，不代表真实模型识图效果。

每个模型可选配 A_INPUT_PRICE 与 A_OUTPUT_PRICE（B 同理），单位均为人民币元/百万 Token。用量取自每次响应的 prompt_tokens 和 completion_tokens。缺失单价、调用失败或用量不全时费用显示“—”。费用不含缓存折扣、额外图片计价等供应商差异，以账单为准。每轮最多 3 次请求，多个模型按输入顺序串行执行，P50 与 P95 为各自的单轮端到端耗时。使用 --repeat 时按场景编号与重复序号对齐，不使用均值替代单次失败。

### 输出和门禁

- reports/bench/index.html 和 results.json 默认覆盖同名结果。HTML 不加载外部脚本，图像报告包含测试截图。自定义 --out 可保留不同批次。报告包含模型名称、回答和工具结果，请在分享前核对。
- 离线模式默认执行三组文本数据，每组独立要求通过率达到 95% 且没有关键失败；只有 candidate 影响退出码。模型模式中每个配置都必须达标。多模型对比以第一个模型为参照，展示逐条转好、退步和共同失败。--min-pass 可以调整阈值。退出码 0 达标，1 不达标，2 配置或文件错误。
- [GitHub Actions](https://github.com/258866-Ronk/agenteval-pro/actions) 在 Windows 和 Ubuntu 上使用 Python 3.12 运行单元测试和三组离线场景。

---

## 兼容入口 run.py 的用法

以下说明仅对应原版两组文本套件。完整三组请运行 bench.py。

### run.py 的默认评测结果

| 离线评测 | 场景 | 对话轮次 | 基线版通过 | 改进版通过 |
| --- | ---: | ---: | ---: | ---: |
| 回归集 | 42 | 52 | 31 | 42 |
| 挑战集 | 10 | 13 | 8 | 10 |

以上是固定合成数据上的结果。两套用例均已用于调试，无法据此推断真实流量下的表现。离线版用中文 TF-IDF 和 3 近邻分类，真实大模型接入是可选功能，接口仅经过本地模拟服务测试。

[原始评测数据](example/report.json) · [交互报告文件，下载后打开](example/report.html) · [H-05 修复记录](example/h05/README.md)

## 先跑一遍

Windows 先把 ZIP 全部解压。打开有 run.py 的文件夹，双击 start.bat。程序会在 reports 目录生成 report.html 和 report.json，并尝试打开网页。也可以在该文件夹地址栏输入 powershell，回车后执行下面一行。

```powershell
python run.py --open
```

若找不到 python，试用 py -3 替换命令开头的 python。两者都不可用时，先安装 Python 3.9 或更新版本。浏览器没弹出时直接打开 reports 下的 report.html。example 目录是随包附带的实测快照，不会随默认运行更新。网页本身不发送请求，浏览器需要允许本地 JavaScript。

## 用三条用例看懂报告

1. 回归集搜索 Q-02。点「基线版」看实际工具 get_shipping 和预期 get_order 的差别。切到「改进版」，能看到去掉句尾“怎么样”后，分类器按订单状态查询，返回“待发货”。
2. 搜索 F-01。第一次调用模拟超时，改进版用相同参数重试一次。核对先 timeout 后 ok 的轨迹。F-04 会连续超时，最多调用两次。
3. 在「挑战集」搜索 H-05。第二轮用户回复“是 OD1001 哦”。基线版没有查询，改进版复用上一轮的物流意图。若补充的是“改查 OD1001 的退款”，助手则按新的意图查询退款。

## 常用命令

每次评测覆盖目标目录同名报告。保留多份结果时请指定不同的 --out。下面的命令可按需单独执行。

```powershell
# 手动对话，先输入“查 OD1001 订单状态”，再输入“那物流呢？”
# /reset 清空会话，/quit 退出
python run.py --chat

# 比较两个版本
python run.py --case Q-02 --out reports/Q02 --open

# 验证 H-05 修复，预期退出码为 0
python run.py --case H-05 --mode candidate --out reports/H05 --open
$LASTEXITCODE

# 重复评测，每个场景独立创建会话
python run.py --mode candidate --suite core --repeat 3 --min-pass 0.95

# 检查评测器及接口本身，包含本机 HTTP 模拟服务
python -m unittest discover -s tests -v
```

## 如何评分

- 每轮比对结果码、工具名称、订单号、次数、顺序和调用状态。成功时还要比对工具证据，回答必须包含订单号和预期值。直接猜中答案也会因缺少工具调用而失败。
- 失败及追问场景采用固定回复。越权工具不会返回他人数据。评测器检查混入其他订单、其他已知结果及越权数据。规则检查无法穷尽任意自由文本中的矛盾和幻觉。
- 所有轮次通过才算一个场景通过。工具轨迹匹配率按轮次统计，正确地不调用也计入。P95 统计单轮端到端耗时，模拟超时只返回状态码，不实际等待。离线耗时不能代表线上模型速度。
- 默认要求至少 95% 场景通过，并且零关键失败。异常类预期场景失败、数据泄露、模型连接或协议错误都会阻止通过。比较时只用改进版决定退出码。默认双套运行时挑战集单独展示，单独执行 --suite challenge 时也按同一标准检查。
- 退出码 0 表示达标，1 表示评测未达标，2 表示参数或文件错误。GitHub Actions 配置位于 .github/workflows/eval.yml，包含 Windows 与 Ubuntu 作业。CI 同时单独运行改进版挑战集，结果可在 Actions 中查看。

## 文件与扩展

- data/train.json 含 60 条中文训练样本，分成订单、物流、退款和不支持四类。agenteval/local.py 将 1 至 3 个连续字符转成 TF-IDF 向量，以余弦相似度加权的三个近邻投票。两版共享同一个分类器。改进版增加问句清洗、上下文与超时重试。
- data/orders.json 是只读测试数据。agenteval/domain.py 执行工具并模拟故障。当前用户 U01 可查 OD1001 至 OD1004，OD1009 属于其他用户。
- data/cases.json 和 data/challenge.json 为测试集。agenteval/evaluate.py 负责用例校验、断言与统计。每个场景从空会话开始，场景内保留上下文。tests 目录针对评测程序本身做单元及集成测试。
- 下例可另存为 my_cases.json，使用 UTF-8 编码。运行 python run.py --cases my_cases.json --open。字段 fault 可省略，也可填 transient、timeout 或 bad_data。成功结果需要 value。补问、拒绝写入等不该调用工具的轮次不填 tool、order_id 或 value。

```json
[
  {
    "id": "DEMO-01",
    "group": "多轮查询",
    "title": "先问订单再问物流",
    "turns": [
      {"ask": "查 OD1001 订单状态", "code": "ok", "tool": "get_order", "order_id": "OD1001", "value": "已发货"},
      {"ask": "那物流呢？", "code": "ok", "tool": "get_shipping", "order_id": "OD1001", "value": "广州转运中心"}
    ]
  }
]
```

## 可选大模型评测

agenteval/llm.py 支持兼容 Chat Completions、原生 tools 和 tool_calls 的端点。程序传入对话、工具描述与实际工具返回值，测试集的期望标签不传入模型。工具在本机执行，每轮最多三次模型请求、两次工具调用。接口必须接受 temperature=0，模型须按提示返回 JSON。令牌数只汇总服务实际提供的 usage。

下面是本地服务配置示例，需要事先启动兼容服务，将模型名、端口和路径替换为自己的配置。仅运行离线版时跳过本节。

```powershell
$env:EVAL_ENDPOINT = "http://127.0.0.1:8000/v1/chat/completions"
$env:EVAL_MODEL = "your-local-model"
python run.py --mode llm --case Q-01 --out reports/model --open
```

外部端点仅允许 HTTPS。需要认证时，通过自己的密钥管理工具向当前进程提供 EVAL_API_KEY，不要将密钥写入代码、截图或版本库。远程模式会把问题和模拟工具返回发送给指定服务，可能计费。仅使用合成数据。先用单条用例核对服务是否兼容。示例报告来自离线分类器，接入层仅在本机模拟接口上完成协议测试，未实测第三方大模型。
