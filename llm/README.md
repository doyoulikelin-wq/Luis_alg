# 癸癸怎样生成一轮回答

从 [服务端入口](../server/advisory.py) 进入 [意图判断](../server/advisory_routing.py)、[历法和盘面上下文](../server/advisory_context.py)、[回复组合与校验](../server/advisory_response.py)。本目录的对应文件由 `python3 -B tools/check_modules.py --write` 从仓库根目录生成。

普通对话两端共用 `advisory.answer(question, memory, profile, native, …)`。输入是本轮问题、已获授权的历史、出生档案及可选的时点观测。输出是回复文本和本轮实际采用的书名、篇章。喜用由 GX 计算，语言模型负责判断用户在问什么、选择有依据的信息并组织表述。

```mermaid
flowchart TD
    I[iOS 正式会话] --> A[本人档案、当前线程与账号记忆]
    W[网页测试会话] --> B[本次四柱、测试会话与命盘修订号]
    A --> R[本轮路由与对象判断]
    B --> R
    R -->|feng_shui| F[匹配规则并核对详细分析]
    F --> H[优先摘取完整结论和条件，上限 100 字]
    H --> O
    R -->|profile| P[按所问字段读档案]
    R -->|personal| X[本命与流层事实 / GX 已核结果]
    R -->|theory| K[典籍检索、引句核对]
    R -->|chat| M[对话记忆与任务要求]
    X --> S[生成答复]
    K --> S
    M --> S
    S --> C[校验引文、出处和回复完整性]
    P --> O[客户端结果]
    C --> O
```

## 先定位代码

| 要看的问题 | 代码入口 |
| --- | --- |
| 生辰资料校验与按需回读 | [advisory_profile.py](advisory_profile.py) |
| 系统提示词、路由修正、取哪项工具 | [advisory_prompts.py](advisory_prompts.py) 的 `ROUTING`、`PERSONA`、`PROFESSIONAL` 和 [advisory.py](advisory.py) 的 `answer` |
| 风水短答、出处和详细分析 | [feng_shui.py](feng_shui.py) 的 `select`、`RULES`、`answer` 和 `summarize`，以及[出处范围](../SERVER.md#风水问答) |
| 模型名、消息结构、生成上限、流式协议 | [streaming.py](streaming.py) 的 `chat_request`、`model_text` |
| 正式账号记忆、调试会话记忆 | [storage.py](storage.py) 的 `memory` 和 [lab_context.py](lab_context.py) 的 `test_memory` |
| 生成测试台输入、本命、大运、节气与流日 | [lab_context.py](lab_context.py) 的 `chart_input`、[reading_context.py](reading_context.py) 的 `build`、[luck_periods.py](luck_periods.py) 的 `timeline` |
| 使用 GX 的输入输出、作用域与排名 | [advisory.py](advisory.py) 的 `analyze`、`ranked_rows`、`row_info`、`scoped_reading` |
| 查询资料、引用字句与生成来源卡 | [classics_search.py](../materials/classics_search.py) 与 [引文校验](advisory_citations.py) 的 `quote_options`、`CitedProse` 和 [回复生成](advisory.py) 的 `compose` |
| 命的形状的机制说明、图中个人选项 | [shape_knowledge.py](../shape/shape_knowledge.py) 与 [shape_context.py](../shape/shape_context.py) |
| 用量如何累加 | [usage_meter.py](usage_meter.py) 的 `capture_usage`、`UsageMeter.summary` |

## 个人判断先核对当事人

对话先确认分析对象，再从当轮命盘取排运性别。男命、女命各取通用线索和相应专条。未填时只保留通用内容，不从旧盘或称呼猜测。App 的完整档案要求照旧。测试台直接填四柱时另选本次性别，改变它会切换命盘修订号。性别本身不足以补出生日、地点或大运。

本命解读（`chart`）把 [Y1212 当代资料索引](../materials/README.md#y1212)放在 `chart_reading.reading_notes` 中。单查流日和单查 GX 排名不附整份索引。日干阴阳决定十二宫顺逆，排运性别只筛该资料的解释分支。身强弱、喜忌和制化要另有依据。用[同盘分支测试](../server/test_reading_notes.py)和[对话回归](../server/test_chart_dialogue.py)核对模型收到的字段。

## 网页与 iOS 怎样传入事实

| 环节 | iOS | 网页调试台 |
| --- | --- | --- |
| 入口 | `POST /guigui/api/v1/conversations/{id}/messages`，携带 `client_id`，通常协商 SSE | `POST /guiguillm/api/sessions/{id}/turns`，携带测试会话、`client_id` 和时区，返回一轮 JSON |
| 命盘 | 每次尝试同步档案版本。时辰已知、盘有效、观测时区相符时，发 `analysis_input` 和 `observation_context`。选择星图时还可传 `shape_context` | 默认采用已存档案。可手填四柱或选择历法和出生信息。仅出生资料可复算、与当前测试柱一致且能核对排运时生成五层观测。手填四柱可解读本命、指定年份及月份 |
| 历史 | 账号范围。预算 `Σ(字符数+96) ≤ 48000` 时按时间读全部以往消息。超过后保留本线程最近 18 条，按中文二、三字组等检索 9 个历史候选及相邻消息，并补最近其他线程 6 条 | 只取同一测试会话、同一命盘修订号、此次发送之前成功完成的轮次，倒序最多 40 轮，按 48000 字符估算预算截取 |
| 形状问题 | 服务器可在模型前校验用户点选的对象，再进入确定性说明或个人图形解读 | 共享路由返回机制主题时，用对应的机制说明答复。测试台接口没有 iOS 点选形状的输入 |
| 回复 | 上游文本分块，通过 `progress / delta / done` 等事件发给 App。最终答案与引用随完成事件返回 | 逐月长答直接收集与 iOS 一致的正文流，再向网页返回 JSON。其他请求默认向模型要带 `answer`、`source_ids` 的 JSON，已排盘的回复格式异常时可转正文重试一次 |

正式使用的会话读写、认证和审计由宿主后端负责。其 `server.py:save_turn` 通过会话所有权、`client_id` 和命盘修订检查保护归档。调试台的 `lab_store.py:send_turn` 固化本轮四柱、时点、耗时、引用和用量。这里提供两种记忆查询和网页输入生成的算法，可用内存 SQLite 复验。

## 路由、系统提示词与模型调用

1. `answer` 先处理紧邻上轮的简短确认以及部分可确定的本人喜用请求。其余情况由路由模型阅读本轮问题、当前线程最近 12 条消息（每条保留末 650 字符）、已填的柱位和书目索引，输出结构化意图。主路由有闲聊、理论、本人解读、本人档案和风水五类，还会辨别翻译或代写、他人盘、需要的时间层和是否追问依据。
2. 服务端复查模型分类。例如「我今日运势怎么样」即使被分入闲聊或只分配流年，仍进入本人流日解读。问别人的盘、翻译一段文字或写台词时会保留该任务的对象。只查询已有生日或字段由 `profile_answer` 直接取值。
3. 路由用独立的 `ROUTING`。写答案时 `compose` 从 `PERSONA` 起步，专业问题追加 `PROFESSIONAL`，指定译写语言时追加语言约束，最后根据输出模式追加 JSON、正文或来源首行要求。盘面事实、检索结果、本轮操作要求打包为 user 消息中的 JSON。iOS 与网页的提示词差异主要位于输出格式和各自提供的事实。
4. 默认保留 DeepSeek。离线模块只从运营方指定的密钥文件读取对应供应商的凭据。选择 `GUIGUI_MODEL_PROVIDER=openai` 后，使用 `GUIGUI_OPENAI_KEY`，不复用 `GUIGUI_MODEL_KEY`。OpenAI 路由用 `gpt-6-luna`，推理强度 `none`，最多输出 1024 tokens。寒暄和简短独立代写使用 Luna（`none`），普通日常问答使用 `gpt-6.1-terra`（`none`）。倾诉、记忆纠正、持续翻译、图片和专业问题优先使用 `gpt-6.2-sol`（`low`）。合盘、三层及以上联合解读或多项交叉论证才有机会使用 Sol 的 `medium`。每次升级后，同一服务进程须再处理九次非图片正文请求才能再次升级，重启后重新计数。分类、摘要和已完成消息的重放均不计入。专业解读上限 12288，普通答复或盘面受限的答复为 6144。用量计量依赖模型回包，未报告的字段保留未知。

明确的风水问题直接匹配场景和要点，隐含问法由共享路由返回 `feng_shui.Request`，交给同一生成流程。`DETAIL` 生成分析和出处编号，`reviewed_answer` 检查引文与书名，古籍附核实的原句，癸癸规则单列。先摘取完整结论和紧随的条件段。仍需提炼时，摘要提示词 `SUMMARY` 只接收核对后的详细分析，使用 `gpt-6-luna` 和 `none`，生成上限 384 tokens。优先用 50 字讲清，关键条件需要时允许放宽，服务端硬上限 100 字（含标点）。短答缺失或超长时优先使用分析开头的完整表述，无法提取完整短句时保留展开提示和原分析，不再请求模型。使用量按 `answer` 和 `summary` 分开统计。

查看按源码实际拼接后的路由提示词与写作基础提示词，可在仓库根目录执行以下命令。

```sh
PYTHONPATH=llm:materials:shape python3 -c 'import advisory as a; print(a.ROUTING, a.PERSONA, a.PROFESSIONAL, a.JSON_REPLY, a.TEXT_REPLY, sep="\n\n")'
```

## 本人喜用和当天流日怎样进入回答

- `analyze` 核验出生时辰、四柱和输入 schema。每次最多接收一个时点，流盘五个字段是大运、流年、流月、流日、流时。核验算核回包时会比对请求标识、算法版本、返回的本命、观测时间及五层干支。
- 对 GX 双榜，`row_info` 保留竞争名次、并列和十进制分数字符串。只有方向榜中第一名、满足 `pure` 且非空的元素组可以对应 `alternatives`。尊神、佐神和单动作排名分别传入。模型只解释所问时点、榜单及已核结果。算法本体见 [GX](../gx/)。
- `narrative_facts` 按本轮所问的层取事实。对流日、流时，先核验 GX 回传时点与当前有效期、设备时区，再由 `reading_context.build` 按该时区独立重算民用干支、检查采样是否仍在当前时段。按 23 时起次日日柱。流日及流时连同十神、藏干和盘内关系进入 `chart_reading.periods`。
- 指定年月的解析由 `calendar_targets` 负责。逐月追问沿用同一命盘近期用户问题里的年份。公历年以立春划分，公历月按交节分段。`reading_context.solar_months` 从当年立春取到次年立春，按十二次交节生成 `periods.month.solar_months`，每项含起止、月干支、年干支、月干十神及与本命的关系。公历年初衔接上个节气年的两个月单列为 `before_lichun`。问婚期没有指定年份时给出当年及随后四个流年供比较，不由算法断定婚期。
- 网页手动选定的测试对象可以用第三人称提问。换盘后旧问题保留在界面，模型只读新修订的对话。提问中明确出现与当前盘冲突的另一组四柱或不同出生日期时，引导先切换测试盘。App 账号的第三方提问仍按本人档案隔离规则处理。
- 无有效个人观测时，相关层带 `unavailable`，或只提供已验证的本命及节气层。只问当日历法干支时，服务端在适用情形可单独计算 `calendar_now.day`，缺设备时区时注明北京时间。另问过去、未来日期、全天或别的时辰时，按可核时间范围作答。
- 合成例使用北京时间 2024-04-15 04:20 作为观测时间。本命为辛巳、庚寅、癸卯、戊午，当前五层为大运壬辰、流年甲辰、流月戊辰、流日己酉、流时丙寅。测试中两种回复格式都收到 `periods.day.pillar.ganzhi = 己酉`。人为将观测设为过期后，两种状态的区别可在测试中复查。

## 文章与引句怎样变成来源卡

`classics.json` 的 42 条记录提供 ID、书名、章名及适用范围。模型据此提出候选索引，精确核引与一般检索再由资料模块执行。资料评注目录中的书目、可用于检索的原文以及与某盘规则绑定的依据分别管理。[资料模块](../materials/)

要直接引句，来源须包含可用的原文。`quote_options` 从本轮检索到的文字切出可引用片段并给临时标识（如 `〖引1〗`）。`CitedProse` 缓冲至完整句，替换已准许的标识、核对直接引语是否逐字出现；验不过的带归属引句整句略去。来源卡归并到书和篇章。若模型只是依据资料作解释，所选的有效来源也可列为依据；明确要求核实某句而未取得直接支持时，回复会说明检索结果。该机制校验引文和归属，逐句事实判断仍需评测。

## 输出中断与回退

网页 JSON 已返回成功但可见答复为空时，可重新走文本流并在服务端收齐。有证据的流式答案首行须为本轮可用来源键的 JSON 数组。首行格式错误且还没有展示正文时允许重试一次。流式上游只有在正常结束标志齐全且有可见文本时成功。已有核实喜用且尚未向客户端发出任何正文时，部分写作模型错误会退回核实结果。已发出的文本不会通过上述回退重放。

## 离线验证与发布范围

在仓库根目录使用 Python 3.11+，需可读取 IANA 时区数据。

共享代码只在服务端维护。更新 `server/` 后，先检查离线目录是否有手工修改，再运行 `python3 -B tools/check_modules.py --write`，按[清单](../tools/check_modules.py)重建 `llm/`、`materials/`、`shape/` 中的共享文件。生成器摘取记忆查询与命盘输入函数，保留离线存储适配和凭据隔离。省略 `--write` 时只检查，文件缺失或内容不一致会失败。

```sh
python3 -B llm/test_pipeline.py
```

测试使用合成命盘、内存 SQLite 和本仓库的 GX 排名实现，现场算出本命及流盘结果。用内存对象代替网关 HTTP 传输，模型回复由测试函数生成。覆盖八组行为，包括本命榜首方向组进入写作输入、路由纠正后的流日、样本过期、错盘拒绝、账号与测试会话记忆隔离、引句替换与丢弃、输出回退、生成上限。验证真实模型答复质量及线上检索命中率需要另外使用已授权的资料和模型服务。

来源为 `Guigui-Backend` 修订 `c810a87335db8ea49ed50f413621144405cfd548`。整理时对照了运行服务的对话、流式、记忆、时间层、资料检索和形状相关 Python 文件及三份随附 JSON 的 SHA-256。iOS 入口按工作区的 `App/GuiguiStore.swift:postTurn`、`App/GuiguiAPI.swift:streamAnswer` 和 `Calendar/CalendarEngine.swift` 核对。核心路由与提示词沿用该修订，`storage.py`、`lab_context.py` 摘取只读算法。公开版把私有算核地址及密钥文件位置改为由运行方注入。离线测试无需配置。接入自有服务时，`GUIGUI_BLESSED_URL` 指向受信的 GX 网关，`GUIGUI_BLESSED_TOKEN`、`GUIGUI_OPENAI_KEY` 分别是凭据文件路径。
