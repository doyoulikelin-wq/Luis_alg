# 资料从交付到阅览、从原文到引用

[按题名打开 49 项作品](INDEX.md) · [按章节和页码回查 42 条路由依据](INDEX.md#按章节回查) · [进入资料评注](https://8.160.185.134/guiguillm/#page=materials)

后端有两个不同用途的索引。「资料评注」让测试者按书、版本和章节找到文件并写评注。对话服务使用另一份段落库，按问题和命盘找可以引用的原句。给文件评五星、上传一份文章或把某书标为「有整本」，都不会自动产生可用于断盘的引文。

## Y1212

当代供稿《十神落柱与十二宫的男女分读》在[资料评注](https://8.160.185.134/guiguillm/#page=materials)中按 `Y1212` 搜索。授权用户可以预览全文和评注。此件属于单独上传的资料，原有的 49 项作品、78 件归档、42 条古籍卷页定位保持独立。仓库只保存主题、条件及定位代码。

| 文档定位 | 后端如何查找 | 需要再核对什么 |
| --- | --- | --- |
| 第二节 · 30 项 | 正财 ZC、偏财 PC、七杀 QS、正官 ZG、食神 SS、比肩 BJ。后缀 0 是通论，Y、M、D、H 分别是年、月、日、时 | 区分天干、地支本气与其余藏干。明确要求透干的条目只认指定天干 |
| 第三节 · D01 至 D10 | 日支本气对应的十神，顺序见 [DAY_HEADINGS](../server/reading_notes.py) | 口诀只给核对线索。与有条件的细论相抵时，先查细论的前提 |
| 第四节 · G01 至 G12 | 日干定起点和顺逆，年、月、日、时各查本支 | 日坐专条只看日支。G06 时柱缺解，保留宫名及缺项标记 |

[条目匹配](../server/reading_notes.py)复用服务端十神和藏干次序。通过 `chart_reading.reading_notes.source`、`check`、`specific` 与 `stages` 回查条目。性别专条属于问题线索。若缺强弱、喜忌、合化或制化证据，不能将待核条件当成命盘事实。ZC-M 坐绝、ZC-H 排除比劫的范围及 SS-D 透出位置等歧义仅保留在文档中。检索条目不直接生成古籍引文卡，也不参与 GX 打分。

## 资料评注的目录

| 层次 | 运行入口 | 处理结果 |
| --- | --- | --- |
| 核验交付原件 | [prepare_material_corpus.py](prepare_material_corpus.py) 的 `build` | 按交付清单的路径、字节数、SHA-256 从内容寻址的对象库取出 16 份可直接阅览的原文件，记录相同内容的路径别名。 |
| 从汇编中取出正文 | [material_excerpts.py](material_excerpts.py) 的 `project` | 按[定位表](material_excerpt_index.json)从文本、压缩文本或 JSON 中恢复 62 份独立阅读件。先验载体哈希，按 JSON Pointer（如有）找到字符串；每段取 Unicode 字符半开区间 `[start,end)`，按指定分隔符拼接，再验正文哈希。范围、版本和出处作为页头另写。 |
| 给文件建立稳定编号 | [materials.py](materials.py) 的 `index_archive` | 以原相对路径生成 UUIDv5。使用临时表扫描并在事务中更新书目。改题名仍保留评分与评注，消失的原件标为缺失。 |
| 按作品归并 | [material_works.py](material_works.py) 的 `list_works`、`get_work` | [书目](material_works.json)描述作品 → 版本或载体 → 章、分册或原件。后端与实际可读文件相交，支持按章名搜索和按完整性筛选；新上传的独立文件显示在「未归并」。 |
| 预览和评注 | [material_preview.py](material_preview.py) 的 `describe`，`materials.rate_material`、`add_comment` | 按格式分页、读文本或生成 PDF 页图。每位测试者对同一原件保留一个 1–5 星评分，可写多条带时间的评论。上传按块写入并计算哈希，单件上限 3 GiB。 |

2026-12-12 对照的目录有 78 条原件或阅读件，归为 12 部书、32 篇文章和 5 份其他资料。作品级与条目级各有 `full / partial / unverified`。例如《三命通会》两份分册合齐十二卷，作品为整本，每份扫描分别是部分收录。元数据可独立检查。重建实际阅读件需要在交付方的环境中提供原始对象库和清单。

## 从 LLM 测试查到资料评注

[路由书目](../llm/classics.json)的 42 条方法依据通过[出处与阅览件对照表](classic_links.json)关联到 3 部书、4 份 PDF。登录测试台后，在下列作品中按分册和 PDF 页码查看。每条索引保留了原书印刷页码，便于在扫描件中核对。

| 作品 | 资料评注的作品 ID | PDF 哈希直接匹配 | 页图来源卡指向该 PDF |
| --- | --- | ---: | ---: |
| 子平真诠 · 上海世界图书馆发行本 | `ziping-zhenquan` | 21 | 2 |
| 三命通会 · 上海文明书局第一册 94145 | `sanming-tonghui` | 1 | 0 |
| 三命通会 · 上海文明书局第二册 42998 | `sanming-tonghui` | 0 | 6 |
| 滴天髓阐微 · 1947 年影印本 | `ditiansui-chanwei` | 2 | 10 |

1. 在对照表的 `entries` 中查段落 ID。例如 `H1-PRINT-OFFICIAL-P72-P73` 对应《子平真诠·论印》PDF 第 72、73 页。测试记录若只有书名、篇章，同章可能有多条，需核对原句才能确定具体段落。
2. 用 `material_id` 查表内的 `materials`，取得作品 ID、版本、分册和相对路径。测试台入口为 `/guiguillm/#page=materials&work=ziping-zhenquan`，替换最后的作品 ID 可切换作品。资料评分和评注按 `material_id` 关联，测试问答的标注和评注按会话与轮次关联。
3. 在授权环境中用 `id`、`quote_sha256` 对照段落库 `passages.id`、`passages.sha`。文件关联只说明去哪里核查。42 条覆盖方法路由书目，其他录文及 [GX《穷通宝鉴》120 格](../gx/rules/universal_source_locations.json)另有来源定位。

[生成脚本](build_classic_links.py)先核对方法依据、引文哈希及路由书目，再用交付 PDF 的 SHA-256 找到原件路径和稳定编号。`link_basis=content_sha256` 的 24 条直接使用 PDF 内容哈希。另 18 条的 `source_sha256` 属于 PNG 页图，`link_basis=book_pdf_sha256` 使用来源卡记载的父本哈希并检查页码。后者保留了来源卡的证据范围，未重新从 PDF 渲染比对页图。找不到对应文件或页码冲突时，脚本停止生成。

持有私有 GX 证据包的维护者可在仓库根目录只读复核。更新来源后去掉 `--check` 重建对照表。私有证据包及原文留在仓库外。

```sh
python3 -B materials/build_classic_links.py --seed "${GX_PRIVATE_BUILD:?}/evidence_seed.json" --check
```

作品书目或对照表更新后，运行 `python3 -B materials/build_index.py` 重新生成 [INDEX.md](INDEX.md)。离线测试会逐字对照生成结果。提交时将变更记入根 README。

## 对话使用的引文索引

1. **建库。** [classics_search.py](classics_search.py) 的 `build_database` 从 GX 方法证据、120 格绑定证据和可选的经校验录文，写出 SQLite 的 `passages` 表。索引保留 `id, book, chapter, quote, scope, source_kind, sha, heading, lookup`。GX 条目须具备可展示的书名和篇目、允许的证据类别和核验状态，且引文 SHA-256 与原字符串一致。私有校读本另按来源清单复核哈希并保留连续原行。
2. **召回。** `retrieve` 规范化繁简、题名与术语，按书名、篇名、日干月支和提问中的对照范围筛选。用 SQLite 对题名与正文做子串召回，以命中位置、词长和候选内的稀有度排序。每词的稀有度为 `log(1 + 候选数 / 命中该词的候选数)`。标题、开头、月份及规则指定来源有独立加分。跨书或跨月份的问题先保留各组代表结果，再对重复片段和同章数量作限制。默认最多返回 5 条。
3. **核准引用。** `exact_matches` 查模型拟引用的整段话，在允许的原文中匹配，并映回原字符、标点、书名与章节。检索走规范化文本，输出取原字符串。具体喜用断语能得到哪一级支持，还取决于 [GX 的证据绑定](../gx/)。
4. **资料与回复衔接。** 对话侧依照路由、证据用途和本轮实际取得的段落选择引用，详见 [LLM 实现](../llm/)。本库的文件评分、文章全文状态和聊天采用哪条引文分别有自己的数据字段。

## 离线核验

在仓库根目录运行，使用 Python 3.11+、SQLite JSON 函数和支持 POSIX 文件操作的系统。

```sh
python3 -B -m unittest discover -s materials -v
```

测试检查真实目录的 49 项作品与 78 条唯一文件映射，核对 2,677 段定位记录，并用合成文字演示「建库 → 搜索 → 核对原句」。它也覆盖哈希错误的拒收、目录重建、上传重试、评分和共享评注。文件预览的 PDF 页图在部署环境另需 Poppler。独立复现包使用 [material_storage.py](material_storage.py) 提供 SQLite 连接、时间和错误类型；生产的账号与鉴权由宿主服务提供。
