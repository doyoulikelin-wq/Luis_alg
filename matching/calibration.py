"""Offline, opt-in linear readout of the GX contrasts. No embedded calibration data."""
from collections import Counter
from math import fsum, isfinite, sqrt

from .contrast import CORE, LINKS, ROLES

EXTENDED = (*CORE, *ROLES, *(r + '×强弱' for r in ROLES),
            '火×寒暖', '水×寒暖', '暖度输入×寒暖', *LINKS)


def sign(score):
    """Numerical ties do not resolve to a class."""
    if not isfinite(score):
        raise ValueError('评分须为有限值')
    return '+' if score > 1e-10 else '-' if score < -1e-10 else '0'


def _solve(matrix, rhs):
    """Elimination for a small positive definite ridge system."""
    n = len(rhs)
    for i, row in enumerate(matrix):
        for j in range(i+1, n):
            factor = matrix[j][i] / row[i]
            for k in range(i+1, n):
                matrix[j][k] -= factor * row[k]
            rhs[j] -= factor * rhs[i]
    for i in reversed(range(n)):
        rhs[i] = (rhs[i] - fsum(matrix[i][k] * rhs[k] for k in range(i+1, n))) / matrix[i][i]
    return rhs


def fit(records, *, extended, penalty):
    """Fit on (receiver features, '+' or '-') pairs from the training split only."""
    if not isfinite(penalty) or penalty <= 0:
        raise ValueError('正则系数必须为有限正数')
    records = list(records)
    counts = Counter(y for _, y in records)
    if set(counts) != {'+', '-'}:
        raise ValueError('训练样本须先去重和排除争议，且同时含正负两类')
    n = len(records)
    w = [n/(2*counts[y]) for _, y in records]
    y = [1 if label == '+' else -1 for _, label in records]
    centers = {}
    scales = {}
    columns = []
    for key in EXTENDED if extended else CORE:
        values = [features[key] for features, _ in records]
        if not all(isfinite(v) for v in values):
            raise ValueError('训练特征须为有限值')
        center = fsum(a*b for a, b in zip(w, values)) / n
        sd = sqrt(fsum(a*(b-center)**2 for a, b in zip(w, values)) / n)
        if sd <= 1e-12:
            continue
        centers[key] = center
        scales[key] = sd
        columns.append([(x-center)/sd for x in values])
    # Both weighted target and columns are centered, hence the free intercept is zero.
    def gram(left, right):
        return fsum(a*b*c for a, b, c in zip(w, left, right))

    matrix = [[gram(x, z) + (penalty if i == j else 0.)
               for j, z in enumerate(columns)] for i, x in enumerate(columns)]
    coefs = _solve(matrix, [gram(x, y) for x in columns])
    return dict(extended=extended, penalty=penalty, n=n, centers=centers,
                scales=scales, coefficients=dict(zip(centers, coefs)))


def predict(model, features):
    """A signed margin, not an estimated probability."""
    return fsum(c * (features[k] - model['centers'][k]) / model['scales'][k]
                for k, c in model['coefficients'].items())
