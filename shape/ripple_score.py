"""Mirror the iOS CoreRipple ranking of the 720 day/hour pairs of one natal chart."""
from bisect import bisect_left, bisect_right
from functools import lru_cache
from math import floor

from luck_periods import CYCLE
from shape_context import SLOTS, signed_channels


def _key(day, hour):
    # Lexicographic keys, not a weighted sum. Quantize only after accumulation,
    # matching Math.round for nonnegative energies (Python round ties to even).
    opposed = distance = contrast = 0.0
    for i, (d, h) in enumerate(zip(day, hour)):
        if d*h < 0:
            opposed += min(d*d, h*h)
        distance += (d-h)*(d-h)
        if i % 2:
            contrast += (h-hour[i-1])*(h-hour[i-1])
    return tuple(floor(x*1e9 + .5) for x in (opposed, distance, contrast))


@lru_cache(maxsize=16)
def _cycle(natal):
    channels = []
    for flow in CYCLE:
        stems = signed_channels(natal, flow, 'stem')
        branches = signed_channels(natal, flow, 'branch')
        channels.append(tuple(x for pair in zip(stems, branches) for x in pair))
    # The 子 hour stem repeats every five days.
    keys = sorted(_key(channels[s//12], channels[s%60]) for s in range(720))
    return channels, keys


def _display(rank):
    # The recommendation uses the unrounded rank, even when text is identical.
    tenths = floor(10 - rank*10 + .5)
    clarity = '清不足一成' if tenths == 0 else '清' + '一二三四五六七八九十'[tenths-1] + '成'
    return rank >= 2/3, clarity


def calculate(pillars, day, hour):
    """Use verified civil pillars. Signed responses describe the model, never luck."""
    natal = tuple(pillars[k] for k in SLOTS)
    d, h = CYCLE.index(day), CYCLE.index(hour)
    if h//12 != d%5 or any(p not in CYCLE for p in natal):
        raise ValueError('Invalid natal pillars or day/hour pair')
    channels, keys = _cycle(natal)
    a, b = channels[d], channels[h]
    key = _key(a, b)
    lower, end = bisect_left(keys, key), bisect_right(keys, key)
    rank = (lower + end)/(2*len(keys))
    settle, clarity = _display(rank)

    def evidence(indices, weight):
        if not indices:
            return None
        i = max(indices, key=weight)
        j, side = divmod(i, 2)
        return dict(slot=SLOTS[j], channel=('stem','branch')[side], natal=natal[j][side],
                    day=day[side], hour=hour[side], day_value=a[i], hour_value=b[i])

    # The lesser magnitude is the shared part. Only opposite signs contribute
    # its square to the primary key. A zero response belongs to neither group.
    opposite = [i for i in range(8) if a[i]*b[i] < 0]
    aligned = [i for i in range(8) if a[i]*b[i] > 0]
    different = [i for i in range(8) if a[i] != b[i]]

    def shared(i):
        return min(abs(a[i]), abs(b[i]))

    return dict(rank=rank, settle=settle, clarity=clarity, lower=lower,
                tied=end-lower, total=len(keys), opposed_count=len(opposite),
                aligned_count=len(aligned), opposition=evidence(opposite, shared),
                alignment=evidence(aligned, shared),
                difference=evidence(different, lambda i: abs(a[i]-b[i])))
