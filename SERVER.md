# 从模型测试回查资料

[模型测试台](https://8.160.185.134/guiguillm/) · [论道](https://8.160.185.134/guiguillm/#page=dao) · [资料评注](https://8.160.185.134/guiguillm/#page=materials) · [作品与卷页索引](materials/INDEX.md) · [App](https://github.com/doyoulikelin-wq/Luis_ios/tree/main/Guigui) · [服务接口和部署](server/README.md)

## 论道与普通问答

[基础论道](https://8.160.185.134/guiguillm/#page=dao&mode=basic) · [多人匹配论道](https://8.160.185.134/guiguillm/#page=dao&mode=pair)

1. 沿用测试台账号。选一张盘，或依次填甲乙两张盘。可用示例、粘贴干支、下拉选柱或用出生信息排盘。缺时留空。切换到其他命盘用「换盘新聊」，原论道保留。
2. 直接问或纠正，例如「日支本气为喜，为什么帮忙与争执还能同时出现？」。语音转写后可以改字，点发送才会入档。展开「查看本轮依据」对照时点、字位、取用与书章。纠正、补充条件、反例和经验有原话摘录时，原话与模型摘记分别展示。核对十二宫时展开「明干、藏干与出处」，比较同一个月支上不同天干的状态。研究者原话优先于机器摘记。
3. 在论道记录中继续或导出本人的会话。管理员可选「全部」按类型查看，支持单条与全部导出。导出含个人盘面及发言，仅供授权人员复核，不能提交到 Git。对话是研究素材，待复核摘记不会自动改动规则。
4. 检查普通测试和 App 时，单盘使用各自选定的资料。明确合盘时分两行给两组年、月、日、时柱。也可写「用我的八字和对方合盘」并附对方三或四柱。每个方向按接收方日主看对方日干。同一十神在两个方向上可能有不同的作用。

| 核对内容 | 运行位置与边界 |
| --- | --- |
| 论道 | [问答](server/dao_dialogue.py)读取独立的[会话](server/dao_store.py)。每轮冻结命盘、观察时间、模型和算法版本、依据、书章、原话、答复与待核摘记。出生资料只在服务端用于排盘，模型只收必要的盘面与对话。 |
| 单盘 | [GX 与 Y1212](server/dao_gx.py)对照 120 格、动作与五行组合、130 条条件、七点变权和同干撤下。[柱位](server/dao_yang.py)区分本气、其他藏干、月干和月令。合局候选与成化分读，单盘不直接判断伴侣行为。 |
| 双人 | [双向计算](server/lundao_pair.py)接独立 GX-Relations-3.0-lab 运行包，按两个方向核对相对于独处和五行轮换的变化。缺时按早晚子时分开，给出 13 或 169 种候选范围。数值只供研究，不能当作成功率。 |
| 普通问答 | [共同入口](server/dao_context.py)只送已核字位、条件相符的议题及稳定方向。日支局部方向还要核对整体两法、七点变权、在场与移除别处同干的方向。冲突读法、研究评分和他人论道记录均不进入普通回答。 |

### 2026-12-16 发布范围

部署前生产与仓库已有八个文件存在差异。对 `advisory.py` 按生产底本合入本次问答改动。保留 `server.py`、`storage.py`、`identity.py`、`island_updates.py`、`luck_periods.py`、`shape_context.py`、`shape_knowledge.py` 原版。全仓严格比对保留差异提示。核对本次发布时还需对照发布前快照和本次文件哈希。请勿用整包覆盖既有部署。独立匹配运行包和语音模型按[部署和复核](server/README.md#部署和复核)准备。

## 先看一轮测试

1. 登录测试台，在自己的会话选一轮。记录会话、轮次、当时的四柱和命盘修订号。换盘会改变后续记忆范围。测试者对提问或回答做的文字标注、评注都随该轮保存。
2. 管理员在「全部测试」导出该会话，查对应轮次的 `citations`。这里保存书名和篇章。当前网页的消息正文没有列出这一字段。没有引用的轮次就按无引用记录，不能凭相似措辞补出处。
3. 在[按章节回查](materials/INDEX.md#按章节回查)查该书、该章，打开对应作品。例子为[《子平真诠》](https://8.160.185.134/guiguillm/#page=materials&work=ziping-zhenquan)的《论印》，`H1-PRINT-OFFICIAL-P72-P73` 对应上海世界图书馆本 PDF 第 72、73 页。这个例子展示目录查法。同章多条时还要用实际引句核对原文，单凭书章无法确定段落。
4. 核对版本和页码后，在资料评注页对**该件资料**评分或写评注。待评问题是模型表达或推理时，回到测试会话标注回答。两种评注保留各自的对象，不会自动修改路由、提示词或引文。

## 从请求定位代码

| 环节 | 源码和数据 | 如何核对 |
| --- | --- | --- |
| 网页测试 | [lab.html](server/lab.html) · [lab.js](server/lab.js) · [lab_api.py](server/lab_api.py) · [lab_store.py](server/lab_store.py) | `POST /guiguillm/api/sessions/{id}/turns` → `send_turn` → `advisory.answer`。按会话、命盘修订号和已完成状态取前文。对话、标注和评论分别在 `lab_turns`、`lab_anchors`、`lab_comments`。 |
| 正式 App | [server.py](server/server.py) · [storage.py](server/storage.py) · [streaming.py](server/streaming.py) | `POST /guigui/api/v1/conversations/{id}/messages`，正式账号记忆与测试历史分开。最终 `done.message.citations` 对应客户端展开的书章。 |
| 个人命盘、时点与路由 | [advisory.py](server/advisory.py) · [reading_context.py](server/reading_context.py) · [GX](gx/) | 比较同一时区、观测有效期、四柱和样本。手填四柱可看指定流年、节气月和交节前后。个人大运需另有可复算的生辰和排运信息。调试台可在「调整」中按出生信息排盘，出生地取自 [地区表](server/Birthplace-LICENSE.txt)。比较网页 JSON 与 App 流式回复时，先核对模型收到的事实。 |
| 资料评注 | [materials.js](server/materials.js) · [material_works.py](server/material_works.py) · [materials.py](server/materials.py) | `work_id` 选作品，版本下的路径决定归档 `material_id`。评分与评论在 `lab_material_ratings`、`lab_material_comments`。上传资料单列，改路径前须处理原编号关联。 |
| 典籍依据 | [路由书目](server/classics.json) · [来源关联](materials/classic_links.json) · [检索](server/classics_search.py) | 路由 ID → 来源卡 → PDF 哈希及页码 → 阅览件 ID。对照段落库的 `id` 与 `sha`。24 条直接对应 PDF，18 条按页图来源卡指向父本。 |
| 运行环境 | [安装脚本](server/install.sh) · [systemd](server/guigui.service) · [反向代理](server/guigui.conf) · [灵动岛](server/guigui-island.timer) | 线上服务位于 `/opt/guigui`。凭据、原件、SQLite、上传、账号和测试导出由服务器保存。公开代码将一处历史注册保留名和对应测试替换为占位值，部署前保留环境原值。 |

## 当代供稿与命盘核对

在资料评注中搜索 [Y1212](materials/README.md#y1212)。这份上传件可独立预览、评分和评注。资料入库和服务代码发布分开操作。核对服务时，用相同四柱在手填模式依次选男、女和未知，查看 `revision` 和交给模型的 `chart_reading.reading_notes`。宫位相同，专条随所选性别变化，未知时 `specific` 为空。评注、原文、线上文件编号和账号均保留在授权环境。

## 2026-12-12 核对基线

| 检查对象 | 线上只读复核结果 |
| --- | --- |
| 服务与配置 | 30 个服务程序和静态文件、3 个发布工具或定位文件、3 个 systemd 单元及 1 个代理配置，共 37 个文件匹配。注册保留名按占位值比较。 |
| 资料评注 | 49 项作品，78 个稳定文件编号。16 件原始文件、62 件恢复文本。逐件核对发布清单、标题、大小、哈希和数据库，恢复文本另核正文哈希。调用线上作品详情函数，49 项作品均返回预期标题和收录状态，覆盖全部 78 件。 |
| 路由书目 | 《子平真诠》23 条、《三命通会》7 条、《滴天髓阐微》12 条，共 42 条，对应 4 份 PDF。使用每条已知原句和书章调用线上 `exact_matches`，42 条均找回原段落 ID。这是已知引句核验，开放提问的召回率需另测。 |
| 对话检索库 | 5,159 条逐项按来源重算。包括上述 42 条、GX 方法及上下文 139 条、私有工作录文 4,978 条。比对正文、哈希、篇章、适用说明与检索字段。 |
| 独立来源 | 录文包括《三命通会》4,072 条、《子平真诠》399 条、《穷通宝鉴》507 条。《穷通宝鉴》还提供 GX 条目，在[单独的来源表](gx/rules/universal_source_locations.json)查找，当前 49 项作品中未收这部书。 |

实时评注和测试数据仅在授权环境查看。这里记录的是发布目录及检索库范围。新增一条评注不会改变上述文件数。改变收录、版本、段落或方法规则时须重新核对。

## 如何复核和更新

在仓库根目录执行离线测试。已获服务器读取权限的维护者，可把第二条命令输出的 Python 程序通过 SSH 送到对应主机执行。程序只读查询，输出数量和差异位置，不发送聊天内容、不写库、不调用模型。

```sh
python3 -B verify.py
python3 -B tools/check_server.py | ssh "$GUIGUI_SSH" 'python3 -B -'
```

- 变更资料时，先核实 [原件清单](server/prepare_material_corpus.py)、[抽取位置](server/material_excerpt_index.json) 和 [归并表](server/material_works.json)。更新 [materials](materials/) 对应文件。沿用原相对路径保留编号。新上传件在归并前按独立项核对。
- 变更路由或方法依据时，在授权环境按 [说明](materials/README.md#从-llm-测试查到资料评注) 重建 `classic_links.json`，再执行 `python3 -B materials/build_index.py` 更新人读目录。原始证据、全文和私有数据库不进入 Git。
- [模块检查](tools/check_modules.py) 对照独立算法与服务的共享实现。网页会话和存储只比较离线抽取的部分，上游地址与凭据配置保留各自的接入方式。线上核对由 [check_server.py](tools/check_server.py) 完成。
- 推送到 GitHub 后，部署须单独安排。部署前后都要确认版本。若索引不符，先检查发布版本和原始来源，避免直接重建覆盖现有库。
