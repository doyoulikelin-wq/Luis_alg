"""Render the review catalogue and LLM passage lookup from their public metadata."""
from collections import Counter, defaultdict
import json
from pathlib import Path


HERE = Path(__file__).resolve().parent
OUTPUT = HERE / "INDEX.md"
KINDS = {"book": "书籍", "article": "文章", "other": "其他资料"}
BASIS = {"content_sha256": "PDF", "book_pdf_sha256": "页图"}


def render():
    metadata = (HERE / "material_works.json").read_text(encoding="utf-8")
    works = json.loads(metadata)["works"]
    links = json.loads((HERE / "classic_links.json").read_text(encoding="utf-8"))
    files = links["materials"]
    passages = defaultdict(list)
    counts, sources = Counter(), Counter()
    for row in links["entries"]:
        mid = row["material_id"]
        passages[mid].append(row)
        counts[files[mid]["work_id"]] += 1
        sources[BASIS[row["link_basis"]]] += 1
    totals = {w["id"]: sum(len(e["items"]) for e in w["editions"]) for w in works}
    lines = [
        "# 资料评注目录与 LLM 出处",
        "",
        "[作品书目](material_works.json) · [按章节回查](#按章节回查) · [索引维护说明](README.md) · [当代资料 Y1212](README.md#y1212)",
        "",
        f"共 {len(works)} 项作品、{sum(totals.values())} 件资料。点击题名查看作品编号与版本。原件和评注仅在授权环境中查看。"
        "收录范围按作品统计，版本数包含不同载体，件数按可独立评注的文件统计。新上传待归并的文件另见线上目录。",
        "",
        "路由条数统计[方法依据](../llm/classics.json)中关联到该作品的段落。点击非零数字，查看对应分册和页码。",
        "",
        "| 分类 | 题名 | 收录 | 版本数 | 件数 | 路由条数 |",
        "| --- | --- | --- | ---: | ---: | ---: |",
    ]
    for kind, label in KINDS.items():
        coverage = {"full": {"book": "有整本", "article": "有全文"}.get(kind, "完整收录"),
                    "partial": "部分收录", "unverified": "待核实"}
        for work in works:
            if work["kind"] != kind:
                continue
            wid, title = work["id"], work["title"]
            position = metadata.index('"id": ' + json.dumps(wid, ensure_ascii=False))
            line = metadata.count("\n", 0, position) + 1
            link = f"[{title}](material_works.json#L{line})"
            count = f"[{counts[wid]}](#{title})" if counts[wid] else "0"
            lines.append(f'| {label} | {link} | {coverage[work["coverage"]]} | '
                         f'{len(work["editions"])} | {totals[wid]} | {count} |')

    lines.extend([
        "",
        "## 按章节回查",
        "",
        f"[{len(links['entries'])} 条定位记录](classic_links.json)涉及 {len(counts)} 部书、{len(files)} 份 PDF。"
        f"其中 {sources['PDF']} 条按 PDF 本身的哈希匹配，{sources['页图']} 条按 PNG 页图来源卡所记的父本哈希和页码关联。"
        "同章有多条时，用段落 ID 和原句复核。页图与 PDF 的逐字对应仍需核对原件。",
        "",
        "本表只列路由书目中的方法依据。测试会话的实际引用以当轮记录为准。"
        "其他录文见[检索说明](README.md#对话使用的引文索引)，"
        "[GX《穷通宝鉴》120 格](../gx/rules/universal_source_locations.json)单独编目。",
    ])
    for work in works:
        if not counts[work["id"]]:
            continue
        lines.extend(["", f'### {work["title"]}'])
        for mid, item in files.items():
            if item["work_id"] != work["id"]:
                continue
            lines.extend(["", f'**{item["edition"]} · {item["label"]}**', "",
                          "| 章节 | PDF 页 | 原书页 | 来源 | 段落 ID |",
                          "| --- | ---: | --- | --- | --- |"])
            for row in sorted(passages[mid], key=lambda r: r["pdf_pages"]):
                pdf = "、".join(map(str, row["pdf_pages"]))
                printed = "、".join(row["printed_pages"])
                lines.append(f'| {row["chapter"]} | {pdf} | {printed} | '
                             f'{BASIS[row["link_basis"]]} | `{row["id"]}` |')
    lines.extend(["", "本目录由 [build_index.py](build_index.py) 读取[作品书目](material_works.json)"
                  "和[出处对照表](classic_links.json)生成。"])
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    OUTPUT.write_text(render(), encoding="utf-8")
