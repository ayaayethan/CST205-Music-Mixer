"""EQ spectrum visualizer for the Stem Mixer.

This module intentionally does NOT import ``from __feature__ import snake_case``
so it uses the standard camelCase PySide6 API.  ``main.py`` enables the
snake_case/true_property features for itself only, and those settings are
per-module, so the painting code here is kept isolated and simple.

Virtual overrides are the exception: once snake_case is active anywhere, Qt
dispatches to the snake_case name (``paint_event``), so ``SpectrumView``
exposes its painter under both names.

One translucent curve is drawn per stem (coloured to match its mixer row) plus
a white line for the full mix.  ``main.py`` feeds it real spectrum data via
``set_spectra`` while audio is playing.
"""

import math

import numpy as np
from PySide6.QtCore import Qt, QPointF, QRectF
from PySide6.QtGui import (
    QColor,
    QPainter,
    QPainterPath,
    QPen,
    QBrush,
    QFont,
    QPolygonF,
)
from PySide6.QtWidgets import QWidget, QSizePolicy

# Colours match the stem row dots in main.py so each curve is recognisable.
STEMS = [
    ("vocals", "Vocals", "#f0a36b"),
    ("drums", "Drums", "#e7c56e"),
    ("bass", "Bass", "#75c7a1"),
    ("guitar", "Guitar", "#d28bea"),
    ("piano", "Piano", "#e58aa8"),
    ("other", "Other", "#8bacee"),
]

VIS_BG = "#0e1217"
BORDER = "#2a313a"
GRID = "#232a33"
MUTED = "#8d929c"
MIX_LINE = "#f2f5f7"

FONT_UI = "Helvetica Neue"

F_MIN, F_MAX = 20.0, 20000.0
DB_MIN, DB_MAX = -90.0, 0.0


def log_band_edges(n_bands: int) -> np.ndarray:
    return np.logspace(np.log10(F_MIN), np.log10(F_MAX), n_bands + 1)


def spectrum_db(chunk: np.ndarray, sample_rate: int, n_bands: int = 128) -> np.ndarray:
    """dB level per log-spaced band for one audio chunk (e.g. 2048 samples).

    Call this for each stem chunk (after its volume is applied) and for the mix.
    """
    if chunk.ndim > 1:
        chunk = chunk.mean(axis=1)
    win = np.hanning(len(chunk))
    mag = np.abs(np.fft.rfft(chunk * win)) / (len(chunk) / 2)
    freqs = np.fft.rfftfreq(len(chunk), 1.0 / sample_rate)
    edges = log_band_edges(n_bands)
    idx = np.clip(np.searchsorted(freqs, edges), 0, len(mag) - 1)
    # Vectorised per-band mean; every band covers at least one FFT bin.
    starts = idx[:-1]
    ends = np.maximum(idx[1:], starts + 1)
    csum = np.concatenate(([0.0], np.cumsum(mag)))
    bands = (csum[ends] - csum[starts]) / (ends - starts)
    return 20 * np.log10(bands + 1e-9)


class SpectrumView(QWidget):
    """Call ``set_spectra({stem_id: db_array}, mix_db_array)`` ~30x a second.

    Muted / silenced stems: simply leave them out of the dict and they drop out.
    """

    def __init__(self, n_bands: int = 128, smoothing: float = 0.7):
        super().__init__()
        self.setMinimumHeight(180)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.n_bands = n_bands
        self.smoothing = smoothing          # 0 = jumpy, 0.9 = very slow
        self.colors = {sid: c for sid, _, c in STEMS}
        self._stems = {}                    # stem_id -> smoothed dB
        self._mix = None
        centers = np.sqrt(log_band_edges(n_bands)[:-1] * log_band_edges(n_bands)[1:])
        self._xn = np.log10(centers / F_MIN) / math.log10(F_MAX / F_MIN)  # 0..1

    def _smooth(self, old, new):
        # smooth across neighbouring bands (edge-padded so the ends don't spike)
        new = np.convolve(np.pad(new, 2, mode="edge"), np.ones(5) / 5, mode="valid")
        return new if old is None else self.smoothing * old + (1 - self.smoothing) * new

    def set_spectra(self, stems_db: dict, mix_db):
        self._stems = {k: self._smooth(self._stems.get(k), v) for k, v in stems_db.items()}
        self._mix = None if mix_db is None else self._smooth(self._mix, mix_db)
        self.update()

    def clear(self):
        self._stems, self._mix = {}, None
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect())
        bg = QPainterPath()
        bg.addRoundedRect(r.adjusted(0.5, 0.5, -0.5, -0.5), 10, 10)
        p.fillPath(bg, QColor(VIS_BG))
        p.setPen(QPen(QColor(BORDER), 1))
        p.drawPath(bg)
        p.setClipPath(bg)

        w, h = r.width(), r.height()
        plot_h = h - 22                       # leave room for frequency labels

        def y_of(db):
            t = (np.clip(db, DB_MIN, DB_MAX) - DB_MIN) / (DB_MAX - DB_MIN)
            return 6 + (1 - t) * (plot_h - 12)

        # grid
        p.setPen(QPen(QColor(GRID), 1))
        for frac in (0.25, 0.5, 0.75):
            p.drawLine(QPointF(0, plot_h * frac), QPointF(w, plot_h * frac))
        p.setFont(QFont(FONT_UI, 9))
        for f, text in ((100, "100"), (1000, "1K"), (10000, "10K")):
            x = math.log10(f / F_MIN) / math.log10(F_MAX / F_MIN) * w
            p.setPen(QPen(QColor(GRID), 1))
            p.drawLine(QPointF(x, 0), QPointF(x, plot_h))
            p.setPen(QColor(MUTED))
            p.drawText(QRectF(x - 20, plot_h + 4, 40, 16), Qt.AlignmentFlag.AlignCenter, text)
        p.drawText(QRectF(8, plot_h + 4, 60, 16),
                   Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, "20 Hz")
        p.drawText(QRectF(w - 68, plot_h + 4, 60, 16),
                   Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, "20K")

        xs = self._xn * w
        # stem curves (filled, translucent), drawn in list order
        for sid, _, color in STEMS:
            db = self._stems.get(sid)
            if db is None:
                continue
            ys = y_of(db)
            path = QPainterPath(QPointF(0, plot_h))
            for x, y in zip(xs, ys):
                path.lineTo(x, y)
            path.lineTo(w, plot_h)
            path.closeSubpath()
            fill = QColor(color)
            fill.setAlphaF(0.25)
            p.fillPath(path, QBrush(fill))
            p.setPen(QPen(QColor(color), 1.5))
            p.drawPath(path)

        # full mix line
        if self._mix is not None:
            ys = y_of(self._mix)
            p.setPen(QPen(QColor(MIX_LINE), 2))
            p.drawPolyline(QPolygonF([QPointF(x, y) for x, y in zip(xs, ys)]))

        # idle hint when nothing is playing yet
        if not self._stems and self._mix is None:
            p.setPen(QColor(MUTED))
            p.setFont(QFont(FONT_UI, 12))
            p.drawText(QRectF(0, 0, w, plot_h),
                       Qt.AlignmentFlag.AlignCenter,
                       "Press play to see the live EQ spectrum")
        p.end()

    # main.py enables snake_case, which makes Qt look for this name instead.
    paint_event = paintEvent
