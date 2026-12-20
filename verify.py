"""Run all four modules in separate processes, then check their shared chart contract."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parent


def main():
    node = shutil.which("node")
    if node is None:
        raise SystemExit("Node.js is required to verify the shape engine.")
    python = [sys.executable, "-B"]
    suites = [
        ("服务与独立模块对齐", python + ["tools/check_modules.py"]),
        ("服务器和测试台", python + ["-m", "unittest", "discover", "-s", "server", "-q"]),
        ("资料目录和引文检索", python + ["-m", "unittest", "discover", "-s", "materials", "-q"]),
        ("喜用匹配", python + ["-m", "unittest", "discover", "-s", "gx/tests", "-q"]),
        ("模型路由与对话", python + ["llm/test_pipeline.py"]),
        ("形状上下文", python + ["shape/test_context.py"]),
        ("形状数值引擎", [node, "shape/test_shape.cjs"]),
        ("清浊跨端复算", [node, "shape/test_ripple.cjs"]),
    ]
    if os.environ.get("GUIGUI_IOS"):
        suites.append(("历法跨端复算", python + ["tools/check_calendar.py"]))
    else:
        print("单仓模式，跳过 App 资源比对。设置 GUIGUI_IOS 指向 Luis_ios/Guigui 可启用。")
    for label, command in suites:
        print(label, flush=True)
        subprocess.run(command, cwd=ROOT, check=True)
    raw = subprocess.check_output(python + ["examples/chart_to_reply.py"], cwd=ROOT)
    chart = json.loads(raw)
    checks = [
        chart["sample"]["pillars"]["day"] == "己酉",
        chart["leading_actions"] == [{"rank": 1, "delta_J": "0.121311162048574", "name": "明辛"}],
        chart["leading_directions"] == [{"rank": 1, "V": "0.134394777308853", "elements": ["金", "水"], "pure": True}],
        chart["citations"] == [],
    ]
    if not all(checks):
        raise SystemExit("The chart-to-chat result differs from the verified synthetic example.")
    print("服务、四模块与跨模块合成示例均通过。")


if __name__ == "__main__":
    main()
