"""Fixed-point 8×8 inverse DCT for the portable JPEG decoder.

The separable transform uses the scaled cosine matrix and factored second
pass described in Intel AP-922, sections 3–4. Row biases were checked with
generated JPEGs and pixel readback at the rounding thresholds.
"""

from math import cos, pi, sqrt, tan


_FREQUENCY_SCALE = (0, 1, 2, 3, 0, 3, 2, 1)
_ROW_BIAS = (65536, 2901, 2260, 1704, 1024, 455, 512, 373)
_EMPTY_ROWS = tuple((bias >> 11,) * 8 for bias in _ROW_BIAS)


def _row_matrices():
    # The row pass folds in the scale factors factored out of the column
    # transform. Pair x and 7-x by separating even and odd frequencies.
    basis = [
        (1.0, *(sqrt(2) * cos((2 * x + 1) * u * pi / 16) for u in range(1, 8)))
        for x in range(4)
    ]
    matrices = []
    for group in range(4):
        scale = 16384 if group == 0 else 16384 * sqrt(2) * cos(group * pi / 16)
        matrices.append(tuple(tuple(round(scale * coefficient) for coefficient in row)
                              for row in basis))
    return tuple(matrices[group] for group in _FREQUENCY_SCALE)


_ROW_MATRIX = _row_matrices()
_TAN_PI_16 = round(65536 * tan(pi / 16))
_TAN_PI_8 = round(65536 * tan(pi / 8))
_TAN_3PI_16_MINUS_ONE = round(65536 * (tan(3 * pi / 16) - 1))
_COS_PI_4_MINUS_ONE = round(65536 * (cos(pi / 4) - 1))


def _signed16(value):
    if value < -32768:
        return -32768
    if value > 32767:
        return 32767
    return value


def _finish_row(accumulator):
    # The dot product accumulates in signed 32 bits before narrowing.
    if not -(1 << 31) <= accumulator < (1 << 31):
        accumulator = ((accumulator + (1 << 31)) & 0xffffffff) - (1 << 31)
    return _signed16(accumulator >> 11)


def _row(frequencies, v):
    if not any(frequencies[1:]):
        if not frequencies[0]:
            return _EMPTY_ROWS[v]
        dc = frequencies[0] * _ROW_MATRIX[v][0][0] + _ROW_BIAS[v]
        return (_finish_row(dc),) * 8

    row = [0] * 8
    f0, f1, f2, f3, f4, f5, f6, f7 = frequencies
    for x, weights in enumerate(_ROW_MATRIX[v]):
        w0, w1, w2, w3, w4, w5, w6, w7 = weights
        even = _ROW_BIAS[v] + w0 * f0 + w2 * f2 + w4 * f4 + w6 * f6
        odd = w1 * f1 + w3 * f3 + w5 * f5 + w7 * f7
        row[x] = _finish_row(even + odd)
        row[7 - x] = _finish_row(even - odd)
    return row


def _multiply_high(value, weight):
    return (value * weight) >> 16


def _rotate(value, weight_minus_one):
    # Using (weight - 1) keeps the multiplier within signed 16 bits.
    return _signed16(value + _multiply_high(value, weight_minus_one))


def _column(frequencies):
    f0, f1, f2, f3, f4, f5, f6, f7 = frequencies
    even_dc = _signed16(f0 + f4), _signed16(f0 - f4)
    even_ac = (_signed16(f2 + _multiply_high(f6, _TAN_PI_8)),
               _signed16(_multiply_high(f2, _TAN_PI_8) - f6))
    even = (_signed16(even_dc[0] + even_ac[0]), _signed16(even_dc[1] + even_ac[1]),
            _signed16(even_dc[1] - even_ac[1]), _signed16(even_dc[0] - even_ac[0]))

    pair_17 = (_signed16(f1 + _multiply_high(f7, _TAN_PI_16)),
               _signed16(_multiply_high(f1, _TAN_PI_16) - f7))
    pair_35 = (_signed16(f3 + _rotate(f5, _TAN_3PI_16_MINUS_ONE)),
               _signed16(f5 - _rotate(f3, _TAN_3PI_16_MINUS_ONE)))
    cross_even = _signed16(pair_17[0] - pair_35[0])
    cross_odd = _signed16(pair_17[1] - pair_35[1])
    odd = (_signed16(pair_17[0] + pair_35[0]),
           _rotate(_signed16(cross_even + cross_odd), _COS_PI_4_MINUS_ONE),
           _rotate(_signed16(cross_even - cross_odd), _COS_PI_4_MINUS_ONE),
           _signed16(pair_17[1] + pair_35[1]))

    # Add the even and odd halves, then reflect and subtract to recover
    # samples 4–7. The final arithmetic shift restores the sample scale.
    return tuple(_signed16(e + o) >> 6 for e, o in zip(even, odd)) + tuple(
        _signed16(e - o) >> 6 for e, o in zip(reversed(even), reversed(odd)))


def _sample(value):
    return min(255, max(0, value + 128))


def inverse_dct(block):
    """Transform 64 dequantized signed 16-bit coefficients into 64 samples."""
    if not any(block[1:]):
        # All eight columns have the same intermediate values for a pure
        # DC input. Use the same row narrowing and column math, including
        # the row-dependent thresholds, then repeat each output row.
        first_row = _row(block[:8], 0)
        column = (first_row[0], *(_EMPTY_ROWS[v][0] for v in range(1, 8)))
        return b"".join(bytes((_sample(value),)) * 8 for value in _column(column))

    rows = [_row(block[8 * v:8 * v + 8], v) for v in range(8)]
    columns = [_column(column) for column in zip(*rows)]
    return bytes(_sample(value) for row in zip(*columns) for value in row)
