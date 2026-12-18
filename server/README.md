# 癸癸私有服务

Python 3.11 标准库。生产入口 `https://8.160.185.134/guigui/api/v1`，systemd 单元 `guigui.service`，进程以 `guigui` 用户监听 `127.0.0.1:8776`。程序在 `/opt/guigui`，SQLite 数据在 `/var/lib/guigui/archive.sqlite3`。HTTPS 只转发本应用独立前缀。

## 接口

- `GET /health` 检查网关。`POST /register` 接收 `phone`、`username` 和 `password`。大陆 11 位号码统一存为 +86 国际格式。手机号是用户填写的登录标识，未开通短信核验。注册时生成独立账号 UUID。旧客户端传入当时经用户确认的说明版本时，服务端继续校验并保存该次记录。
- `POST /login` 使用手机号、用户名、密码三项登录，返回 `username`、`phone`、`role`、`token`、`expires_at`。普通用户角色为 `user`。App 登录有效期为 90 天，每次 App 接口鉴权通过后从当时起重新计算 90 天。旧会话仍有效时也会续期，过期或撤销的会话需重新登录。测试台和管理网页仍分别固定为 8 小时和 1 小时。服务器只保存令牌摘要。外部请求指定的角色或账号 UUID 不参与授权。
- `GET /me` 返回当前身份与失效时间。`POST /logout` 撤销当前会话。`POST /password` 用 `old_password` 和 `new_password` 更改本人密码并撤销全部会话。`POST /account/delete` 用本人当前密码确认注销并级联删除账号数据。
- 管理员使用服务器所有者预置的手机号、用户名和密码从普通登录页进入。在设置中可查阅按账号索引的资料与问答。所有密码使用独立随机盐的 scrypt 摘要。
- 忘记密码时，`POST /account/recovery-requests` 接收 `phone`、`username` 和 1 至 500 字的 `message`。格式有效的申请均返回相同回执，输入的资料无法匹配时，管理员也能看到留言。每个来源每分钟最多提交五次，同一手机号与用户名组合在 24 小时内最多接收五条，重复待处理留言自动去重。提交本身保留原密码和登录状态。
- `GET /manage/recovery-requests?status=pending|resolved` 返回 `items`、`next_cursor` 和 `pending_count`，支持 `limit` 和 `cursor`。已处理页包含重设与关闭两种结果。未匹配留言的 `account_id` 为空，只能联系核对或关闭。管理员核实本人后使用 `POST /manage/recovery-requests/{id}/resolve` 设置 `new_password`，也可从账号详情调用 `POST /manage/users/{uuid}/password-reset`。两者都撤销目标账号全部旧会话并结清该账号的待处理申请。`POST /manage/recovery-requests/{id}/dismiss` 仅关闭指定留言。新密码通过经核实的渠道交付，服务端接口只返回操作结果。

- `GET /profile`、`PUT /profile` 读写本人出生资料，返回 `profile`、`profile_revision` 和账号的 `guide_completed`。首次启动服务会给存量和新注册账号添加默认值为 0 的 `accounts.guide_completed`。`PUT /guide` 接收并返回 `{"guide_completed":true}`，可重复提交，只更新当前账号，保留生辰修订号。
- `calendar` 取 `solar` 或 `lunar`，`leap_month`、`hour_known`、`date_known` 为布尔。没有 `date_known` 的旧档案视作日期已确认。日期未知时编辑器的占位值不参与排盘、查档应答或模型输入。未确认时分时不保存 `hour` 和 `minute`。服务复核公历及农历实际天数、闰月和当地时钟。
- 地区保留 `birth_country`（ISO 两位大写国家码）、`birth_province`、`birth_city`、`birth_district`、`birthplace`（地区名称）、`birth_timezone`（IANA）、`birth_longitude`（东经正值、西经负值）和 `birth_address`。详细街道门牌单独保存，不随生辰字段发给模型。中国地区选到区县，海外选到省市。此前已保存地名、经度和时区的旧版档案可继续使用。
- 允许保存未填完的档案。缺日期、时分、性别、地区、时区或经度时，服务拒绝个人分析、附图和新增灵动岛订阅，并忽略随消息带来的旧四柱、流盘和日运。个人解读请求列明缺项，日常聊天和一般知识问答继续可用。编辑档案会清除原有订阅。
- `GET /conversations` 包含本人全部会话。`POST /conversations` 新建。`GET /conversations/{id}/messages` 返回整段对话。`POST /conversations/{id}/messages` 接收 `client_id`、`content` 及可选的 `analysis_input`、`profile_revision`、`observation_context`。后者携带观测地 IANA 时区 `timezone` 和排盘有效截止时间 `valid_until`。档案版本冲突时，客户端取最新档案重新排盘，以同一 `client_id` 重试。同会话同 `client_id` 的已完成回复会复用存档。消息的 `citations` 只含非空 `book` 和 `chapter`。
- App 可在同一消息中携带本人首页已显示的 `daily_fortune` 和对应的 `profile_revision`。简报字段为 `day`（流日干支）、`timezone`（观察地 IANA 时区）、`score`（0–100 的整数）、`suitable` 与 `avoid`（各两个四字中文短语）。服务按收件时刻和当地 23:00 换日核对干支，同时核对消息中提供的观察时区。简报过期、无对应档案版本或格式无效时忽略该字段。资料齐全时才使用简报。只问首页分数、宜忌及其含义时，回答引用当轮页面内容；同时询问本命或流日关系时结合已有排盘查证。其他问答沿用原流程。
- App 的消息接口可带一张图片。字段 `image_jpeg` 为 JPEG 的标准 Base64，解码后最多 2 MiB，含图请求体最多 3 MiB，纯文本仍限 64 KiB。只发图片时自动补上“请帮我看看这张图片。”。同一发送标识重试时须保留原图和问题。
- 图片随本人会话保存，登录后由 `GET /guigui/api/v1/images/{用户消息 ID}` 读取，删除会话时一同清除。发图当轮将图片与问题交给视觉模型，后续沿用文本记录。截图识别不修改账号命盘。语音在 iOS 上通过 Apple 听写转成可编辑的草稿，本服务只收用户确认发送的文字。
- 新版 App 发送消息时使用 `Accept: text/event-stream`。先收到带 `client_id` 的 `start`，随后每个 `delta` 带一段正文 `text`。只有事务提交后才发出 `done`，其中包含完整的 `user_message`、`message` 及引用。完成过的请求重试时可直接收到 `start` 和原答的 `done`。流开启前失败返回普通 HTTP 错误，开启后失败发出带 `status` 与 `error` 的 `error` 事件。断流前尚未完成的助手回复不会写入长期记忆。旧版客户端继续使用原 JSON 接口。
- `GET /memory/search?q=文本` 在账号完整原文中查询。服务保存全部问答。模型输入包含当前会话最近轮次、从整份个人档案按问题检索的片段及最近其他会话的片段。归属验证在服务器执行。
- `POST /analysis` 接收 `hour_known` 和 Blessed 的 `analysis_input`。`natal`、`current` 分别保留各自的状态、解释和完整五行方案。每个方案记录共同元素、主次，不同方案可替代。档案不完整时返回 HTTP 422 与 `incomplete_profile`，不调用算核。

## 模型调试后台

在 [模型调试台](https://8.160.185.134/guiguillm/) 用现有癸癸账号登录，首次使用也可以在页面注册。每个测试会话从当前账号复制八字。左栏换盘后，模型从新盘开始积累对话上下文，旧轮次、当时的八字和评注仍可回看。手填四柱和按出生信息排盘都能看指定年的流年与节气月。出生资料足以核对时间、地点和排运方向时，可进一步计算个人大运。会话、模型上下文、文字标注和评注单独保存在服务器上。测试登录使用专用网页 Cookie，有效期为八小时。

「调整」支持两种方式。直接填八字时，可从六十甲子中选各柱或一次粘贴三柱、四柱，并独立选择本次排运性别。留空只采用通用解读，手填盘不沿用账号性别。即使四柱相同，更换性别也从新的命盘修订号开始。按出生信息排盘时，下拉选择阳历或阴历、年月日、时分、性别及出生地区。闰月单列，时辰未知仅保存三柱。地区表与 App 使用同一份数据，来源见 [出生地数据授权](Birthplace-LICENSE.txt)。

- 登录后使用 `GET /guiguillm/api/chart-options` 取得农历月长、国家或地区代码与中国省市区。追加 `?country=US` 等参数取相应地区。服务端从地区表确定时区和经度。
- `PUT /guiguillm/api/sessions/{id}/chart` 接收 `pillars` 或 `birth` 二选一。测试出生表单只回显给会话本人，修改仅作用于本次测试，不写回 App 档案。出生时分按当地民用时解释，子初 23 时换日。仅发送消息不会替换页面上的盘，换人测试请用「调整」或新会话。
- 问「2026 年每个月的运势」会得到立春起十二流月的干支和交节边界，另列公历年初的衔接部分。追问「那三月呢」按所谈年份的公历三月交节分段。缺少个人起运信息时仍能看流年和流月。

登录后先显示「测试历史」，按最后更新时间倒序。管理员默认进入「全部测试」，可切换到「我的测试」。点开会话会定位最近一次对话、标注或评注。红色「最新对话」和「最新评注」按钮可分别跳转。会话本人可改名、修改评注及引用序号，或用「修改后重测」将问题带回输入框，发出后新增一轮。改过的评注同时保留创建和修改时间。

在左栏选中用户提问或模型回复中的一段文字，右键建立标注。高亮处的上标是当前测试会话内唯一的序号。在右栏对应轮次的评注框内右键可插入序号，提交后保存原文、关联的轮次与服务器时间。原文选区的起点和终点以 UTF-16 码元计数，左闭右开，便于浏览器和导出工具准确重建包含 emoji 的选区。

管理员在「全部测试」可查阅各测试人员的会话，并下载单次或全部会话的 JSON。导出按测试会话组织，包含测试者用户名、会话 ID、轮次 ID、各轮四柱、问答、引用、标注原文和评注。时间为 UTC ISO 8601。管理员的查看和导出均记入审计。

### 论道

[基础论道](https://8.160.185.134/guiguillm/#page=dao&mode=basic) · [多人匹配论道](https://8.160.185.134/guiguillm/#page=dao&mode=pair)

在 `/guiguillm/api` 下使用原登录态。论道与普通测试、正式对话各有独立的历史和上下文。输入只用代号，取得另一位当事人同意后再填盘。

- `POST /dao/chart` 预览单人的四柱。每人给 `name`，并任选 `profile: true`、`birth` 或 `pillars` 一种。手工三或四柱同时注明 `gender`（`male`、`female` 或 `unknown`）。手填盘不编造起运时间。
- `POST /dao/sessions` 创建会话，`mode` 为 `basic` 或 `pair`，`people` 依次给一或两人，合盘的 `scene` 可选 `general`、`team`、`partners`。用 `GET /dao/sessions` 看历史，按 `/<built-in function id>` 回看详情，按 `/<built-in function id>/export` 下载 JSON。
- `POST /dao/sessions/{id}/turns` 传 `client_id`、`content` 和可选的 `at`、`timezone`、`input_mode`。同一发言重试沿用原客户端编号。发言先入 `dao_turns`，完成后保存答复、可追溯的算法结果和版本、出处、耗时和用量。原话、摘记和模型观点分列。引用摘记须在本轮原话中找到。会话归属和固定盘面存于 `dao_sessions`。
- `POST /dao/voice` 接收最长 60 秒、16 kHz 单声道、16 位 PCM WAV。浏览器录音经本机独立服务转写，音频不归档，返回的文字由发言者校对后发送。未获麦克风权限可继续打字。
- 管理员 `GET /admin/dao/sessions` 只读查看其他人的记录，`GET /admin/dao/export` 导出全部，查看与导出留审计。论道没有另设评注框。普通测试的标注与资料评注仍照常使用。

### 资料评注

使用原账号打开[资料评注](https://8.160.185.134/guiguillm/#page=materials)，可按作品、版本或章节搜索，点开作品查看每个版本收录的卷、章或文章原件。每个原件可在线查看、选 1–5 星及展开所有人的评注。每人对同一资料保留一个星级，修改后更新全体均分。评注逐条保留署名和服务器提交时间。作品、版本和原件优先显示有评注的项目，按最近一条评注倒序。蓝色显示有评注及条数，灰色表示未评注。

首批资料来自同事交付清单中可核对的原始文献和文章。相同字节的副本合并。已有资料的来源显示 `/`，日期沿用原件的文件时间。测试者上传的文件对其他测试者可见，日期使用服务器接收时间，来源显示账号和日期。单文件最大 3 GiB。

作品目录由 `material_works.json` 管理，每条交付资料以原相对路径关联到一部书、一篇文章或一份其他资料。首页显示作品的收录范围，点开后显示各分册或章节的范围与依据。文章全文指所列版本的文字正文；章全文只针对该章。新上传的资料先列在「未归并」。

维护书目时，`prepare_material_corpus.py` 依照交付清单逐件核对原路径、字节数和 SHA-256，将选定版本复制到只读目录，并生成题名表和来源记录。将 `GUIGUI_MATERIAL_ROOT` 指向该版本的 `library` 后，执行 `python3 -B materials.py index` 刷新书目。题名、原文件名和原相对路径都可用于搜索。下载保留交付时的文件名。

交付中部分原文保存在 TXT 汇编或 JSON 网页留存中。`material_excerpt_index.json` 记录这些条目的交付路径、源文件 SHA-256、JSON Pointer、Unicode 字符起止和正文 SHA-256。构建时从原件复原所选段落，校验后以独立 TXT 显示题名、保存范围和出处。书目中的整份原件、另存版本、章内录文和跨页节录分别标示。网页行号指交付快照，原页后来改版可能使行号变化。

## 管理员查看对话

iOS 中进入「设置 → 用户管理」查看账号和档案。在浏览器打开 [对话后台](https://8.160.185.134/guigui/api/v1/admin/chat) 或 [登录记录](https://8.160.185.134/guigui/api/v1/admin/chat/logins)，使用癸癸 App 当前管理员的手机号、用户名和密码登录。报表网页会话有效一小时，退出网页或更改账号密码后失效。每次读取均核验管理员权限并记入审计。程序调用 JSON 报表时继续使用管理员 Bearer 会话。历史独立 HTTP Basic 凭据已停用。

管理页通过 `GET /manage/users` 搜索，可逐页展开某个账号的会话、消息和登录记录。`GET /analytics/consent` 读取可选互动统计开关，`PUT /analytics/consent` 保存设置。15 版新账号默认开启；旧账号首次从 15 版读取时应用新默认，此前明确保存的开关始终优先。14 版未升级、从未选择的账号继续沿用原默认值。启用后，`POST /analytics/events` 按 `batch_id` 去重接收预定义动作的计数，按北京时间汇总。关闭统计会同步清除该账号此前的可选互动数据。管理读取记录在 `identity_audit`。

| GET 接口 | 查询内容 |
|---|---|
| `/guigui/api/v1/admin/turns` | 账号、会话、用户与助手的消息和时间，以及每次生成尝试的命盘、token、耗时、会话登录与请求 IP |
| `/guigui/api/v1/admin/logins` | 成功登录的账号、时间和 IP；每轮对话引用发起请求的那个登录会话 |

两个接口均支持 `account`（账号精确匹配）、`from`、`to`、`limit`（1 至 50，默认 20）和 `cursor`，对话另支持 `conversation_id`。分页时保留原筛选并将返回的 `next_cursor` 用作下一页游标。时间筛选以用户发问时间或登录时间为准；单独日期按北京时间从起始日到结束日整日，带时区的 ISO 时间戳按左闭右开区间、精确到秒。网页显示北京时间，JSON 使用 UTC。

- 每次生成分别保存当时账号档案的本命、请求提交的本命和该次流盘。三柱、空大运、无观察点均按实际保存。换盘、改档后仍可核对当轮快照。
- 模型调用逐次记录提供商回执中的输入、输出和总 token，含路由、回答和重试。部分回执仅列已知值；没有报告为未知；确实未调用为 0。已完成回答的幂等重放直接返回原记录。
- `response_ms` 从用户消息进入生成处理计至服务端准备提交答复或记录本次失败，使用单调时钟，单位为毫秒。它涵盖等待会话锁、资料检索和模型调用。App 渲染和最后一段网络传输发生在计时之后。进程中断保留尝试状态。
- 登录与消息请求的来源 IP 独立记录。Nginx 用直连来源覆写 `X-Real-IP`，服务仅对回环代理信任该头。VPN 或运营商 NAT 下记录的是出口地址。
- 旧数据可查原有账号和问答时间。上线前的命盘快照、耗时、逐次 token 和登录 IP 显示为未记录。删除会话会级联删除该会话的尝试记录。

## 依据和模型

聊天会按问题选择原局、大运、流年、流月、流日、流时或喜用。问今日运势时，后端核对 App 提交的采样、算核回显和观察地历法，将带时间的五层摘要与所问流日分别放入 `chart_reading.observation` 和 `chart_reading.periods.day`；问当前时辰时另取 `periods.hour`。用户追问资料是否齐全、为何知道日期却不知干支时，按所问日期和新一轮有效样本复核。只查今天的日干支时，即使尚未建立个人生辰档案，也能使用标注时区的独立历法结果 `calendar_now.day`。整盘解读使用该账号已保存的柱位、月令、十神、藏干和生克关系。问大运时核对当前运柱，能复算交运边界时才给出运段日期。流年和流月按立春与交节切分，公历范围跨界时可分别解读。出生时分未知时暂停个人解读。喜用查询继续使用原有 GX 结果。

年、月节气表与农历月表由 iOS 随包的 `lunar-1.7.7.js` 生成。更新 iOS 历法时用 `node build_solar_terms.js /path/to/lunar-1.7.7.js > solar_terms.json` 和 `node build_lunar_months.js /path/to/lunar-1.7.7.js > lunar_months.json` 同步。服务运行时使用 Python 标准库读取这两张表。

个人分析经 Blessed 网关调用 GX-120-TOPK-V2.1。App 提交已排好的四柱和本次观察点，起运前的观察点保留四层流盘。每个有效时点返回 `algorithm_version`、尊佐取法 `baseline`、单动作榜 `actions` 和五行方向榜 `directions`。网关保留上游的名次、并列和十进制分数字符串。原有 `alternatives` 继续给出首位合格的联合五行方案，供旧客户端和灵动岛使用。[GX v2.1 接口与样例](https://github.com/doyoulikelin-wq/GX_algorithm/blob/fce4be7d7f6fea4032d4c28002a0164c5166ceea/docs/UNIVERSAL.md)

古籍出处说明该格的取法。具体动作、方向与分数来自逐盘试算。个人分析从算核随盘返回的 `classical_citations` 提取方法出处。一般典籍问答会按本轮问题和追问的主题查询只读库 `/etc/guigui/classics.sqlite3`，将相关段落交给模型。正文可引所选段落中的短句，客户端的引用栏只显示实际采用的书名和篇章。

部署时用 `classics_search.py` 从 GX 的 `evidence_seed.json`、`universal_sources.json` 构建检索库。三书私有工作录文置于 `/var/lib/bazi-knowledge/guigui-classics`，也可通过 `GUIGUI_CLASSICS_CORPUS` 指定。在该目录下保持原来的 `02_AI可读原文` 和 `04_既有研究成果/sources/texts` 结构。构建时会对照来源清单核验散列并筛选可定位的正文。录文、清单与 SQLite 文件均保存在仓库外，服务账号只需读取生成的 SQLite 文件。

模型只在服务端请求 `https://api.deepseek.com/chat/completions`，使用官方模型名 `deepseek-flash`。意图路由关闭思考，仅返回分类 JSON。生成答复时，流式和旧版 JSON 接口都显式启用 `thinking.type=enabled` 与 `reasoning_effort=high`。专业答复的推理与正文共用 12,288 token 上限，日常聊天和资料缺失说明共用 6,144 token 上限。App 和聊天记录只接收最终正文及核对过的章节。模型收到当前问题和该账号的相关消息。在本人聊天和读盘中，回复模型可读取该轮生辰设置，包括排运性别、历法与生日、时分、出生地、时区、经度和已知柱位。已填字段优先于旧答复里的猜测，仅在本题需要时提及。直接查档只返回所问项目，用户名可按需单独查询。用户档案、会话和消息长期保存于私有数据库。原生分析继续由 Blessed 按既有策略记录衍生四柱和审计结果。[DeepSeek 思考模式说明](https://api-docs.deepseek.com/guides/thinking_mode/)

### 命的形状

聊天接口的可选字段 `shape_context` 保存用户实际查看的观测时刻、时区、流层、天干或地支通道、落点和视图。服务端按当前账号的档案修订号校验，再复算干支和作用关系。附图随用户消息保存。版本 1 的单行视图按显性干支解释，版本 2 还列出地支藏干。个人星图的来源问答与模型配色规则的每日两次限额分别处理。

`shape_knowledge.json` 保存命核研究口径、当前引擎公式、五行合成与流层映射，每个主题均列明依据。高维复杂系统是项目的建模视角。现行引擎将符号映射成参数，直接求解三维数值轨迹。经典引文用于解释读图态度，轨迹与个人现实事件之间的预测关系尚无项目验证。

算法解释按账号共享每日两次额度，每天北京时间零点更新。成功回复与扣次在同一事务中写入，更换或删除会话不会重置额度，同一消息重试只算一次。询问本人图上的时间、亮核、生克与其他日常问题可继续进行。流式与普通 JSON 共用同一套规则。

## 部署和复核

论道与普通问答共用算核。先从 Luis_alg 根目录运行以下命令，目标暂存目录中应尚无 alg 和 relations 两个目录。脚本会核对 12 个公开算法文件和 32 个独立匹配运行文件。若封存的运行包内已有对应的 reading.json，可省略 aggregate 参数。

```sh
python3 -B tools/prepare_dao.py "$STAGE" --relations "$RELATIONS_ROOT" --aggregate "$READING_JSON"
GUIGUI_RELATIONS_ROOT="$STAGE/relations" python3 -B verify.py
```

将暂存的 `alg/`、`relations/` 与 `dao.sha256` 一起交给 `install.sh`。运行时分别从 `/opt/guigui/alg` 和 `/opt/guigui/relations` 加载。语音使用独立封存的 `voice-deps.tar`，与 `install-asr.sh`、`dao_voice.py`、`guigui-asr.service` 同目录。初装时随安装脚本一起运行，也可单独运行 `bash install-asr.sh`。安装会检查依赖和模型校验值，保留许可证。服务 `guigui-asr` 仅监听本机 Unix 套接字。模型、独立运行包、数据库、账号和导出件均不纳入版本库。更新现有服务时先核对生产差异，再选择文件发布。

在服务器独立的 `0700` 临时目录准备程序、模板和 `0600` 的模型凭据 `model.secret`。首次部署前备份 SQLite；若为已有生产数据库，切换期间先停止接收请求。服务启动会在同一写事务中把旧账号标为停用，移除旧会话及其灵动岛订阅，保留档案和聊天记录。

在 `0700` 临时目录准备 `0600` 的 `owner-account.json`，字段为 `username`、`phone`、`password`。通过标准输入交给 `runuser -u guigui -- /usr/bin/python3 -B /opt/guigui/identity.py set-owner < owner-account.json`，或在部署目录由 `bash install.sh` 完成。程序按原管理员的 UUID 更新身份，保留该管理员档案，撤销旧会话。用户名、手机号如已由普通用户占用会报错。同一组配置重复执行保持已有登录。此前的激活凭据和密码恢复码均已停用。用服务身份运行 `identity.py facts` 可复核停用账号、残余会话和外键错误计数。检查服务与公共 `/health` 后移除临时凭据。

2026-12-02 使用两名一次性账号通过公网 HTTPS 验证了登录、72 小时失效、密码修改与全部旧会话撤销、登出、档案和会话授权隔离、消息重试去重、跨会话回忆、完整历史查询、真实模型典籍解释与未知时辰提示。用公开构造盘调用原算核，取得本命与当前的确定结果、两项去重出处，并完成真实个人命盘对话。测试后清除了两个账号及其私有应用记录。

用户明确删除时，`DELETE /conversations/{id}` 在事务内删除本人会话及其全部消息。已经开始生成的回复会检查档案修订号，防止把已删除的上下文重新存入记忆。当完整账号档案（含元数据开销）少于 48,000 字符时，提交给模型的对话上下文包含按时间排列的全部原始消息。更大的档案会对全库执行中文片段检索、同义词扩展和相邻轮次补全。出生地、生日等档案字段可单独回看。

## 灵动岛时段推送

认证接口 `POST /island` 登记当前 Live Activity 的未来时段，最多 8 小时，登录过期时一并失效。`guigui-island.timer` 每约 30 秒检查到期时段，以原生算核本次当前结果计算可展示的喜用；生成时间不会冒充 OS 实际送达时间。推送使用 Apple 的固定生产/沙箱 HTTP/2 地址，包含原生 `stale-date`，由锁屏组件判断是否还能展示该时段结果。

启用实际远程更新需为 App ID `com.guoxue.guigui` 开启推送能力，服务器 `/etc/guigui/apns.json` 配置其 `team_id`、`key_id`、`bundle_id` 以及对应的 `/etc/guigui/apns.p8`。凭据由 root 拥有，服务组只读。缺少配置时，登记返回 `push_configured:false`，不保存设备令牌。当前服务器未配置 Apple 推送凭据。真实 APNs 送达需要可签名的 iPhone App 与该环境的设备令牌。

`python3 -B -m unittest -v test_private_service` 在临时数据库中核验完整/长档案检索、账号隔离、硬会话约束、撤销和并发写入、窗口失效、签名编码、模拟传输；测试不连接 Apple。
