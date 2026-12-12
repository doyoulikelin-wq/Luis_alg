"""UB-EFFECTS-2.1、civil-solar-yun-2.1 与 GX-120-TOPK-V2 的标准库实现。"""
import math
from datetime import date, datetime, timedelta, timezone
from fractions import Fraction as F
from functools import lru_cache
from itertools import combinations

# ==============================================================================
# 第一部分：基础常量、张量表与 120 格《穷通宝鉴》尊佐用神全表
# ==============================================================================

STEMS = "甲乙丙丁戊己庚辛壬癸"
BRANCHES = "子丑寅卯辰巳午未申酉戌亥"
ELEMENTS = "木火土金水"
JIAZI_60 = tuple(STEMS[i % 10] + BRANCHES[i % 12] for i in range(60))

# 九柱宫位权重 w_p: (0生年, 1生月, 2生日, 3生时, 4大运, 5流年, 6流月, 7流日, 8流时)
POSITION_WEIGHTS = (
    F(3, 4), F(1, 1), F(1, 1), F(3, 4),
    F(1, 1), F(7, 8), F(3, 4), F(5, 8), F(1, 2),
)

# 十二月令五行旺相休囚死基准表 S_month(z, e): 顺序 (木, 火, 土, 金, 水)
SEASON_BY_BRANCH = {
    "寅": (F(3, 2), F(5, 4), F(1, 2), F(3, 4), F(1, 1)),
    "卯": (F(3, 2), F(5, 4), F(1, 2), F(3, 4), F(1, 1)),
    "巳": (F(1, 1), F(3, 2), F(5, 4), F(1, 2), F(3, 4)),
    "午": (F(1, 1), F(3, 2), F(5, 4), F(1, 2), F(3, 4)),
    "申": (F(1, 2), F(3, 4), F(1, 1), F(3, 2), F(5, 4)),
    "酉": (F(1, 2), F(3, 4), F(1, 1), F(3, 2), F(5, 4)),
    "亥": (F(5, 4), F(1, 2), F(3, 4), F(1, 1), F(3, 2)),
    "子": (F(5, 4), F(1, 2), F(3, 4), F(1, 1), F(3, 2)),
    "辰": (F(3, 4), F(1, 1), F(3, 2), F(5, 4), F(1, 2)),
    "未": (F(3, 4), F(1, 1), F(3, 2), F(5, 4), F(1, 2)),
    "戌": (F(3, 4), F(1, 1), F(3, 2), F(5, 4), F(1, 2)),
    "丑": (F(3, 4), F(1, 1), F(3, 2), F(5, 4), F(1, 2)),
}

# 十二月令气候寒暖底数 Theta_month(z) (温度点)
CLIMATE_BY_BRANCH = {
    "子": F(-3, 2), "丑": F(-5, 4), "亥": F(-5, 4),
    "寅": F(-1, 4), "卯": F(1, 4),  "辰": F(1, 4),
    "巳": F(5, 4),  "午": F(3, 2),  "未": F(5, 4),
    "申": F(1, 4),  "酉": F(-1, 4), "戌": F(1, 2),
}

# 十干寒暖贡献系数 gamma_s: 甲+1/5, 乙0, 丙+1, 丁+1/2, 戊0, 己0, 庚-1/5, 辛-1/5, 壬-3/5, 癸-1/2
STEM_THERMAL_WEIGHTS = (
    F(1, 5), F(0, 1), F(1, 1), F(1, 2), F(0, 1),
    F(0, 1), F(-1, 5), F(-1, 5), F(-3, 5), F(-1, 2),
)

# 十二地支藏干份额表 (独气 1; 双气 7/12, 5/12; 三气 7/15, 1/3, 1/5)
HIDDEN_SHARES = {
    "子": (("癸", F(1, 1)),),
    "丑": (("己", F(7, 15)), ("癸", F(1, 3)), ("辛", F(1, 5))),
    "寅": (("甲", F(7, 15)), ("丙", F(1, 3)), ("戊", F(1, 5))),
    "卯": (("乙", F(1, 1)),),
    "辰": (("戊", F(7, 15)), ("乙", F(1, 3)), ("癸", F(1, 5))),
    "巳": (("丙", F(7, 15)), ("庚", F(1, 3)), ("戊", F(1, 5))),
    "午": (("丁", F(7, 12)), ("己", F(5, 12))),
    "未": (("己", F(7, 15)), ("丁", F(1, 3)), ("乙", F(1, 5))),
    "申": (("庚", F(7, 15)), ("壬", F(1, 3)), ("戊", F(1, 5))),
    "酉": (("辛", F(1, 1)),),
    "戌": (("戊", F(7, 15)), ("辛", F(1, 3)), ("丁", F(1, 5))),
    "亥": (("壬", F(7, 12)), ("甲", F(5, 12))),
}

# 12 x 10 藏干线性投影矩阵 H_hid
HIDDEN_MATRIX = tuple(
    tuple(dict(HIDDEN_SHARES[z]).get(s, F(0)) for s in STEMS)
    for z in BRANCHES
)

BRANCH_MAIN_ELEMENT = {
    "寅": 0, "卯": 0, "巳": 1, "午": 1,
    "辰": 2, "戌": 2, "丑": 2, "未": 2,
    "申": 3, "酉": 3, "亥": 4, "子": 4,
}

# 干支关系配对表 (修复二元寅申/丑未冲刑重计：寅申、丑未单见只计六冲，三支齐聚时计三刑超边)
SIX_CLASH = frozenset(frozenset(p) for p in ("子午", "丑未", "寅申", "卯酉", "辰戌", "巳亥"))
SIX_COMB = {
    frozenset("子丑"): 2, frozenset("寅亥"): 0, frozenset("卯戌"): 1,
    frozenset("辰酉"): 3, frozenset("巳申"): 4, frozenset("午未"): 1,
}
PUNISH_PAIRS = frozenset(frozenset(p) for p in ("子卯", "寅巳", "巳申", "丑戌", "戌未"))
THREE_PUNISH = frozenset(frozenset(t) for t in ("寅巳申", "丑戌未"))
SELF_PUNISH = frozenset("辰午酉亥")
SIX_HARM = frozenset(frozenset(p) for p in ("子未", "丑午", "寅巳", "卯辰", "申亥", "酉戌"))
SIX_BREAK = frozenset(frozenset(p) for p in ("子酉", "午卯", "辰丑", "戌未"))

# 三合四局与三会四方: {三支集合: (化神五行序号, 无透干见证时默认归入天干序号)}
THREE_HARMONY = {
    frozenset("亥卯未"): (0, 1),  # 木局 -> 乙(1)
    frozenset("寅午戌"): (1, 3),  # 火局 -> 丁(3)
    frozenset("巳酉丑"): (3, 7),  # 金局 -> 辛(7)
    frozenset("申子辰"): (4, 9),  # 水局 -> 癸(9)
}

THREE_MEETING = {
    frozenset("寅卯辰"): (0, 0),  # 东方木 -> 甲(0)
    frozenset("巳午未"): (1, 2),  # 南方火 -> 丙(2)
    frozenset("申酉戌"): (3, 6),  # 西方金 -> 庚(6)
    frozenset("亥子丑"): (4, 8),  # 北方水 -> 壬(8)
}

BASE_RATES = {
    "stem_comb": F(1, 3),
    "clash": F(1, 2),
    "branch_comb": F(1, 3),
    "punish": F(1, 4),
    "three_punish": F(1, 4),
    "self_punish": F(1, 4),
    "harm": F(1, 6),
    "break": F(1, 6),
    "three_harmony": F(1, 4),
    "three_meeting": F(1, 4),
}

# 32 标准单动作目录 (0..19 为 20 天干动作, 20..31 为 12 地支实支动作)
ACTION_CATALOG_32 = tuple(
    [
        {
            "id": a,
            "name": ("明" if a % 2 == 0 else "藏") + STEMS[a // 2],
            "kind": "visible_stem" if a % 2 == 0 else "hidden_qi",
            "symbol": STEMS[a // 2],
            "element": (a // 2) // 2,
        }
        for a in range(20)
    ]
    + [
        {
            "id": 20 + z_i,
            "name": "支" + z_c,
            "kind": "branch",
            "symbol": z_c,
            "element": BRANCH_MAIN_ELEMENT[z_c],
        }
        for z_i, z_c in enumerate(BRANCHES)
    ]
)

# 120 格《穷通宝鉴》尊佐用神总表: QIONGTONG_120[日干][生月支] = (尊神 s1, 佐神 s2)
QIONGTONG_120 = {
    "甲": {
        "寅": ("丙", "癸"), "卯": ("庚", "丁"), "辰": ("庚", "丁"),
        "巳": ("癸", "庚"), "午": ("癸", "庚"), "未": ("癸", "庚"),
        "申": ("丁", "庚"), "酉": ("丁", "庚"), "戌": ("癸", "丁"),
        "亥": ("庚", "丁"), "子": ("丁", "庚"), "丑": ("丁", "庚"),
    },
    "乙": {
        "寅": ("丙", "癸"), "卯": ("丙", "癸"), "辰": ("丙", "癸"),
        "巳": ("癸", "辛"), "午": ("癸", "辛"), "未": ("癸", "甲"),
        "申": ("丙", "癸"), "酉": ("丙", "癸"), "戌": ("癸", "甲"),
        "亥": ("丙", "戊"), "子": ("丙", "戊"), "丑": ("丙", "甲"),
    },
    "丙": {
        "寅": ("壬", "庚"), "卯": ("壬", "庚"), "辰": ("壬", "甲"),
        "巳": ("壬", "庚"), "午": ("壬", "庚"), "未": ("壬", "庚"),
        "申": ("壬", "甲"), "酉": ("壬", "甲"), "戌": ("甲", "壬"),
        "亥": ("甲", "戊"), "子": ("甲", "戊"), "丑": ("甲", "壬"),
    },
    "丁": {
        "寅": ("庚", "甲"), "卯": ("庚", "甲"), "辰": ("甲", "庚"),
        "巳": ("甲", "庚"), "午": ("壬", "甲"), "未": ("甲", "壬"),
        "申": ("甲", "庚"), "酉": ("甲", "庚"), "戌": ("甲", "庚"),
        "亥": ("甲", "庚"), "子": ("甲", "庚"), "丑": ("甲", "庚"),
    },
    "戊": {
        "寅": ("丙", "癸"), "卯": ("丙", "癸"), "辰": ("甲", "丙"),
        "巳": ("甲", "癸"), "午": ("壬", "甲"), "未": ("癸", "甲"),
        "申": ("丙", "甲"), "酉": ("丙", "癸"), "戌": ("甲", "癸"),
        "亥": ("丙", "甲"), "子": ("丙", "甲"), "丑": ("丙", "甲"),
    },
    "己": {
        "寅": ("丙", "庚"), "卯": ("丙", "癸"), "辰": ("丙", "甲"),
        "巳": ("癸", "辛"), "午": ("癸", "辛"), "未": ("癸", "辛"),
        "申": ("丙", "癸"), "酉": ("丙", "癸"), "戌": ("甲", "癸"),
        "亥": ("丙", "甲"), "子": ("丙", "戊"), "丑": ("丙", "甲"),
    },
    "庚": {
        "寅": ("丙", "甲"), "卯": ("丁", "甲"), "辰": ("甲", "丁"),
        "巳": ("壬", "戊"), "午": ("壬", "庚"), "未": ("壬", "甲"),
        "申": ("丁", "甲"), "酉": ("丁", "甲"), "戌": ("甲", "壬"),
        "亥": ("丁", "丙"), "子": ("丁", "甲"), "丑": ("丙", "甲"),
    },
    "辛": {
        "寅": ("己", "壬"), "卯": ("壬", "甲"), "辰": ("壬", "甲"),
        "巳": ("壬", "庚"), "午": ("壬", "己"), "未": ("壬", "庚"),
        "申": ("壬", "甲"), "酉": ("壬", "甲"), "戌": ("壬", "甲"),
        "亥": ("丙", "壬"), "子": ("丙", "壬"), "丑": ("丙", "壬"),
    },
    "壬": {
        "寅": ("庚", "丙"), "卯": ("庚", "戊"), "辰": ("甲", "庚"),
        "巳": ("壬", "辛"), "午": ("庚", "癸"), "未": ("辛", "甲"),
        "申": ("戊", "丁"), "酉": ("甲", "庚"), "戌": ("甲", "丙"),
        "亥": ("戊", "丙"), "子": ("戊", "丙"), "丑": ("丙", "甲"),
    },
    "癸": {
        "寅": ("辛", "丙"), "卯": ("庚", "辛"), "辰": ("丙", "辛"),
        "巳": ("辛", "壬"), "午": ("庚", "壬"), "未": ("庚", "辛"),
        "申": ("丁", "甲"), "酉": ("辛", "丙"), "戌": ("辛", "甲"),
        "亥": ("丙", "庚"), "子": ("丙", "辛"), "丑": ("丙", "辛"),
    },
}

REGIME_WEIGHTS_BY_MONTH = {
    "亥": (F(9, 20), F(3, 20), F(4, 20), F(2, 20), F(2, 20)),
    "子": (F(9, 20), F(3, 20), F(4, 20), F(2, 20), F(2, 20)),
    "丑": (F(9, 20), F(3, 20), F(4, 20), F(2, 20), F(2, 20)),
    "巳": (F(9, 20), F(3, 20), F(4, 20), F(2, 20), F(2, 20)),
    "午": (F(9, 20), F(3, 20), F(4, 20), F(2, 20), F(2, 20)),
    "未": (F(9, 20), F(3, 20), F(4, 20), F(2, 20), F(2, 20)),
    "寅": (F(7, 20), F(3, 20), F(3, 20), F(5, 20), F(2, 20)),
    "申": (F(7, 20), F(3, 20), F(3, 20), F(5, 20), F(2, 20)),
    "戌": (F(7, 20), F(3, 20), F(3, 20), F(5, 20), F(2, 20)),
    "卯": (F(5, 20), F(3, 20), F(1, 20), F(9, 20), F(2, 20)),
    "辰": (F(5, 20), F(3, 20), F(1, 20), F(9, 20), F(2, 20)),
    "酉": (F(5, 20), F(3, 20), F(1, 20), F(9, 20), F(2, 20)),
}

LUCK_SCALE_RATIO = F(146097, 1200)
GREGORIAN_YEAR_SECONDS = F(31556952, 1)
JIE_SOLAR_LONGITUDES = (315, 345, 15, 45, 75, 105, 135, 165, 195, 225, 255, 285)


# ==============================================================================
# 第二部分：VSOP87 高精度天文视黄经定气历法、纯整数微秒太阳时与连续起运
# ==============================================================================

# VSOP87D 地球日心黄经周期级数 (Meeus Table 32.A, 振幅单位 10^-8 rad, 交节精度 10~35 秒)
_VSOP_L0 = (
    (175347046, 0.0, 0.0), (3341656, 4.6692568, 6283.0758500), (34894, 4.62610, 12566.15170),
    (3497, 2.7441, 5753.3849), (3418, 2.8289, 3.5231), (3136, 3.6277, 77713.7715),
    (2676, 4.4181, 7860.4194), (2343, 6.1352, 3930.2097), (1324, 0.7425, 11506.7698),
    (1273, 2.0371, 529.6910), (1199, 1.1096, 1577.3435), (990, 5.233, 5884.927),
    (902, 2.045, 26.298), (857, 3.508, 398.149), (780, 1.179, 5223.694),
    (753, 2.533, 5507.553), (505, 4.583, 18849.228), (492, 4.205, 775.523),
    (357, 2.920, 0.067), (317, 5.849, 11790.629),
)
_VSOP_L1 = (
    (628331966747, 0.0, 0.0), (206059, 2.678235, 6283.075850), (4303, 2.6351, 12566.1517),
    (425, 1.590, 3.523), (119, 5.796, 26.298), (109, 2.966, 1577.344),
)
_VSOP_L2 = (
    (52919, 0.0, 0.0), (8720, 1.0721, 6283.0758), (309, 0.867, 12566.152),
)


def solar_apparent_longitude_deg(ts_utc):
    """VSOP87D 太阳视黄经计算 (含 IAU 章动与光行差修正，交节时刻精度优于 40 秒)。"""
    jd_ut = ts_utc / 86400.0 + 2440587.5
    t_ut = (jd_ut - 2451545.0) / 36525.0
    delta_t_sec = 63.83 + 57.0 * t_ut + 25.0 * t_ut * t_ut
    jd_tt = jd_ut + delta_t_sec / 86400.0
    tau = (jd_tt - 2451545.0) / 365250.0
    s0 = sum(a * math.cos(b + c * tau) for a, b, c in _VSOP_L0)
    s1 = sum(a * math.cos(b + c * tau) for a, b, c in _VSOP_L1)
    s2 = sum(a * math.cos(b + c * tau) for a, b, c in _VSOP_L2)
    l_earth_rad = (s0 + s1 * tau + s2 * tau * tau) * 1e-8
    sun_true_deg = (math.degrees(l_earth_rad) + 180.0 - 0.000025) % 360.0
    t_cent = tau * 10.0
    omega = math.radians(125.04452 - 1934.136261 * t_cent)
    l_mean = math.radians(280.4665 + 36000.7698 * t_cent)
    d_psi_deg = (-17.20 * math.sin(omega) - 1.32 * math.sin(2.0 * l_mean)) / 3600.0
    aberr_deg = -20.4898 / 3600.0
    return (sun_true_deg + d_psi_deg + aberr_deg) % 360.0


@lru_cache(maxsize=512)
def find_jie_utc_timestamp(greg_year, target_deg):
    """求解截断 VSOP87D 模型的交节时刻，按规范取 UTC 整秒。"""
    approx_days = ((target_deg - 280.0) % 360.0) * 365.2422 / 360.0
    # 相邻节可能在 datetime 年界之外，使用延拓的公历序日。
    last_year = greg_year - 1
    days_before_year = 365 * last_year + last_year // 4 - last_year // 100 + last_year // 400
    jan1_days_since_epoch = days_before_year + 1 - date(1970, 1, 1).toordinal()
    ts = (jan1_days_since_epoch + approx_days) * 86400.0
    for _ in range(15):
        cur = solar_apparent_longitude_deg(ts)
        diff = (target_deg - cur + 180.0) % 360.0 - 180.0
        if abs(diff) < 1e-8:
            break
        ts += (diff / 360.0) * 31556925.2
    return int(round(ts))


def _exact_rational(val, name):
    if isinstance(val, bool) or not isinstance(val, (int, str, F)):
        raise ValueError(f"{name} 须为 int, str 或 Fraction (拒绝 float/bool)")
    try:
        return F(val)
    except (ValueError, ZeroDivisionError) as exc:
        raise ValueError(f"{name} 须为有效有理数") from exc


def true_solar_time(civil_dt, longitude_deg, tz_meridian_deg=F(120)):
    """默认开启纯有理数微秒级经度地方平太阳时修正，消除 float 边界舍入。"""
    lon_f = _exact_rational(longitude_deg, "longitude_deg")
    tz_f = _exact_rational(tz_meridian_deg, "tz_meridian_deg")
    if not (F(-180) <= lon_f <= F(180)):
        raise ValueError("地理经度须在 [-180, 180] 度内")
    offset_us = int(round(F(240_000_000) * (lon_f - tz_f)))
    return civil_dt + timedelta(microseconds=offset_us)


def four_pillars_at_instant(civil_dt, longitude_deg, tz_meridian_deg=F(120), zi_mode="split-zi"):
    """由公历带时区时刻与地理经度计算四柱 (年, 月, 日, 时) 及前后节时间戳。"""
    if (not isinstance(civil_dt, datetime) or civil_dt.utcoffset() is None
            or zi_mode not in ("split-zi", "zi23")):
        raise ValueError("civil_dt 须含时区且 zi_mode 须为 'split-zi' 或 'zi23'")
    # 天文模型只将节气时刻取整。出生、观察和起运保留微秒以作左闭右开比较。
    delta = civil_dt - datetime(1970, 1, 1, tzinfo=timezone.utc)
    ts_utc = delta.days * 86400 + delta.seconds + F(delta.microseconds, 1000000)
    ref_year = civil_dt.year

    jie_events = []
    for y in (ref_year - 1, ref_year, ref_year + 1):
        for m_idx, deg in enumerate(JIE_SOLAR_LONGITUDES):
            jie_events.append((find_jie_utc_timestamp(y, deg), y, m_idx))
    jie_events.sort(key=lambda x: x[0])

    pos = 0
    for idx, (t_j, _, _) in enumerate(jie_events):
        if t_j <= ts_utc:
            pos = idx
        else:
            break
    prev_jie_ts, term_year, m_num = jie_events[pos]
    next_jie_ts = jie_events[pos + 1][0]

    # 十二节皆远离公历跨年；小寒属于前一个立春年。
    lichun_year = term_year - (m_num == 11)

    year_idx = (lichun_year - 4) % 60
    g_year = year_idx % 10
    month_gz = STEMS[(2 * (g_year % 5) + 2 + m_num) % 10] + BRANCHES[(m_num + 2) % 12]

    solar_dt = true_solar_time(civil_dt, longitude_deg, tz_meridian_deg)
    day_diff = (solar_dt.date() - datetime(2000, 1, 1).date()).days
    h = solar_dt.hour
    late_zi = 1 if h >= 23 else 0
    if zi_mode == "split-zi":
        day_idx = (54 + day_diff) % 60
        rat_day_stem = (day_idx + late_zi) % 5
    else:
        day_idx = (54 + day_diff + late_zi) % 60
        rat_day_stem = day_idx % 5
    hour_branch = ((h + 1) // 2) % 12
    hour_stem = (2 * rat_day_stem + hour_branch) % 10
    pillars_4 = (JIAZI_60[year_idx], month_gz, JIAZI_60[day_idx], STEMS[hour_stem] + BRANCHES[hour_branch])
    return pillars_4, ts_utc, prev_jie_ts, next_jie_ts


def luck_start_timestamp(birth_utc_ts, term_utc_ts):
    """连续非负严格单调起运时间戳 (包含交节整秒 delta=0 即刻交运边界)。"""
    delta_sec = abs(F(birth_utc_ts) - F(term_utc_ts))
    return F(birth_utc_ts) + LUCK_SCALE_RATIO * delta_sec


def nine_pillars_from_datetimes(
    birth_dt,
    birth_longitude,
    gender,
    obs_dt=None,
    obs_longitude=None,
    tz_meridian_deg=F(120),
    zi_mode="split-zi",
    *,
    obs_tz_meridian_deg=None,
):
    if gender not in ("male", "female"):
        raise ValueError("gender 须为 'male' 或 'female'")
    natal_4, b_ts, prev_jie, next_jie = four_pillars_at_instant(birth_dt, birth_longitude, tz_meridian_deg, zi_mode)
    if obs_dt is None:
        return list(natal_4)
    year_yang = (STEMS.index(natal_4[0][0]) % 2 == 0)
    forward = (gender == "male" and year_yang) or (gender == "female" and not year_yang)
    direction = 1 if forward else -1
    target_jie = next_jie if forward and b_ts != prev_jie else prev_jie
    t_luck_1 = luck_start_timestamp(b_ts, target_jie)
    obs_lon = birth_longitude if obs_longitude is None else obs_longitude
    obs_meridian = tz_meridian_deg if obs_tz_meridian_deg is None else obs_tz_meridian_deg
    flow_4, o_ts, _, _ = four_pillars_at_instant(obs_dt, obs_lon, obs_meridian, zi_mode)
    if F(o_ts) < F(b_ts):
        raise ValueError("观察时刻早于出生时刻")
    if F(o_ts) < t_luck_1:
        luck_gz = None
    else:
        step_i = min(int((F(o_ts) - t_luck_1) // (10 * GREGORIAN_YEAR_SECONDS)) + 1, 13)
        luck_gz = JIAZI_60[(JIAZI_60.index(natal_4[1]) + direction * step_i) % 60]
    return [*natal_4, luck_gz, *flow_4]


# ==============================================================================
# 第三部分：历法相容性门禁、210 维编码向量 X 与张量投影算子
# ==============================================================================

def _check_ym_dh_pair(year_gz, month_gz, day_gz, hour_gz, label):
    """校验年月五虎遁相容性与日时五鼠遁相容性 (兼容早子时与 split-zi 晚子时)。"""
    gy = STEMS.index(year_gz[0])
    gm, zm = STEMS.index(month_gz[0]), BRANCHES.index(month_gz[1])
    expected_gm = (2 * (gy % 5) + 2 + ((zm - 2) % 12)) % 10
    if gm != expected_gm:
        raise ValueError(f"{label}年月柱违反五虎遁定律: {year_gz}年不可能出现{month_gz}月")

    gd = STEMS.index(day_gz[0])
    gh, zh = STEMS.index(hour_gz[0]), BRANCHES.index(hour_gz[1])
    early_gh = (2 * (gd % 5) + zh) % 10
    late_zi_gh = (2 * ((gd + 1) % 5) + 0) % 10 if zh == 0 else early_gh
    if gh not in (early_gh, late_zi_gh):
        raise ValueError(f"{label}日时柱违反五鼠遁定律: {day_gz}日不可能出现{hour_gz}时")


def validate_and_normalize_pillars(pillars):
    """严格校验柱位拓扑完整性、六十甲子合法性及五虎遁/五鼠遁相容性，返回 (stage, padded_9)。"""
    if not isinstance(pillars, (list, tuple)) or len(pillars) not in (4, 9):
        raise ValueError("pillars 长度必须为 4 (本命) 或 9 (本命+五层流盘)")
    padded = list(pillars) + [None] * (9 - len(pillars))
    for p, gz in enumerate(padded):
        if gz is not None and (not isinstance(gz, str) or gz not in JIAZI_60):
            raise ValueError(f"槽位 p={p} 含非法六十甲子: {gz!r}")

    if any(padded[p] is None for p in range(4)):
        raise ValueError("本命四柱 (p=0..3) 均不可为空")
    _check_ym_dh_pair(padded[0], padded[1], padded[2], padded[3], "本命")

    flow_present = [padded[p] is not None for p in range(5, 9)]
    if not any(flow_present):
        if padded[4] is not None:
            raise ValueError("仅本命模式下大运槽位 p=4 必须为空")
        stage = 0
    elif all(flow_present):
        _check_ym_dh_pair(padded[5], padded[6], padded[7], padded[8], "流盘")
        stage = 1 if padded[4] is None else 2
    else:
        raise ValueError("流年、流月、流日、流时 (p=5..8) 必须同时提供或同时为空")
    return stage, padded


def encode_vector_210(pillars):
    """校验并将四柱或九柱编码为可逆 210 维 0/1 向量 X。"""
    stage, padded = validate_and_normalize_pillars(pillars)
    vec = [0] * 210
    vec[stage] = 1
    for p, gz in enumerate(padded):
        if gz is None:
            continue
        b = 3 + 23 * p
        vec[b] = 1
        vec[b + 1 + STEMS.index(gz[0])] = 1
        vec[b + 11 + BRANCHES.index(gz[1])] = 1
    return vec


def decode_and_project_x(vec):
    """解码 210 维向量 X 并经矩阵乘法 G_hid = Z_br @ H_hid 输出结构化张量。"""
    if (not isinstance(vec, (list, tuple)) or len(vec) != 210
            or any(type(x) is not int or x not in (0, 1) for x in vec)
            or sum(vec[:3]) != 1):
        raise ValueError("非法 210 维二进制编码向量")
    stage = vec[:3].index(1)
    e_pos, g_vis, z_br, g_hid, pillars = [], [], [], [], []
    for p in range(9):
        block = vec[3 + 23 * p : 3 + 23 * (p + 1)]
        present = block[0]
        if present:
            if sum(block[1:11]) != 1 or sum(block[11:23]) != 1:
                raise ValueError(f"槽位 p={p} 干支独热位损坏")
        elif any(block):
            raise ValueError(f"缺席槽位 p={p} 含有非零脏位")
        e_pos.append(present)
        vis_row = [F(x) for x in block[1:11]]
        br_row = [F(x) for x in block[11:23]]
        g_vis.append(vis_row)
        z_br.append(br_row)
        # 单位独热行 × 藏干矩阵等于选择一整行，空柱等于零行。
        g_hid.append(list(HIDDEN_MATRIX[block[11:23].index(1)]) if present else [F(0)] * 10)
        pillars.append(STEMS[block[1:11].index(1)] + BRANCHES[block[11:23].index(1)] if present else None)
    actual_stage, _ = validate_and_normalize_pillars(pillars)
    if stage != actual_stage:
        raise ValueError("阶段独热位与实际非空槽位不相容")
    return stage, pillars, e_pos, g_vis, z_br, g_hid


# ==============================================================================
# 第四部分：全域统一动力学算核 (UB-EFFECTS-2.1) 与 120 格五维有理效用 (GX-120-TOPK-V2)
# ==============================================================================

def distance_factor(p, q):
    """宫位间距离衰减因子 delta(p, q)。"""
    if p > q:
        p, q = q, p
    if q >= 9:
        return F(1, 2)
    if p < 4 and q < 4:
        return F(1, q - p)
    if p >= 4 and q >= 4:
        return F(3, 4) if (q - p) == 1 else F(1, 2)
    return F(1, 2)


def evaluate_state(pillars, probes=()):
    """对任意合法 120 格命盘与任意无重复动作组 (a in 0..31) 执行统一状态与五维效用实算。"""
    probes = tuple(probes)
    if any(type(a) is not int or not 0 <= a < 32 for a in probes) or len(set(probes)) != len(probes):
        raise ValueError("probes 须为 0..31 内互异整数")
    _, decoded, *_ = decode_and_project_x(encode_vector_210(pillars))
    return _evaluate_normalized(decoded, probes)


def _evaluate_normalized(decoded_pillars, probes, *, trace=None):
    day_stem_chr = decoded_pillars[2][0]
    z_natal = decoded_pillars[1][1]
    z_flow = decoded_pillars[6][1] if decoded_pillars[6] is not None else None

    def eff_season(slot_idx, elem_idx):
        s_nat = SEASON_BY_BRANCH[z_natal][elem_idx]
        if z_flow is None:
            return s_nat
        s_flw = SEASON_BY_BRANCH[z_flow][elem_idx]
        return F(3, 4) * s_nat + F(1, 4) * s_flw if slot_idx < 4 else F(1, 2) * s_nat + F(1, 2) * s_flw

    sys_season = tuple(
        SEASON_BY_BRANCH[z_natal][e] if z_flow is None
        else F(2, 3) * SEASON_BY_BRANCH[z_natal][e] + F(1, 3) * SEASON_BY_BRANCH[z_flow][e]
        for e in range(5)
    )

    stem_owners, branch_owners, qi_probes = [], [], []
    for p, gz in enumerate(decoded_pillars):
        if gz is None:
            continue
        w_p = POSITION_WEIGHTS[p]
        s_idx = STEMS.index(gz[0])
        z_chr = gz[1]
        stem_owners.append({"slot": p, "stem": s_idx, "raw": w_p * eff_season(p, s_idx // 2)})
        srcs = [(STEMS.index(hc), w_p * eff_season(p, STEMS.index(hc) // 2) * sh) for hc, sh in HIDDEN_SHARES[z_chr]]
        branch_owners.append({"slot": p, "branch": z_chr, "sources": srcs, "raw": sum(x[1] for x in srcs)})

    next_slot = 9
    for a in probes:
        act = ACTION_CATALOG_32[a]
        if act["kind"] == "visible_stem":
            s_idx = STEMS.index(act["symbol"])
            stem_owners.append({"slot": next_slot, "stem": s_idx, "raw": sys_season[s_idx // 2]})
            next_slot += 1
        elif act["kind"] == "hidden_qi":
            s_idx = STEMS.index(act["symbol"])
            qi_probes.append((s_idx, sys_season[s_idx // 2] / 2))
        else:
            z_chr = act["symbol"]
            srcs = [(STEMS.index(hc), F(3, 4) * sys_season[STEMS.index(hc) // 2] * sh) for hc, sh in HIDDEN_SHARES[z_chr]]
            branch_owners.append({"slot": next_slot, "branch": z_chr, "sources": srcs, "raw": sum(x[1] for x in srcs)})
            next_slot += 1

    # 生成全部二元关系边与三元(三合/三会/三刑聚齐)超边
    edges = []
    for i, j in combinations(range(len(stem_owners)), 2):
        sa, sb = stem_owners[i], stem_owners[j]
        lo, hi = sorted((sa["stem"], sb["stem"]))
        if hi - lo == 5:
            r_ij = BASE_RATES["stem_comb"] * distance_factor(sa["slot"], sb["slot"])
            ma, mb = sa["raw"], sb["raw"]
            edges.append((
                "stem_comb", [("S", i), ("S", j)],
                [r_ij * (2 * mb) / (ma + mb), r_ij * (2 * ma) / (ma + mb)],
                (lo + 2) % 5, None,
            ))

    for i, j in combinations(range(len(branch_owners)), 2):
        ba, bb = branch_owners[i], branch_owners[j]
        za, zb = ba["branch"], bb["branch"]
        pair = frozenset((za, zb))
        d_ij = distance_factor(ba["slot"], bb["slot"])
        ma, mb = ba["raw"], bb["raw"]

        def asym2(kind_name):
            r0 = BASE_RATES[kind_name] * d_ij
            return [r0 * (2 * mb) / (ma + mb), r0 * (2 * ma) / (ma + mb)]

        if pair in SIX_CLASH:
            edges.append(("clash", [("B", i), ("B", j)], asym2("clash"), None, None))
        if pair in SIX_COMB:
            edges.append(("branch_comb", [("B", i), ("B", j)], asym2("branch_comb"), SIX_COMB[pair], None))
        if pair in PUNISH_PAIRS:
            edges.append(("punish", [("B", i), ("B", j)], asym2("punish"), None, None))
        if za == zb and za in SELF_PUNISH:
            edges.append(("self_punish", [("B", i), ("B", j)], asym2("self_punish"), None, None))
        if pair in SIX_HARM:
            edges.append(("harm", [("B", i), ("B", j)], asym2("harm"), None, None))
        if pair in SIX_BREAK:
            edges.append(("break", [("B", i), ("B", j)], asym2("break"), None, None))

    for i, j, k in combinations(range(len(branch_owners)), 3):
        bi, bj, bk = branch_owners[i], branch_owners[j], branch_owners[k]
        tri = frozenset((bi["branch"], bj["branch"], bk["branch"]))
        if tri not in THREE_HARMONY and tri not in THREE_MEETING and tri not in THREE_PUNISH:
            continue
        d_tri = (
            distance_factor(bi["slot"], bj["slot"])
            + distance_factor(bj["slot"], bk["slot"])
            + distance_factor(bi["slot"], bk["slot"])
        ) / 3
        mi, mj, mk = bi["raw"], bj["raw"], bk["raw"]
        m_harm = (3 * mi * mj * mk) / (mi * mj + mj * mk + mi * mk)

        if tri in THREE_HARMONY:
            t_elem, fb_stem = THREE_HARMONY[tri]
            r0 = BASE_RATES["three_harmony"] * d_tri
            edges.append(("three_harmony", [("B", i), ("B", j), ("B", k)], [r0 * m_harm / mi, r0 * m_harm / mj, r0 * m_harm / mk], t_elem, fb_stem))
        elif tri in THREE_MEETING:
            t_elem, fb_stem = THREE_MEETING[tri]
            r0 = BASE_RATES["three_meeting"] * d_tri
            edges.append(("three_meeting", [("B", i), ("B", j), ("B", k)], [r0 * m_harm / mi, r0 * m_harm / mj, r0 * m_harm / mk], t_elem, fb_stem))
        if tri in THREE_PUNISH:
            r0 = BASE_RATES["three_punish"] * d_tri
            edges.append(("three_punish", [("B", i), ("B", j), ("B", k)], [r0 * m_harm / mi, r0 * m_harm / mj, r0 * m_harm / mk], None, None))

    req_sum = {}
    for _, keys, reqs, _, _ in edges:
        for k_own, r_val in zip(keys, reqs):
            req_sum[k_own] = req_sum.get(k_own, F(0)) + r_val

    def keep_ratio(key):
        return F(1) - min(F(2, 3), req_sum.get(key, F(0)))

    def budget_scale(key):
        ro = req_sum.get(key, F(0))
        return F(1) if ro <= F(2, 3) else F(2, 3) / ro

    u = [F(0)] * 10
    for i, so in enumerate(stem_owners):
        u[so["stem"]] += so["raw"] * keep_ratio(("S", i))
    branch_root_by_elem = [F(0)] * 5
    for i, bo in enumerate(branch_owners):
        lk = keep_ratio(("B", i))
        for h_idx, q_src in bo["sources"]:
            rem = q_src * lk
            u[h_idx] += rem
            branch_root_by_elem[h_idx // 2] += rem
    for s_idx, q_qi in qi_probes:
        u[s_idx] += q_qi

    # 二元合化与三元(三合/三会)成局转化
    if trace is not None:
        trace["day_retained"] = stem_owners[2]["raw"] * keep_ratio(("S", 2))
        trace["retained"] = [
            (owner["slot"], "S", owner["stem"], owner["raw"] * keep_ratio(("S", i)))
            for i, owner in enumerate(stem_owners)
        ] + [
            (owner["slot"], "B", h, q * keep_ratio(("B", i)))
            for i, owner in enumerate(branch_owners) for h, q in owner["sources"]
        ]
        trace["converted"] = []
    for kind, keys, reqs, target, fallback_stem in edges:
        if target is None:
            continue
        witnesses = [
            (so["stem"], so["raw"] * keep_ratio(("S", idx)))
            for idx, so in enumerate(stem_owners)
            if ("S", idx) not in keys and (so["stem"] // 2) == target
        ]
        if len(keys) == 2:
            if not witnesses:
                continue
            if not (sys_season[target] > F(1) or (sys_season[target] >= F(3, 4) and branch_root_by_elem[target] >= F(3, 4))):
                continue
            allocs = [
                (stem_owners[k_own[1]]["raw"] if k_own[0] == "S" else branch_owners[k_own[1]]["raw"])
                * r_val * budget_scale(k_own)
                for k_own, r_val in zip(keys, reqs)
            ]
            c_amt = 2 * min(allocs)
            w_tot = sum(w for _, w in witnesses)
            for w_s, w_v in witnesses:
                u[w_s] += c_amt * (w_v / w_tot)
        else:
            if not (witnesses or sys_season[target] >= F(3, 4)):
                continue
            allocs = [branch_owners[k_own[1]]["raw"] * r_val * budget_scale(k_own) for k_own, r_val in zip(keys, reqs)]
            c_amt = 3 * min(allocs)
            if witnesses:
                w_tot = sum(w for _, w in witnesses)
                for w_s, w_v in witnesses:
                    u[w_s] += c_amt * (w_v / w_tot)
            else:
                u[fallback_stem] += c_amt

        if trace is not None:
            trace["converted"].append((kind, tuple(i for _, i in keys), ELEMENTS[target], c_amt))

    return _score_network(u, day_stem_chr, z_natal, z_flow)


def _score_network(u, day_stem_chr, z_natal, z_flow):
    """Continue from settled ten-stem amounts without recomputing pillar interactions."""
    day_elem = STEMS.index(day_stem_chr) // 2
    # 二阶预测-校正 (Heun RK2) 阴阳异效生克网络
    def flow_rates(vec):
        e_sum = [vec[2 * i] + vec[2 * i + 1] for i in range(5)]
        g_drv = [F(11, 10) * vec[2 * i] + F(9, 10) * vec[2 * i + 1] for i in range(5)]
        phi_gen, phi_loss = [], []
        for i in range(5):
            g_prev = g_drv[(i - 1) % 5]
            phi_gen.append(F(1, 4) * g_prev / (F(1) + g_prev + e_sum[i]))
            d_i = F(1, 4) * e_sum[(i + 1) % 5] + F(1, 4) * g_drv[(i - 2) % 5] + F(1, 8) * e_sum[(i + 2) % 5]
            phi_loss.append(F(1, 2) * d_i / (F(1) + d_i))
        return phi_gen, phi_loss

    g0, l0 = flow_rates(u)
    u1 = [u[s] * (F(1) + g0[s // 2] - l0[s // 2]) for s in range(10)]
    g1, l1 = flow_rates(u1)
    h = [u[s] * (F(1) + F(1, 2) * (g0[s // 2] + g1[s // 2]) - F(1, 2) * (l0[s // 2] + l1[s // 2])) for s in range(10)]

    s1_chr, s2_chr = QIONGTONG_120[day_stem_chr][z_natal]
    h_s1, h_s2 = h[STEMS.index(s1_chr)], h[STEMS.index(s2_chr)]
    u_pri = h_s1 / (h_s1 + F(1))
    u_sec = h_s2 / (h_s2 + F(3, 4))

    theta_base = (
        CLIMATE_BY_BRANCH[z_natal] if z_flow is None
        else F(3, 4) * CLIMATE_BY_BRANCH[z_natal] + F(1, 4) * CLIMATE_BY_BRANCH[z_flow]
    )
    theta = theta_base + sum(STEM_THERMAL_WEIGHTS[s] * h[s] for s in range(10))
    if theta < F(-1, 4):
        u_clim = theta + F(1, 4)
    elif theta <= F(1, 4):
        u_clim = F(1, 8) - 2 * theta * theta
    else:
        u_clim = F(1, 4) - theta

    e_h = [h[2 * i] + h[2 * i + 1] for i in range(5)]
    p_peer, p_res = e_h[day_elem], e_h[(day_elem - 1) % 5]
    p_out, p_wealth, p_auth = e_h[(day_elem + 1) % 5], e_h[(day_elem + 2) % 5], e_h[(day_elem - 2) % 5]
    h_tot = sum(e_h)
    rho = (p_peer + p_res) / h_tot if h_tot > 0 else F(1, 2)

    b_eq = 4 * rho * (F(1) - rho)
    if h_tot > 0:
        b_flow = (
            2 * (p_out * p_wealth + p_auth * p_res) / (h_tot * h_tot)
            - (p_wealth * p_res) / (h_tot * h_tot * (F(1) + p_auth))
        )
    else:
        b_flow = F(0)
    u_struct = F(3, 4) * b_eq + F(1, 4) * b_flow
    u_cap = -2 * max(F(0), F(1, 3) - rho, rho - F(2, 3))

    w1, w2, wc, ws, wcap = REGIME_WEIGHTS_BY_MONTH[z_natal]
    utility_j = w1 * u_pri + w2 * u_sec + wc * u_clim + ws * u_struct + wcap * u_cap
    return {
        "day_stem": day_stem_chr,
        "natal_month": z_natal,
        "primary_god": s1_chr,
        "secondary_god": s2_chr,
        "regime_weights": (w1, w2, wc, ws, wcap),
        "u": tuple(u),
        "u1": tuple(u1),
        "h": tuple(h),
        "theta": theta,
        "rho": rho,
        "utilities": (u_pri, u_sec, u_clim, u_struct, u_cap),
        "J": utility_j,
    }


def _top_k_with_ties(records, k):
    """竞赛排名。相同的完整有理数排序键占同名次，即使横跨 K 边界。"""
    rows = []
    prev_key = None
    for seat, record in enumerate(sorted(records, key=lambda row: row["key"], reverse=True), 1):
        if record["key"] != prev_key:
            if seat > k:
                break
            rank = seat
            prev_key = record["key"]
        rows.append({"rank": rank, **record})
    return rows


def rank_all_32(pillars, k=5, action_scope="all_32", complexity_lambda=F(1, 40)):
    """对任意合法 120 格命盘执行 32 单动作试算与 32 五行子集联合评估。"""
    if type(k) is not int or k < 1:
        raise ValueError("k 须为正整数")
    scopes = {"all_32": range(32), "stems_20": range(20), "branches_12": range(20, 32)}
    if not isinstance(action_scope, str) or action_scope not in scopes:
        raise ValueError("action_scope 须为 'all_32', 'stems_20' 或 'branches_12'")
    complexity_lambda = _exact_rational(complexity_lambda, "complexity_lambda")
    if complexity_lambda < 0:
        raise ValueError("complexity_lambda 须非负")
    _, decoded, *_ = decode_and_project_x(encode_vector_210(pillars))
    base = _evaluate_normalized(decoded, ())
    s1_idx = STEMS.index(base["primary_god"])
    s2_idx = STEMS.index(base["secondary_god"])

    all_32_records = []
    for a in range(32):
        meta = ACTION_CATALOG_32[a]
        st = _evaluate_normalized(decoded, (a,))
        dj = st["J"] - base["J"]
        key = (
            dj,
            st["utilities"][0] - base["utilities"][0],
            st["utilities"][1] - base["utilities"][1],
            st["utilities"][2] - base["utilities"][2],
            st["utilities"][3] - base["utilities"][3],
        )
        all_32_records.append({
            "id": a,
            "name": meta["name"],
            "kind": meta["kind"],
            "symbol": meta["symbol"],
            "element": ELEMENTS[meta["element"]],
            "element_idx": meta["element"],
            "key": key,
            "delta_J": dj,
            "delta_primary": st["h"][s1_idx] - base["h"][s1_idx],
            "delta_secondary": st["h"][s2_idx] - base["h"][s2_idx],
            "delta_theta": st["theta"] - base["theta"],
            "delta_rho": st["rho"] - base["rho"],
        })

    scoped_records = [all_32_records[a] for a in scopes[action_scope]]
    best_by_elem = {}
    for e in range(5):
        pool = all_32_records[4 * e : 4 * e + 4]
        best_k = max(r["key"] for r in pool)
        best_by_elem[e] = [r for r in pool if r["key"] == best_k]

    raw_dj, net_v, joint_pri, joint_sec = {}, {}, {}, {}
    for sz in range(6):
        for grp in combinations(range(5), sz):
            if sz == 1:
                row = best_by_elem[grp[0]][0]
                raw_dj[grp] = row["delta_J"]
                joint_pri[grp] = row["delta_primary"]
                joint_sec[grp] = row["delta_secondary"]
            else:
                probe_tuple = tuple(best_by_elem[e][0]["id"] for e in grp)
                st = _evaluate_normalized(decoded, probe_tuple) if grp else base
                raw_dj[grp] = st["J"] - base["J"]
                joint_pri[grp] = st["h"][s1_idx] - base["h"][s1_idx]
                joint_sec[grp] = st["h"][s2_idx] - base["h"][s2_idx]
            net_v[grp] = raw_dj[grp] - complexity_lambda * sz

    dir_records = []
    for sz in range(6):
        for grp in combinations(range(5), sz):
            v_val, dj = net_v[grp], raw_dj[grp]
            pure = True if not grp else (
                all(best_by_elem[e][0]["delta_J"] > 0 for e in grp)
                and v_val > max(net_v[sub] for s_len in range(len(grp)) for sub in combinations(grp, s_len))
            )
            tier = 1 if (pure and grp) else 0
            tag = "".join(ELEMENTS[e] for e in grp) or "空"
            dir_records.append({
                "tag": tag,
                "elements": [ELEMENTS[e] for e in grp],
                "pure": pure,
                "V": v_val,
                "raw_delta_J": dj,
                "joint_delta_primary": joint_pri[grp],
                "joint_delta_secondary": joint_sec[grp],
                "representatives": {ELEMENTS[e]: [r["name"] for r in best_by_elem[e]] for e in grp},
                "representative_ids": {ELEMENTS[e]: best_by_elem[e][0]["id"] for e in grp},
                "key": (tier, v_val, dj, joint_pri[grp], joint_sec[grp]),
            })

    return {
        "rule_id": f"GX-120-TOPK-V2::{base['day_stem']}-{base['natal_month']}",
        "baseline": base,
        "actions": _top_k_with_ties(scoped_records, k),
        "directions": _top_k_with_ties(dir_records, k),
    }
