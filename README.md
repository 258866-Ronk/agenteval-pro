# AgentEval Pro ｜ 中文订单助手自动化评测

给助手一句话，检查它有没有选对工具、传对订单号，是否根据工具结果作答，以及失败后是否按约定处理。所有订单、用户和故障均为虚构。默认完全离线，只用 Python 标准库，建议 Python 3.12，最低 3.9。无需显卡、数据库或 API 密钥。

## 评测结果

| 离线评测 | 场景 | 对话轮次 | 基线版通过 | 改进版通过 |
| --- | ---: | ---: | ---: | ---: |
| 回归集 | 42 | 52 | 31 | 42 |
| 挑战集 | 10 | 13 | 8 | 10 |

另有 28 项自动化测试检查评测程序和接口。以上是固定合成数据上的结果。两套用例均已用于调试，无法据此推断真实流量下的表现。离线版用中文 TF-IDF 和 3 近邻分类，真实大模型接入是可选功能，接口仅经过本地模拟服务测试。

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
- 退出码 0 表示达标，1 表示评测未达标，2 表示参数或文件错误。GitHub Actions 配置位于 .github/workflows/eval.yml，包含 Windows 与 Ubuntu 作业，仓库推送后可用。CI 同时单独运行改进版挑战集，结果可在 Actions 中查看。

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
