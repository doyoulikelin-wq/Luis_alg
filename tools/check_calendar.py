"""GUIGUI_IOS=/path/to/Luis_ios/Guigui python3 -B tools/check_calendar.py

Run the iOS JS resources directly. Python supplies civil times in place of Swift.
GX birth uses independent solar terms and longitude correction. Only explicit
pillars are expected to preserve the App chart at all boundaries.
"""
from datetime import datetime, timedelta
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "server"), str(ROOT / "gx/src")]
from lab_store import civil_pillars
from luck_periods import BEIJING, timeline
from reading_context import START_YEAR, TERM_TIMES
import universal_backend as gx


def parts(at):
    return at.timetuple()[:6]


def check_table(resources):
    # The iOS repository may use type=module. Load identical bytes as CommonJS.
    with tempfile.TemporaryDirectory() as folder:
        lunar = shutil.copyfile(resources / "lunar-1.7.7.js", Path(folder) / "lunar.cjs")
        shutil.copyfile(resources / "lunar-MIT-LICENSE.txt", Path(folder) / "lunar-MIT-LICENSE.txt")
        rebuilt = subprocess.check_output(["node", ROOT / "server/build_solar_terms.js", lunar])
        almanac = subprocess.check_output(["node", ROOT / "server/build_lunar_months.js", lunar, "--almanac"])
    if rebuilt != (ROOT / "server/solar_terms.json").read_bytes():
        raise SystemExit("solar_terms.json differs from the iOS lunar resource or its SHA-256")
    if almanac != (ROOT / "server/almanac.py").read_bytes():
        raise SystemExit("almanac.py differs from the iOS lunar resource or its license")


def luck_cases():
    for zone, gender in [("Asia/Shanghai", "male"), ("America/New_York", "female")]:
        birth = datetime(2000, 1, 1, 23, tzinfo=ZoneInfo(zone))
        profile = dict(birth_timezone=zone, gender=gender, hour_known=True,
                       pillars=civil_pillars(birth), calendar="solar",
                       year=2000, month=1, day=1, hour=23, minute=0)
        first = timeline(profile, birth)["next"]
        for key in ("starts_at", "ends_before"):
            edge = datetime.fromisoformat(first[key]).astimezone(birth.tzinfo)
            for shift in (-1, 0, 1):
                now = edge + timedelta(seconds=shift)
                state = timeline(profile, now)
                yield dict(args=[parts(birth), parts(birth.astimezone(BEIJING)), parts(now),
                                 parts(now.astimezone(BEIJING)), gender, int(now.timestamp()*1000)],
                           luck=state["current"]["pillar"] if state["current"] else None,
                           nextLuck=int(datetime.fromisoformat(state["next"]["starts_at"]).timestamp()*1000))


def check_gx():
    at = "2024-02-04T16:27:00+08:00"
    pillars = civil_pillars(datetime.fromisoformat(at))
    chart = [pillars[key] for key in gx.FOUR]
    birth = dict(at=at, longitude=120, gender="male")
    native = gx.inputs(dict(schema=gx.SCHEMA, birth=birth))[0]
    direct = gx.inputs(dict(schema=gx.SCHEMA, pillars=chart))[0]
    if chart[:2] != ["癸卯", "乙丑"] or native[:2] != ["甲辰", "丙寅"] or direct != chart:
        raise SystemExit(f"Review GX 立春 contract: server={chart}, birth={native}, pillars={direct}")


# Match JavaScriptCore's global scripts without relying on Node's package mode.
COMPARE = """
const fs = require('node:fs'), vm = require('node:vm'), path = require('node:path');
const assert = require('node:assert/strict');
const context = vm.createContext({});
for (const name of ['lunar-1.7.7.js', 'guigui-calendar.js'])
    vm.runInContext(fs.readFileSync(path.join(process.argv[1], name), 'utf8'), context, {filename:name});
const {natal, calculate} = context.Guiguical;
const {charts, luck} = JSON.parse(fs.readFileSync(0, 'utf8'));
for (const [local, china, expected] of charts) {
    const actual = natal(local, china);
    for (const key of Object.keys(expected))
        assert.equal(actual[key], expected[key], key+' local='+local+' UTC+8='+china);
}
for (const item of luck) {
    const actual = calculate(...item.args);
    for (const key of ['luck', 'nextLuck'])
        assert.equal(actual[key], item[key], key+' '+JSON.stringify(item.args));
}
"""


def main():
    resources = Path(os.environ["GUIGUI_IOS"]) / "CalendarResources"
    check_table(resources)
    check_gx()
    charts = []
    for i, stamp in enumerate(TERM_TIMES):
        if 1901 <= START_YEAR + i // 12 <= 2100:
            for shift in (-1, 0, 1):
                dt = datetime.fromtimestamp(stamp + shift, BEIJING)
                chart = civil_pillars(dt)
                charts.append((parts(dt), parts(dt), {key: chart[key] for key in ("year", "month")}))
    if len(charts) != 7200:
        raise SystemExit(f"Expected 7200 term cases, got {len(charts)}")
    for zone in ("Asia/Shanghai", "America/New_York", "Asia/Kathmandu"):
        for hour in (23, 24, 25):
            edge = datetime(2024, 7, 1, tzinfo=ZoneInfo(zone)) + timedelta(hours=hour)
            for shift in (-1, 0, 1):
                local = edge + timedelta(seconds=shift)
                charts.append((parts(local), parts(local.astimezone(BEIJING)), civil_pillars(local)))
    # A local wall clock alone must not decide the solar year or month.
    lichun = TERM_TIMES[(2024 - START_YEAR) * 12 + 1]
    for zone in ("America/New_York", "Pacific/Auckland"):
        for shift in (-1, 0, 1):
            local = datetime.fromtimestamp(lichun + shift, ZoneInfo(zone))
            charts.append((parts(local), parts(local.astimezone(BEIJING)), civil_pillars(local)))
    cases = list(luck_cases())
    subprocess.run(["node", "-e", COMPARE, resources], check=True,
                   input=json.dumps(dict(charts=charts, luck=cases)).encode())
    print(f"历法通过：节气表、黄历索引与源文件摘要、交节 7200 点、子时及异地立春 {len(charts)-7200} 点、起运及换运 {len(cases)} 点、GX 立春分歧样例。")


if __name__ == "__main__":
    main()
