import faulthandler
import faulthandler
import hashlib
import os
import shutil
import sys
import tempfile
from pathlib import Path

import numpy as np
import soundfile as sf
from PySide6.QtCore import QSize, Qt
from PySide6.QtCore import QObject, QThread, QTimer, Signal, Slot, QUrl
from PySide6.QtGui import QCursor, QKeySequence, QMouseEvent, QPixmap, QShortcut, QWheelEvent
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
from PySide6.QtWidgets import (
    QApplication,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSlider,
    QStyle,
    QVBoxLayout,
    QWidget,
    QSizePolicy,
    QLayout
)

from __feature__ import snake_case, true_property

from itunes import DecodeError, ItunesClient, decode_to_wav
from itunes import DecodeError, ItunesClient, decode_to_wav
from spectrum import SpectrumView, spectrum_db

STYLE_PATH = Path(__file__).with_name('style.qss')

# The six-source model includes guitar and piano in addition to vocals, drums,
# bass, and other.
MODEL_NAME = "htdemucs_6s"
STEM_KEYS = ("vocals", "drums", "bass", "guitar", "piano", "other")

# Separated stems are cached here so re-opening a song we've already processed
# is instant instead of running Demucs again.
CACHE_ROOT = Path.home() / ".cache" / "stem-mixer"
ITUNES_CACHE = CACHE_ROOT / "itunes"

SUPPORTED_SUFFIXES = {".wav", ".mp3", ".flac", ".m4a", ".ogg", ".aac", ".aiff", ".aif"}
# Separation time grows with length; past this the wait gets unreasonable.
MAX_DURATION_SECONDS = 15 * 60
SEEK_STEP_MS = 5000
VOLUME_STEP = 5
# Keyboard letter that selects each stem.
STEM_HOTKEYS = {
    Qt.Key.Key_V: "vocals",
    Qt.Key.Key_D: "drums",
    Qt.Key.Key_B: "bass",
    Qt.Key.Key_G: "guitar",
    Qt.Key.Key_P: "piano",
    Qt.Key.Key_O: "other",
}
KEY_HINT = (
    "Keys: V D B G P O select a stem \u00b7 \u2190/\u2192 volume (or seek "
    "5s with no stem) \u00b7 S solo \u00b7 M mute \u00b7 R repeat \u00b7 "
    "Space play \u00b7 Esc deselect"
)


def probe_audio(path: Path) -> str | None:
    """Return a friendly reason the file can't be mixed, or None if it looks OK.

    Formats libsndfile reads (wav/flac/ogg/mp3/aiff) are checked fully here.
    Others (m4a/aac) are decoded in the worker thread, so only basic checks
    happen up front and decode errors are reported when separation runs.
    """
    if not path.is_file():
        return "The file no longer exists."
    if path.stat().st_size == 0:
        return "The file is empty."
    try:
        info = sf.info(str(path))
    except Exception:
        if path.suffix.lower() in SUPPORTED_SUFFIXES:
            return None  # let the Qt decoder try it in the worker
        return (
            f"\"{path.suffix or path.name}\" isn't a supported audio format. "
            "Try WAV, MP3, FLAC, M4A or OGG."
        )
    if info.frames <= 0 or info.samplerate <= 0:
        return "The file doesn't contain any audio."
    if info.frames / info.samplerate > MAX_DURATION_SECONDS:
        minutes = int(info.frames / info.samplerate // 60)
        return (
            f"This track is {minutes} minutes long. Tracks over "
            f"{MAX_DURATION_SECONDS // 60} minutes take too long to separate."
        )
    return None


def ensure_readable(source_path: Path, cache_dir: Path) -> Path:
    """Return a path Demucs can load, decoding via Qt when soundfile can't read it.

    Demucs falls back to an ffmpeg binary for formats like m4a; decoding with
    Qt's bundled FFmpeg backend avoids needing ffmpeg installed.
    """
    try:
        sf.info(str(source_path))
        return source_path
    except Exception:
        pass
    decoded = cache_dir / "source.wav"
    if decoded.exists():
        return decoded
    try:
        return decode_to_wav(source_path, decoded)
    except DecodeError as exc:
        raise DecodeError(
            f"This file couldn't be decoded as audio ({exc}). "
            "It may be damaged or DRM-protected."
        ) from exc
ITUNES_CACHE = CACHE_ROOT / "itunes"

SUPPORTED_SUFFIXES = {".wav", ".mp3", ".flac", ".m4a", ".ogg", ".aac", ".aiff", ".aif"}
# Separation time grows with length; past this the wait gets unreasonable.
MAX_DURATION_SECONDS = 15 * 60
SEEK_STEP_MS = 5000
VOLUME_STEP = 5
# Keyboard letter that selects each stem.
STEM_HOTKEYS = {
    Qt.Key.Key_V: "vocals",
    Qt.Key.Key_D: "drums",
    Qt.Key.Key_B: "bass",
    Qt.Key.Key_G: "guitar",
    Qt.Key.Key_P: "piano",
    Qt.Key.Key_O: "other",
}
KEY_HINT = (
    "Keys: V D B G P O select a stem \u00b7 \u2190/\u2192 volume (or seek "
    "5s with no stem) \u00b7 S solo \u00b7 M mute \u00b7 R repeat \u00b7 "
    "Space play \u00b7 Esc deselect"
)


def probe_audio(path: Path) -> str | None:
    """Return a friendly reason the file can't be mixed, or None if it looks OK.

    Formats libsndfile reads (wav/flac/ogg/mp3/aiff) are checked fully here.
    Others (m4a/aac) are decoded in the worker thread, so only basic checks
    happen up front and decode errors are reported when separation runs.
    """
    if not path.is_file():
        return "The file no longer exists."
    if path.stat().st_size == 0:
        return "The file is empty."
    try:
        info = sf.info(str(path))
    except Exception:
        if path.suffix.lower() in SUPPORTED_SUFFIXES:
            return None  # let the Qt decoder try it in the worker
        return (
            f"\"{path.suffix or path.name}\" isn't a supported audio format. "
            "Try WAV, MP3, FLAC, M4A or OGG."
        )
    if info.frames <= 0 or info.samplerate <= 0:
        return "The file doesn't contain any audio."
    if info.frames / info.samplerate > MAX_DURATION_SECONDS:
        minutes = int(info.frames / info.samplerate // 60)
        return (
            f"This track is {minutes} minutes long. Tracks over "
            f"{MAX_DURATION_SECONDS // 60} minutes take too long to separate."
        )
    return None


def ensure_readable(source_path: Path, cache_dir: Path) -> Path:
    """Return a path Demucs can load, decoding via Qt when soundfile can't read it.

    Demucs falls back to an ffmpeg binary for formats like m4a; decoding with
    Qt's bundled FFmpeg backend avoids needing ffmpeg installed.
    """
    try:
        sf.info(str(source_path))
        return source_path
    except Exception:
        pass
    decoded = cache_dir / "source.wav"
    if decoded.exists():
        return decoded
    try:
        return decode_to_wav(source_path, decoded)
    except DecodeError as exc:
        raise DecodeError(
            f"This file couldn't be decoded as audio ({exc}). "
            "It may be damaged or DRM-protected."
        ) from exc


def select_device() -> str:
    """Prefer Apple-Silicon (MPS) or CUDA acceleration, falling back to CPU."""
    import torch

    if torch.cuda.is_available():
        return "cuda"
    mps = getattr(torch.backends, "mps", None)
    if mps is not None and mps.is_available():
        return "mps"
    return "cpu"


# Loading the model is expensive, so build the Separator once and reuse it for
# every song in the session instead of reloading on each run.
_separator = None


def get_separator():
    global _separator
    if _separator is None:
        from demucs.api import Separator

        device = select_device()
        kwargs = dict(
            model=MODEL_NAME,
            device=device,
            shifts=0,          # no shift-averaging: a single pass is far faster
            overlap=0.1,       # less redundant compute between chunks
        )
        # Multi-threaded inference only helps (and is only allowed) on CPU.
        if device == "cpu":
            kwargs["jobs"] = min(4, max(1, (os.cpu_count() or 2)))
        _separator = Separator(**kwargs)
    return _separator


def cache_dir_for(source_path: Path) -> Path:
    """A stable per-song cache folder keyed on the file's path, size and mtime."""
    try:
        stat = source_path.stat()
        signature = f"{MODEL_NAME}:{source_path.resolve()}:{stat.st_size}:{int(stat.st_mtime)}"
    except OSError:
        signature = f"{MODEL_NAME}:{source_path.resolve()}"
    digest = hashlib.sha1(signature.encode("utf-8")).hexdigest()[:16]
    return CACHE_ROOT / f"{source_path.stem}-{digest}"


class SeparationWorker(QObject):
    finished = Signal(dict)
    failed = Signal(str)

    def __init__(self, source_path: Path, output_dir: Path) -> None:
        super().__init__()
        self.source_path = source_path
        self.output_dir = output_dir

    @Slot()
    def run(self) -> None:
        try:
            cache_dir = cache_dir_for(self.source_path)
            cached = {
                key: str(cache_dir / f"{key}.wav")
                for key in STEM_KEYS
                if (cache_dir / f"{key}.wav").exists()
            }
            # Reuse cached stems only if the full set is present.
            if len(cached) == len(STEM_KEYS):
                self.finished.emit(cached)
                return

            from demucs.audio import save_audio

            cache_dir.mkdir(parents=True, exist_ok=True)
            readable = ensure_readable(self.source_path, cache_dir)

            separator = get_separator()
            _, separated = separator.separate_audio_file(str(readable))
            readable = ensure_readable(self.source_path, cache_dir)

            separator = get_separator()
            _, separated = separator.separate_audio_file(str(readable))

            stem_paths: dict[str, str] = {}
            # Demucs returns a mapping from source names to tensors.  Source
            # names belong to the loaded model; Separator itself has no
            # ``sources`` attribute in the current API.
            for source, audio in separated.items():
                destination = cache_dir / f"{source}.wav"
                save_audio(audio, str(destination), samplerate=separator.samplerate)
                stem_paths[source] = str(destination)
            self.finished.emit(stem_paths)
        except DecodeError as exc:
            self.failed.emit(str(exc))
        except DecodeError as exc:
            self.failed.emit(str(exc))
        except Exception as exc:
            self.failed.emit(f"{type(exc).__name__}: {exc}")


class VolumeSlider(QSlider):
    def wheel_event(self, event: QWheelEvent) -> None:
        # Let the enclosing scroll area handle wheel and trackpad scrolling.
        event.ignore()

# Overriding QSlider to allow a skip to the new mouse click and drag location, default QSlider doesn't allow it as far as I can tell
class SeekSlider(QSlider):
    HANDLE_WIDTH = 18

    def value_at(self, event: QMouseEvent) -> int:
        return QStyle.slider_value_from_position(
            self.minimum,
            self.maximum,
            round(event.position().x() - self.HANDLE_WIDTH / 2),
            self.width - self.HANDLE_WIDTH,
        )

    def mouse_press_event(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.slider_down = True
            self.slider_position = self.value_at(event)

    def mouse_move_event(self, event: QMouseEvent) -> None:
        if self.slider_down:
            self.slider_position = self.value_at(event)

    def mouse_release_event(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self.slider_down:
            self.slider_down = False


class StemRow(QFrame):
    def __init__(self, stem_name: str, accent: str) -> None:
        super().__init__()
        self.object_name = "stemRow"
        self.set_fixed_height(76)

        layout = QHBoxLayout(self)
        layout.content_margins = 18, 12, 18, 12
        layout.spacing = 14

        dot = QLabel()
        dot.object_name = "stemDot"
        dot.set_fixed_size(QSize(12, 12))
        dot.style_sheet = f"background: {accent}; border-radius: 3px;"

        name = QLabel(stem_name)
        name.object_name = "stemName"
        name.set_fixed_width(84)
        name.minimum_height = (26)
        name.tool_tip = f"Press {stem_name[0]} to select {stem_name}"
        name.tool_tip = f"Press {stem_name[0]} to select {stem_name}"

        self.slider = VolumeSlider(Qt.Orientation.Horizontal)
        self.slider.cursor = QCursor(Qt.CursorShape.PointingHandCursor)
        self.slider.set_range(0, 100)
        self.slider.value = 100
        self.slider.accessible_name = f"{stem_name} volume"
        self.slider.minimum_size = QSize(180, 32)
        # Fill the slider's active track with this stem's accent colour.
        self.slider.style_sheet = f"""
            QSlider {{ background: transparent; min-height: 22px; }}
            QSlider::groove:horizontal {{
                height: 4px; border-radius: 2px; background: #343b45;
            }}
            QSlider::sub-page:horizontal {{
                height: 4px; border-radius: 2px; background: {accent};
            }}
            QSlider::add-page:horizontal {{
                height: 4px; border-radius: 2px; background: #2a313a;
            }}
            QSlider::handle:horizontal {{
                width: 14px; height: 14px; margin: -5px 0;
                border-radius: 7px; background: #f2f4f7;
            }}
            QSlider::handle:horizontal:hover {{ background: #ffffff; }}
        """

        self.volume_label = QLabel("100%")
        self.volume_label.object_name = "volumeLabel"
        self.volume_label.set_fixed_width(56)
        self.volume_label.minimum_height = 26
        self.volume_label.alignment = (
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        )

        self.mute_button = QPushButton("M")
        self.mute_button.object_name = "stemButton"
        self.mute_button.checkable = True
        self.mute_button.fixed_size = QSize(40, 38)
        self.mute_button.cursor = QCursor(Qt.CursorShape.PointingHandCursor)
        self.mute_button.accessible_name = f"Mute {stem_name}"

        self.solo_button = QPushButton("S")
        self.solo_button.object_name = "soloButton"
        self.solo_button.checkable = True
        self.solo_button.fixed_size = QSize(40, 38)
        self.solo_button.cursor = QCursor(Qt.CursorShape.PointingHandCursor)
        self.solo_button.accessible_name = f"Solo {stem_name}"

        def refresh_label() -> None:
            if self.mute_button.checked:
                self.volume_label.text = "Muted"
                self.volume_label.style_sheet = "color: #8d929c;"
            else:
                self.volume_label.text = f"{self.slider.value}%"
                self.volume_label.style_sheet = "color: #eef0f4;"

        self.refresh_label = refresh_label
        self.slider.valueChanged.connect(lambda _: refresh_label())
        self.mute_button.toggled.connect(lambda _: refresh_label())

        layout.add_widget(dot)
        layout.add_widget(name)
        layout.add_widget(self.slider, 1)
        layout.add_widget(self.volume_label)
        layout.add_widget(self.mute_button)
        layout.add_widget(self.solo_button)

    def set_selected(self, selected: bool) -> None:
        # Drives the QFrame#stemRow[selected="true"] rule in style.qss.
        self.set_property("selected", selected)
        self.style().unpolish(self)
        self.style().polish(self)


class ResultRow(QFrame):
    """One iTunes search result: artwork, title/artist, preview and mix buttons."""

    def __init__(self, result: dict) -> None:
        super().__init__()
        self.result = result
        self.object_name = "resultRow"
        self.set_fixed_height(64)

        layout = QHBoxLayout(self)
        layout.content_margins = 10, 8, 12, 8
        layout.spacing = 12

        self.artwork = QLabel("\u266b")
        self.artwork.object_name = "trackIcon"
        self.artwork.set_fixed_size(QSize(44, 44))
        self.artwork.alignment = Qt.AlignmentFlag.AlignCenter

        text = QVBoxLayout()
        text.spacing = 1
        number = f"{result['trackNumber']}. " if result.get("trackNumber") else ""
        title = QLabel(number + (result.get("trackName") or "Untitled"))
        title.object_name = "resultTitle"
        detail_parts = [result.get("artistName"), result.get("collectionName")]
        detail = QLabel(" \u00b7 ".join(p for p in detail_parts if p))
        detail.object_name = "mutedText"
        for label in (title, detail):
            label.minimum_width = 0
            label.size_policy = QSizePolicy(
                QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred
            )
        text.add_widget(title)
        text.add_widget(detail)

        self.preview_button = QPushButton()
        self.preview_button.object_name = "secondaryButton"
        self.preview_button.fixed_size = QSize(40, 38)
        self.preview_button.cursor = QCursor(Qt.CursorShape.PointingHandCursor)
        self.preview_button.tool_tip = "Play 30-second preview"
        self.preview_button.accessible_name = (
            f"Preview {result.get('trackName') or 'track'}"
        )
        self.set_previewing(False)

        self.mix_button = QPushButton("Mix this preview")
        self.mix_button.object_name = "primaryButton"
        self.mix_button.cursor = QCursor(Qt.CursorShape.PointingHandCursor)

        layout.add_widget(self.artwork)
        layout.add_layout(text, 1)
        layout.add_widget(self.preview_button)
        layout.add_widget(self.mix_button)

    def set_previewing(self, playing: bool) -> None:
        pixmap = (
            QStyle.StandardPixmap.SP_MediaPause
            if playing
            else QStyle.StandardPixmap.SP_MediaPlay
        )
        self.preview_button.icon = self.style().standard_icon(pixmap)

    def set_artwork(self, pixmap: QPixmap) -> None:
        self.artwork.text = ""
        self.artwork.pixmap = pixmap.scaled(
            QSize(44, 44),
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )


class AlbumRow(QFrame):
    """One iTunes album: artwork, name, artist/year/count and a Songs button."""

    def __init__(self, album: dict) -> None:
        super().__init__()
        self.album = album
        self.object_name = "resultRow"
        self.set_fixed_height(64)

        layout = QHBoxLayout(self)
        layout.content_margins = 10, 8, 12, 8
        layout.spacing = 12

        self.artwork = QLabel("\u266b")
        self.artwork.object_name = "trackIcon"
        self.artwork.set_fixed_size(QSize(44, 44))
        self.artwork.alignment = Qt.AlignmentFlag.AlignCenter

        text = QVBoxLayout()
        text.spacing = 1
        title = QLabel(album.get("collectionName") or "Untitled album")
        title.object_name = "resultTitle"
        count = album.get("trackCount")
        detail_parts = [
            album.get("artistName"),
            album.get("year"),
            f"{count} songs" if count else None,
        ]
        detail = QLabel(" \u00b7 ".join(p for p in detail_parts if p))
        detail.object_name = "mutedText"
        for label in (title, detail):
            label.minimum_width = 0
            label.size_policy = QSizePolicy(
                QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred
            )
        text.add_widget(title)
        text.add_widget(detail)

        self.open_button = QPushButton("Songs \u203a")
        self.open_button.object_name = "secondaryButton"
        self.open_button.cursor = QCursor(Qt.CursorShape.PointingHandCursor)
        self.open_button.accessible_name = (
            f"Show songs on {album.get('collectionName') or 'album'}"
        )

        layout.add_widget(self.artwork)
        layout.add_layout(text, 1)
        layout.add_widget(self.open_button)

    set_artwork = ResultRow.set_artwork

    def set_selected(self, selected: bool) -> None:
        # Drives the QFrame#stemRow[selected="true"] rule in style.qss.
        self.set_property("selected", selected)
        self.style().unpolish(self)
        self.style().polish(self)


class ResultRow(QFrame):
    """One iTunes search result: artwork, title/artist, preview and mix buttons."""

    def __init__(self, result: dict) -> None:
        super().__init__()
        self.result = result
        self.object_name = "resultRow"
        self.set_fixed_height(64)

        layout = QHBoxLayout(self)
        layout.content_margins = 10, 8, 12, 8
        layout.spacing = 12

        self.artwork = QLabel("\u266b")
        self.artwork.object_name = "trackIcon"
        self.artwork.set_fixed_size(QSize(44, 44))
        self.artwork.alignment = Qt.AlignmentFlag.AlignCenter

        text = QVBoxLayout()
        text.spacing = 1
        number = f"{result['trackNumber']}. " if result.get("trackNumber") else ""
        title = QLabel(number + (result.get("trackName") or "Untitled"))
        title.object_name = "resultTitle"
        detail_parts = [result.get("artistName"), result.get("collectionName")]
        detail = QLabel(" \u00b7 ".join(p for p in detail_parts if p))
        detail.object_name = "mutedText"
        for label in (title, detail):
            label.minimum_width = 0
            label.size_policy = QSizePolicy(
                QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred
            )
        text.add_widget(title)
        text.add_widget(detail)

        self.preview_button = QPushButton()
        self.preview_button.object_name = "secondaryButton"
        self.preview_button.fixed_size = QSize(40, 38)
        self.preview_button.cursor = QCursor(Qt.CursorShape.PointingHandCursor)
        self.preview_button.tool_tip = "Play 30-second preview"
        self.preview_button.accessible_name = (
            f"Preview {result.get('trackName') or 'track'}"
        )
        self.set_previewing(False)

        self.mix_button = QPushButton("Mix this preview")
        self.mix_button.object_name = "primaryButton"
        self.mix_button.cursor = QCursor(Qt.CursorShape.PointingHandCursor)

        layout.add_widget(self.artwork)
        layout.add_layout(text, 1)
        layout.add_widget(self.preview_button)
        layout.add_widget(self.mix_button)

    def set_previewing(self, playing: bool) -> None:
        pixmap = (
            QStyle.StandardPixmap.SP_MediaPause
            if playing
            else QStyle.StandardPixmap.SP_MediaPlay
        )
        self.preview_button.icon = self.style().standard_icon(pixmap)

    def set_artwork(self, pixmap: QPixmap) -> None:
        self.artwork.text = ""
        self.artwork.pixmap = pixmap.scaled(
            QSize(44, 44),
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )


class AlbumRow(QFrame):
    """One iTunes album: artwork, name, artist/year/count and a Songs button."""

    def __init__(self, album: dict) -> None:
        super().__init__()
        self.album = album
        self.object_name = "resultRow"
        self.set_fixed_height(64)

        layout = QHBoxLayout(self)
        layout.content_margins = 10, 8, 12, 8
        layout.spacing = 12

        self.artwork = QLabel("\u266b")
        self.artwork.object_name = "trackIcon"
        self.artwork.set_fixed_size(QSize(44, 44))
        self.artwork.alignment = Qt.AlignmentFlag.AlignCenter

        text = QVBoxLayout()
        text.spacing = 1
        title = QLabel(album.get("collectionName") or "Untitled album")
        title.object_name = "resultTitle"
        count = album.get("trackCount")
        detail_parts = [
            album.get("artistName"),
            album.get("year"),
            f"{count} songs" if count else None,
        ]
        detail = QLabel(" \u00b7 ".join(p for p in detail_parts if p))
        detail.object_name = "mutedText"
        for label in (title, detail):
            label.minimum_width = 0
            label.size_policy = QSizePolicy(
                QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred
            )
        text.add_widget(title)
        text.add_widget(detail)

        self.open_button = QPushButton("Songs \u203a")
        self.open_button.object_name = "secondaryButton"
        self.open_button.cursor = QCursor(Qt.CursorShape.PointingHandCursor)
        self.open_button.accessible_name = (
            f"Show songs on {album.get('collectionName') or 'album'}"
        )

        layout.add_widget(self.artwork)
        layout.add_layout(text, 1)
        layout.add_widget(self.open_button)

    set_artwork = ResultRow.set_artwork


class MixerWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.window_title = "Stem Mixer"
        self.minimum_size = QSize(800, 0)
        self.resize(900, 650)
        self.track_path: Path | None = None
        self.stem_paths: dict[str, str] = {}
        self.output_dir = Path(tempfile.mkdtemp(prefix="stem-mixer-"))
        self.worker_thread: QThread | None = None
        self.worker: SeparationWorker | None = None
        self.stem_rows: dict[str, StemRow] = {}
        self.selected_stem: str | None = None
        self.selected_stem: str | None = None
        self.mix_path: Path | None = None

        self.playback_players: dict[str, QMediaPlayer] = {}
        self.playback_outputs: dict[str, QAudioOutput] = {}
        self.playback_master: QMediaPlayer | None = None

        # iTunes search + 30-second previews.
        self.itunes = ItunesClient(self)
        # These handlers are deliberately plain methods, not @Slot: PySide's
        # by-name slot lookup under snake_case/true_property recursed forever
        # on a network reply (stack-overflow crash), while plain callbacks
        # are invoked directly.
        self.itunes.results_ready.connect(self.show_search_results)
        self.itunes.album_ready.connect(self.show_album_tracks)
        self.itunes.search_failed.connect(self.search_failed)
        self.itunes.artwork_ready.connect(self.apply_artwork)
        self.itunes.downloaded.connect(self.preview_downloaded)
        self.itunes.download_failed.connect(self.preview_download_failed)
        self.result_rows: list[ResultRow] = []
        self.album_rows: list[AlbumRow] = []
        self.album_results: list[dict] = []
        self.open_album_id: int | None = None
        self.album_scroll_value = 0
        self.open_album_info: dict = {}
        self.previewing_row: ResultRow | None = None
        self.pending_preview: dict | None = None
        self.preview_player = QMediaPlayer(self)
        self.preview_output = QAudioOutput(self)
        self.preview_player.audio_output = self.preview_output
        self.preview_player.playbackStateChanged.connect(self.update_preview_icons)
        self.preview_player.errorOccurred.connect(self.preview_error)
        self.last_search_term = ""

        # iTunes search + 30-second previews.
        self.itunes = ItunesClient(self)
        # These handlers are deliberately plain methods, not @Slot: PySide's
        # by-name slot lookup under snake_case/true_property recursed forever
        # on a network reply (stack-overflow crash), while plain callbacks
        # are invoked directly.
        self.itunes.results_ready.connect(self.show_search_results)
        self.itunes.album_ready.connect(self.show_album_tracks)
        self.itunes.search_failed.connect(self.search_failed)
        self.itunes.artwork_ready.connect(self.apply_artwork)
        self.itunes.downloaded.connect(self.preview_downloaded)
        self.itunes.download_failed.connect(self.preview_download_failed)
        self.result_rows: list[ResultRow] = []
        self.album_rows: list[AlbumRow] = []
        self.album_results: list[dict] = []
        self.open_album_id: int | None = None
        self.album_scroll_value = 0
        self.open_album_info: dict = {}
        self.previewing_row: ResultRow | None = None
        self.pending_preview: dict | None = None
        self.preview_player = QMediaPlayer(self)
        self.preview_output = QAudioOutput(self)
        self.preview_player.audio_output = self.preview_output
        self.preview_player.playbackStateChanged.connect(self.update_preview_icons)
        self.preview_player.errorOccurred.connect(self.preview_error)
        self.last_search_term = ""

        # EQ visualizer: per-stem SoundFile handles read on a timer while playing.
        self.vis_files: dict[str, "sf.SoundFile"] = {}
        self.vis_sample_rate = 44100
        self.vis_window = 2048
        self.vis_timer = QTimer(self)
        self.vis_timer.interval = 33
        self.vis_timer.timeout.connect(self.update_spectrum)

        central_widget = QWidget()
        central_widget.object_name = "app"
        self.central_widget = central_widget
        layout = QVBoxLayout(central_widget)
        self.page_layout = layout
        layout.content_margins = (36, 30, 36, 24)
        layout.spacing = 22
        layout.size_constraint = QLayout.SizeConstraint.SetMinimumSize

        header = QHBoxLayout()
        title_block = QVBoxLayout()
        title_block.spacing = 2
        title = QLabel("Stem Mixer")
        title.object_name = "title"
        subtitle = QLabel("Shape the balance of every layer.")
        subtitle.object_name = "subtitle"
        title_block.add_widget(title)
        title_block.add_widget(subtitle)

        header.add_layout(title_block)
        header.add_stretch()
        self.back_button = QPushButton("Back to upload")
        self.back_button.object_name = "secondaryButton"
        self.back_button.icon = self.style().standard_icon(
            QStyle.StandardPixmap.SP_ArrowBack
        )
        self.back_button.cursor = QCursor(Qt.CursorShape.PointingHandCursor)
        self.back_button.clicked.connect(self.reset_to_upload)
        self.back_button.hide()

        self.save_button = QPushButton("Save mix")
        self.save_button.object_name = "primaryButton"
        self.save_button.icon = self.style().standard_icon(
            QStyle.StandardPixmap.SP_DialogSaveButton
        )
        self.save_button.cursor = QCursor(Qt.CursorShape.PointingHandCursor)
        self.save_button.clicked.connect(self.save_audio_track)
        self.save_button.hide()

        header.add_widget(self.back_button)
        header.add_widget(self.save_button)
        layout.add_layout(header)

        search_card = QFrame()
        search_card.object_name = "card"
        self.search_card = search_card
        search_card.size_policy = QSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed
        )
        search_layout = QVBoxLayout(search_card)
        search_layout.content_margins = (22, 18, 22, 18)
        search_layout.spacing = 12

        search_heading = QLabel("SEARCH ITUNES")
        search_heading.object_name = "sectionHeading"
        search_layout.add_widget(search_heading)

        search_row = QHBoxLayout()
        search_row.spacing = 10
        self.search_input = QLineEdit()
        self.search_input.object_name = "searchInput"
        self.search_input.placeholder_text = "Search for a song or artist"
        self.search_input.clear_button_enabled = True
        self.search_input.returnPressed.connect(self.run_search)
        self.search_button = QPushButton("Search")
        self.search_button.object_name = "secondaryButton"
        self.search_button.cursor = QCursor(Qt.CursorShape.PointingHandCursor)
        self.search_button.clicked.connect(self.run_search)
        search_row.add_widget(self.search_input, 1)
        search_row.add_widget(self.search_button)
        search_layout.add_layout(search_row)

        self.search_status = QLabel(
            "Play a 30-second preview, or mix it straight into stems."
        )
        self.search_status.object_name = "mutedText"
        search_layout.add_widget(self.search_status)

        # Results live in their own fixed-height scroll box so loading them
        # (and their artwork) never resizes the window.
        results_container = QWidget()
        results_container.object_name = "resultsContainer"
        self.results_layout = QVBoxLayout(results_container)
        self.results_layout.content_margins = (0, 0, 6, 0)
        self.results_layout.spacing = 6
        self.results_layout.add_stretch()
        self.results_scroll = QScrollArea()
        self.results_scroll.object_name = "resultsScroll"
        self.results_scroll.widget_resizable = True
        self.results_scroll.frame_shape = QFrame.Shape.NoFrame
        self.results_scroll.horizontal_scroll_bar_policy = (
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )
        self.results_scroll.set_fixed_height(340)
        self.results_scroll.set_widget(results_container)
        self.results_scroll.hide()
        search_layout.add_widget(self.results_scroll)
        layout.add_widget(search_card)

        search_card = QFrame()
        search_card.object_name = "card"
        self.search_card = search_card
        search_card.size_policy = QSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed
        )
        search_layout = QVBoxLayout(search_card)
        search_layout.content_margins = (22, 18, 22, 18)
        search_layout.spacing = 12

        search_heading = QLabel("SEARCH ITUNES")
        search_heading.object_name = "sectionHeading"
        search_layout.add_widget(search_heading)

        search_row = QHBoxLayout()
        search_row.spacing = 10
        self.search_input = QLineEdit()
        self.search_input.object_name = "searchInput"
        self.search_input.placeholder_text = "Search for a song or artist"
        self.search_input.clear_button_enabled = True
        self.search_input.returnPressed.connect(self.run_search)
        self.search_button = QPushButton("Search")
        self.search_button.object_name = "secondaryButton"
        self.search_button.cursor = QCursor(Qt.CursorShape.PointingHandCursor)
        self.search_button.clicked.connect(self.run_search)
        search_row.add_widget(self.search_input, 1)
        search_row.add_widget(self.search_button)
        search_layout.add_layout(search_row)

        self.search_status = QLabel(
            "Play a 30-second preview, or mix it straight into stems."
        )
        self.search_status.object_name = "mutedText"
        search_layout.add_widget(self.search_status)

        # Results live in their own fixed-height scroll box so loading them
        # (and their artwork) never resizes the window.
        results_container = QWidget()
        results_container.object_name = "resultsContainer"
        self.results_layout = QVBoxLayout(results_container)
        self.results_layout.content_margins = (0, 0, 6, 0)
        self.results_layout.spacing = 6
        self.results_layout.add_stretch()
        self.results_scroll = QScrollArea()
        self.results_scroll.object_name = "resultsScroll"
        self.results_scroll.widget_resizable = True
        self.results_scroll.frame_shape = QFrame.Shape.NoFrame
        self.results_scroll.horizontal_scroll_bar_policy = (
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )
        self.results_scroll.set_fixed_height(340)
        self.results_scroll.set_widget(results_container)
        self.results_scroll.hide()
        search_layout.add_widget(self.results_scroll)
        layout.add_widget(search_card)

        source_card = QFrame()
        source_card.object_name = "card"
        source_layout = QVBoxLayout(source_card)
        source_layout.content_margins = (22, 18, 22, 18)
        source_layout.spacing = 14
        source_card.size_policy = QSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

        source_heading = QLabel("SOURCE TRACK")
        source_heading.object_name = "sectionHeading"
        source_layout.add_widget(source_heading)

        source_row = QHBoxLayout()
        source_row.spacing = 14

        self.track_icon = QLabel("\u266b")
        self.track_icon.object_name = "trackIcon"
        self.track_icon.set_fixed_size(QSize(44, 44))
        self.track_icon.alignment = Qt.AlignmentFlag.AlignCenter

        track_text = QVBoxLayout()
        track_text.spacing = 2
        self.track_label = QLabel("No track selected")
        self.track_label.object_name = "trackLabel"
        self.track_label.minimum_width = 0
        self.track_label.text_interaction_flags = Qt.TextInteractionFlag.TextSelectableByMouse
        self.track_detail = QLabel(
            "Supported formats: WAV, MP3, FLAC, M4A, OGG"
        )
        self.track_detail.object_name = "mutedText"
        track_text.add_widget(self.track_label)
        track_text.add_widget(self.track_detail)

        self.upload_button = QPushButton("Choose audio file")
        self.upload_button.object_name = "primaryButton"
        self.upload_button.cursor = QCursor(Qt.CursorShape.PointingHandCursor)
        self.upload_button.clicked.connect(self.choose_track)

        self.status_pill = QLabel("\u25cf  Stems ready")
        self.status_pill.object_name = "statusPill"
        self.status_pill.hide()

        source_row.add_widget(self.track_icon)
        source_row.add_layout(track_text, 1)
        source_row.add_widget(self.status_pill)
        source_row.add_widget(self.upload_button)
        source_layout.add_layout(source_row)

        self.separation_progress = QProgressBar()
        self.separation_progress.object_name = "separationProgress"
        self.separation_progress.set_range(0, 0)
        self.separation_progress.is_text_visible = False
        self.separation_progress.fixed_height = 7
        self.separation_progress.hide()
        source_layout.add_widget(self.separation_progress)
        layout.add_widget(source_card)

        self.stems_header = QHBoxLayout()
        self.stems_title = QLabel("STEMS")
        self.stems_title.object_name = "sectionHeading"
        self.stems_header.add_widget(self.stems_title)
        self.stems_header.add_stretch()
        self.separate_button = QPushButton("Separate stems")
        self.separate_button.object_name = "secondaryButton"
        self.separate_button.cursor = QCursor(Qt.CursorShape.PointingHandCursor)
        self.separate_button.clicked.connect(self.separate_stems)
        self.separate_button.hide()
        self.stems_header.add_widget(self.separate_button)
        self.reset_button = QPushButton("Reset all")
        self.reset_button.object_name = "linkButton"
        self.reset_button.cursor = QCursor(Qt.CursorShape.PointingHandCursor)
        self.reset_button.clicked.connect(self.reset_all_stems)
        self.reset_button.hide()
        self.stems_header.add_widget(self.reset_button)
        layout.add_layout(self.stems_header)

        stems_card = QFrame()
        stems_card.object_name = "card"
        self.stems_card = stems_card
        stems_layout = QVBoxLayout(stems_card)
        stems_layout.content_margins = (14, 8, 14, 8)
        stems_layout.spacing = 8

        for stem_name, key, accent in (
            ("Vocals", "vocals", "#f0a36b"),
            ("Drums", "drums", "#e7c56e"),
            ("Bass", "bass", "#75c7a1"),
            ("Guitar", "guitar", "#d28bea"),
            ("Piano", "piano", "#e58aa8"),
            ("Other", "other", "#8bacee"),
        ):
            row = StemRow(stem_name, accent)
            # Live playback volume only; the full mix file is rendered on save.
            row.slider.valueChanged.connect(self.update_playback_volumes)
            row.mute_button.toggled.connect(self.update_playback_volumes)
            row.solo_button.toggled.connect(self.update_playback_volumes)
            self.stem_rows[key] = row
            stems_layout.add_widget(row)
        layout.add_widget(stems_card)

        self.visualizer_title = QLabel("EQ VISUALIZER")
        self.visualizer_title.object_name = "sectionHeading"
        layout.add_widget(self.visualizer_title)

        self.spectrum = SpectrumView()
        layout.add_widget(self.spectrum)

        self.visualizer_legend = QLabel(
            "Each color is a stem at its current volume · white line is the full mix · muted stems drop out"
        )
        self.visualizer_legend.object_name = "mutedText"
        layout.add_widget(self.visualizer_legend)

        self.playback_row = QHBoxLayout()
        self.playback_row.spacing = 12

        self.play_button = QPushButton()
        self.play_button.object_name = "playButton"
        self.play_button.icon = self.style().standard_icon(
            QStyle.StandardPixmap.SP_MediaPlay
        )
        self.play_button.icon_size = QSize(22, 22)
        self.play_button.fixed_size = QSize(48, 48)
        self.play_button.accessible_name = "Play mix"
        self.play_button.tool_tip = "Play / pause mix"
        self.play_button.cursor = QCursor(Qt.CursorShape.PointingHandCursor)
        self.play_button.clicked.connect(self.toggle_play)

        self.stop_button = QPushButton()
        self.stop_button.object_name = "secondaryButton"
        self.stop_button.icon = self.style().standard_icon(
            QStyle.StandardPixmap.SP_MediaStop
        )
        self.stop_button.icon_size = QSize(18, 18)
        self.stop_button.fixed_size = QSize(44, 44)
        self.stop_button.accessible_name = "Stop mix"
        self.stop_button.tool_tip = "Stop mix"
        self.stop_button.cursor = QCursor(Qt.CursorShape.PointingHandCursor)
        self.stop_button.clicked.connect(self.stop_mix)

        self.repeat_button = QPushButton()
        self.repeat_button.object_name = "repeatButton"
        self.repeat_button.checkable = True
        self.repeat_button.icon = self.style().standard_icon(
            QStyle.StandardPixmap.SP_BrowserReload
        )
        self.repeat_button.icon_size = QSize(18, 18)
        self.repeat_button.fixed_size = QSize(44, 44)
        self.repeat_button.accessible_name = "Repeat"
        self.repeat_button.tool_tip = "Repeat the song (R)"
        self.repeat_button.cursor = QCursor(Qt.CursorShape.PointingHandCursor)
        self.repeat_button.toggled.connect(self.repeat_toggled)

        self.repeat_button = QPushButton()
        self.repeat_button.object_name = "repeatButton"
        self.repeat_button.checkable = True
        self.repeat_button.icon = self.style().standard_icon(
            QStyle.StandardPixmap.SP_BrowserReload
        )
        self.repeat_button.icon_size = QSize(18, 18)
        self.repeat_button.fixed_size = QSize(44, 44)
        self.repeat_button.accessible_name = "Repeat"
        self.repeat_button.tool_tip = "Repeat the song (R)"
        self.repeat_button.cursor = QCursor(Qt.CursorShape.PointingHandCursor)
        self.repeat_button.toggled.connect(self.repeat_toggled)

        self.elapsed_label = QLabel("0:00")
        self.elapsed_label.object_name = "mutedText"
        self.elapsed_label.fixed_width = 42

        self.position_slider = SeekSlider(Qt.Orientation.Horizontal)
        self.position_slider.object_name = "scrubber"
        self.position_slider.set_range(0, 0)
        self.position_slider.cursor = QCursor(Qt.CursorShape.PointingHandCursor)
        self.position_slider.accessible_name = "Mix playback position"
        self.position_slider.sliderMoved.connect(self.seek_mix)
        self.position_slider.sliderReleased.connect(
            lambda: self.seek_mix(self.position_slider.value)
        )

        self.duration_label = QLabel("0:00")
        self.duration_label.object_name = "mutedText"
        self.duration_label.fixed_width = 42

        self.volume_icon = QLabel()
        self.volume_icon.pixmap = self.style().standard_icon(
            QStyle.StandardPixmap.SP_MediaVolume
        ).pixmap(QSize(18, 18))

        self.master_slider = VolumeSlider(Qt.Orientation.Horizontal)
        self.master_slider.object_name = "masterSlider"
        self.master_slider.set_range(0, 100)
        self.master_slider.value = 100
        self.master_slider.fixed_width = 120
        self.master_slider.cursor = QCursor(Qt.CursorShape.PointingHandCursor)
        self.master_slider.accessible_name = "Master volume"
        self.master_slider.style_sheet = """
            QSlider::groove:horizontal {
                height: 4px; border-radius: 2px; background: #343b45;
            }
            QSlider::sub-page:horizontal {
                height: 4px; border-radius: 2px; background: #9aa4ae;
            }
            QSlider::handle:horizontal {
                width: 13px; height: 13px; margin: -5px 0;
                border-radius: 6px; background: #f2f4f7;
            }
        """
        self.master_slider.valueChanged.connect(self.update_playback_volumes)

        # Keyboard shortcuts (Space, arrows, stem keys...) are all set up in
        # install_shortcuts(); registering a key twice makes Qt ignore both.

        self.set_playback_controls_enabled(False)

        self.playback_row.add_widget(self.play_button)
        self.playback_row.add_widget(self.stop_button)
        self.playback_row.add_widget(self.repeat_button)
        self.playback_row.add_widget(self.repeat_button)
        self.playback_row.add_widget(self.elapsed_label)
        self.playback_row.add_widget(self.position_slider, 1)
        self.playback_row.add_widget(self.duration_label)
        self.playback_row.add_widget(self.volume_icon)
        self.playback_row.add_widget(self.master_slider)
        layout.add_layout(self.playback_row)

        self.footer = QLabel("Upload a track to get started")
        self.footer.object_name = "footer"
        self.footer.alignment = Qt.AlignmentFlag.AlignCenter
        layout.add_widget(self.footer)
        layout.add_stretch()

        # Wrap the whole page so nothing is clipped on shorter screens.
        self.page_scroll = QScrollArea()
        self.page_scroll.object_name = "pageScroll"
        self.page_scroll.widget_resizable = True
        self.page_scroll.frame_shape = QFrame.Shape.NoFrame
        self.page_scroll.set_widget(central_widget)
        self.set_central_widget(self.page_scroll)

        self.style_sheet = STYLE_PATH.read_text(encoding='utf-8')
        self.set_mixer_content_visible(False)
        self.install_shortcuts()
        self.install_shortcuts()


    def choose_track(self) -> None:
        file_path, _ = QFileDialog.get_open_file_name(
            self,
            "Choose an audio track",
            "",
            "Audio files (*.wav *.mp3 *.flac *.m4a *.ogg);;All files (*)",
        )
        if not file_path:
            return

        problem = probe_audio(Path(file_path))
        if problem:
            QMessageBox.warning(self, "Can't use this file", problem)
            return

        self.load_track(Path(file_path), Path(file_path).name, str(file_path))

    def load_track(self, path: Path, title: str, detail: str) -> None:
        self.stop_preview()
        self.track_path = path
        problem = probe_audio(Path(file_path))
        if problem:
            QMessageBox.warning(self, "Can't use this file", problem)
            return

        self.load_track(Path(file_path), Path(file_path).name, str(file_path))

    def load_track(self, path: Path, title: str, detail: str) -> None:
        self.stop_preview()
        self.track_path = path
        self.stem_paths.clear()
        self.mix_path = None
        self.stop_playback_players()
        self.close_vis_files()
        self.position_slider.set_range(0, 0)
        self.elapsed_label.text = "0:00"
        self.duration_label.text = "0:00"
        self.set_playback_controls_enabled(False)
        self.set_mixer_content_visible(False)
        self.back_button.visible = True
        self.upload_button.visible = True
        self.upload_button.enabled = True
        self.status_pill.visible = False
        self.separate_button.visible = True
        self.separate_button.enabled = True
        self.separation_progress.visible = False
        self.track_label.text = title
        self.track_detail.text = detail
        self.track_label.text = title
        self.track_detail.text = detail
        self.footer.text = "Separate the stems to start mixing."
        self.status_bar().show_message(f"Selected {title}")
        self.status_bar().show_message(f"Selected {title}")


    def separate_stems(self) -> None:
        if not self.track_path:
            QMessageBox.warning(
                self, "No track selected", "Choose an audio file first."
            )
            return

        if self.worker_thread is not None:
            return

        self.stop_preview()
        self.set_search_enabled(False)
        self.stop_preview()
        self.set_search_enabled(False)
        self.separate_button.enabled = False
        self.upload_button.enabled = False
        self.separate_button.visible = False
        self.separation_progress.visible = True
        self.track_detail.text = "Separating with Demucs… this may take a few minutes."
        self.status_bar().show_message("Separating stems…")

        self.worker_thread = QThread(self)
        self.worker = SeparationWorker(self.track_path, self.output_dir)
        self.worker.move_to_thread(self.worker_thread)
        self.worker_thread.started.connect(self.worker.run)
        self.worker.finished.connect(self.separation_finished)
        self.worker.failed.connect(self.separation_failed)
        self.worker.finished.connect(self.worker_thread.quit)
        self.worker.failed.connect(self.worker_thread.quit)
        self.worker_thread.finished.connect(self.thread_finished)
        self.worker_thread.start()

    @Slot()
    def thread_finished(self) -> None:
        if self.worker_thread:
            self.worker_thread.delete_later()

        self.worker_thread = None
        self.worker = None
        self.set_search_enabled(True)
        self.set_search_enabled(True)


    @Slot(dict)
    def separation_finished(self, stem_paths: dict[str, str]) -> None:
        self.stem_paths = stem_paths
        self.separation_progress.visible = False
        self.set_mixer_content_visible(True)
        self.separate_button.visible = False
        self.upload_button.visible = False
        self.upload_button.enabled = True
        self.status_pill.visible = True
        fmt = "WAV"
        if self.track_path and self.track_path.suffix:
            fmt = self.track_path.suffix.lstrip(".").upper()
        self.track_detail.text = f"{len(stem_paths)} stems · {fmt}"
        self.footer.text = KEY_HINT
        self.footer.text = KEY_HINT
        self.status_bar().show_message("Stems ready")
        self.open_vis_files()
        self.set_playback_controls_enabled(True)


    @Slot(str)
    def separation_failed(self, message: str) -> None:
        self.separation_progress.visible = False
        self.set_mixer_content_visible(False)
        self.upload_button.visible = True
        self.upload_button.enabled = True
        self.status_pill.visible = False
        self.separate_button.enabled = True
        self.separate_button.visible = True
        self.track_detail.text = str(self.track_path)
        self.status_bar().show_message("Stem separation failed")
        box = QMessageBox(self)
        box.icon = QMessageBox.Icon.Critical
        box.window_title = "Stem separation failed"
        box.text = "This track couldn't be separated."
        box.informative_text = (
            "The file may be damaged, DRM-protected or in an unsupported "
            "format. Try a different file."
        )
        box.detailed_text = message
        box.exec()
        box = QMessageBox(self)
        box.icon = QMessageBox.Icon.Critical
        box.window_title = "Stem separation failed"
        box.text = "This track couldn't be separated."
        box.informative_text = (
            "The file may be damaged, DRM-protected or in an unsupported "
            "format. Try a different file."
        )
        box.detailed_text = message
        box.exec()


    def save_audio_track(self) -> None:
        if not self.stem_paths:
            QMessageBox.warning(
                self, "Nothing to save", "Separate a track's stems first."
            )
            return

        # Make sure the latest slider/mute settings are baked into the mix.
        self.render_mix()
        if not self.mix_path or not self.mix_path.exists():
            QMessageBox.critical(
                self, "Save failed", "The mix could not be rendered."
            )
            return

        suggested = "mix.wav"
        if self.track_path:
            suggested = f"{self.track_path.stem}-mix.wav"

        file_path, _ = QFileDialog.get_save_file_name(
            self,
            "Save audio track",
            suggested,
            "WAV audio (*.wav);;All files (*)",
        )
        if not file_path:
            return

        destination = Path(file_path)
        if destination.suffix.lower() != ".wav":
            destination = destination.with_suffix(".wav")

        try:
            shutil.copyfile(self.mix_path, destination)
        except OSError as exc:
            QMessageBox.critical(
                self, "Save failed", f"Could not save the track.\n\n{exc}"
            )
            return

        self.status_bar().show_message(f"Saved {destination.name}")


    def render_mix(self) -> None:
        if not self.stem_paths:
            return

        try:
            arrays: list[np.ndarray] = []
            sample_rate = 44100
            max_length = 0
            channels = 2

            for key in ("vocals", "drums", "bass", "guitar", "piano", "other"):
                path = self.stem_paths.get(key)
                if not path:
                    continue

                audio, sample_rate = sf.read(
                    path, always_2d=True, dtype="float32"
                )
                gain = self.stem_gain(key)
                arrays.append(audio * gain)
                max_length = max(max_length, len(audio))
                channels = max(channels, audio.shape[1])

            if not arrays:
                return

            mix = np.zeros((max_length, channels), dtype=np.float32)

            for audio in arrays:
                if audio.shape[1] == 1 and channels == 2:
                    audio = np.repeat(audio, 2, axis=1)

                mix[: len(audio), : audio.shape[1]] += audio

            mix = np.clip(mix, -1.0, 1.0)
            self.mix_path = self.output_dir / "current-mix.wav"
            sf.write(self.mix_path, mix, sample_rate)

        except Exception as exc:
            self.status_bar().show_message(f"Could not update mix: {exc}")


    def set_mixer_content_visible(self, visible: bool) -> None:
        for widget in (
            self.stems_title,
            self.save_button,
            self.reset_button,
            self.stems_card,
            self.visualizer_title,
            self.spectrum,
            self.visualizer_legend,
            self.elapsed_label,
            self.position_slider,
            self.duration_label,
            self.play_button,
            self.stop_button,
            self.repeat_button,
            self.repeat_button,
            self.volume_icon,
            self.master_slider,
        ):
            widget.visible = visible
        self.search_card.visible = not visible
        self.search_card.visible = not visible

        self.fit_to_content()


    def any_soloed(self) -> bool:
        return any(row.solo_button.checked for row in self.stem_rows.values())


    def stem_gain(self, key: str) -> float:
        row = self.stem_rows[key]
        if row.mute_button.checked:
            return 0.0
        if self.any_soloed() and not row.solo_button.checked:
            return 0.0
        return row.slider.value / 100


    def effective_volume(self, key: str) -> float:
        return self.stem_gain(key) * (self.master_slider.value / 100)


    @Slot()
    def update_playback_volumes(self) -> None:
        for key, output in self.playback_outputs.items():
            output.set_volume(self.effective_volume(key))


    @Slot()
    def reset_all_stems(self) -> None:
        for row in self.stem_rows.values():
            row.mute_button.checked = False
            row.solo_button.checked = False
            row.slider.value = 100
            row.refresh_label()
        self.update_playback_volumes()


    def stop_playback_players(self) -> None:
        for player in self.playback_players.values():
            player.stop()


    def open_vis_files(self) -> None:
        self.close_vis_files()
        for key in ("vocals", "drums", "bass", "guitar", "piano", "other"):
            path = self.stem_paths.get(key)
            if not path:
                continue
            try:
                handle = sf.SoundFile(path)
            except Exception:
                continue
            self.vis_files[key] = handle
            self.vis_sample_rate = handle.samplerate


    def close_vis_files(self) -> None:
        self.vis_timer.stop()
        for handle in self.vis_files.values():
            try:
                handle.close()
            except Exception:
                pass
        self.vis_files.clear()
        self.spectrum.clear()


    @Slot()
    def update_spectrum(self) -> None:
        master = self.playback_master
        if master is None or not self.vis_files:
            return

        n = self.vis_window
        sr = self.vis_sample_rate
        idx = int(master.position / 1000 * sr)

        stems_db: dict[str, np.ndarray] = {}
        mix: np.ndarray | None = None

        for key, handle in self.vis_files.items():
            gain = self.effective_volume(key)
            if gain <= 0:
                continue
            if idx < 0 or idx >= handle.frames:
                continue
            try:
                handle.seek(idx)
                data = handle.read(n, dtype="float32", always_2d=True)
            except Exception:
                continue
            if len(data) == 0:
                continue
            if len(data) < n:
                data = np.pad(data, ((0, n - len(data)), (0, 0)))

            chunk = data * gain
            stems_db[key] = spectrum_db(chunk, sr)
            mix = chunk if mix is None else mix + chunk

        mix_db = None if mix is None else spectrum_db(mix, sr)
        self.spectrum.set_spectra(stems_db, mix_db)


    def ensure_playback_player(self, key: str, path: str) -> QMediaPlayer:
        player = self.playback_players.get(key)

        if player is None:
            player = QMediaPlayer(self)
            output = QAudioOutput(self)
            player.audio_output = output
            self.playback_players[key] = player
            self.playback_outputs[key] = output

            if self.playback_master is None:
                self.playback_master = player
                player.positionChanged.connect(self.update_playback_position)
                player.durationChanged.connect(self.update_playback_duration)
                player.playbackStateChanged.connect(self.update_play_icon)
                player.mediaStatusChanged.connect(self.handle_media_status)
                player.mediaStatusChanged.connect(self.handle_media_status)

        source = QUrl.from_local_file(path)

        if player.source != source:
            player.set_source(source)

        self.playback_outputs[key].set_volume(self.effective_volume(key))
        return player


    def reset_to_upload(self) -> None:
        self.select_stem(None)
        self.stop_preview()
        self.select_stem(None)
        self.stop_preview()
        self.stop_playback_players()
        self.close_vis_files()
        self.track_path = None
        self.stem_paths.clear()
        self.mix_path = None
        self.position_slider.set_range(0, 0)
        self.elapsed_label.text = "0:00"
        self.duration_label.text = "0:00"
        self.track_label.text = "No track selected"
        self.track_detail.text = "Supported formats: WAV, MP3, FLAC, M4A, OGG"
        self.separation_progress.visible = False
        self.set_mixer_content_visible(False)
        self.set_playback_controls_enabled(False)
        self.back_button.visible = False
        self.separate_button.visible = False
        self.status_pill.visible = False
        self.upload_button.visible = True
        self.upload_button.enabled = True
        self.footer.text = "Upload a track to get started"
        self.status_bar().show_message("Upload a track to get started")


    @staticmethod
    def format_duration(milliseconds: int) -> str:
        total_seconds = max(0, milliseconds // 1000)
        minutes, seconds = divmod(total_seconds, 60)
        return f"{minutes}:{seconds:02d}"


    def set_playback_controls_enabled(self, enabled: bool) -> None:
        self.play_button.enabled = enabled
        self.stop_button.enabled = enabled
        self.repeat_button.enabled = enabled
        self.repeat_button.enabled = enabled
        self.position_slider.enabled = enabled
        self.master_slider.enabled = enabled
        # Shortcuts check play_button.enabled in run_transport_shortcut().


    def toggle_play(self) -> None:
        master = self.playback_master
        if (
            master is not None
            and master.playback_state
            == QMediaPlayer.PlaybackState.PlayingState
        ):
            self.pause_mix()
        else:
            self.play_mix()


    @Slot()
    def update_play_icon(self, *args) -> None:
        playing = (
            self.playback_master is not None
            and self.playback_master.playback_state
            == QMediaPlayer.PlaybackState.PlayingState
        )
        pixmap = (
            QStyle.StandardPixmap.SP_MediaPause
            if playing
            else QStyle.StandardPixmap.SP_MediaPlay
        )
        self.play_button.icon = self.style().standard_icon(pixmap)

        if playing and self.vis_files:
            self.vis_timer.start()
        else:
            self.vis_timer.stop()


    @Slot(int)
    def update_playback_position(self, position: int) -> None:
        if self.position_slider.slider_down:
            return
        self.position_slider.set_value(position)
        self.elapsed_label.text = self.format_duration(position)


    @Slot(int)
    def update_playback_duration(self, duration: int) -> None:
        self.position_slider.set_range(0, max(0, duration))
        self.duration_label.text = self.format_duration(duration)


    @Slot(int)
    def seek_mix(self, position: int) -> None:
        position = max(0, min(position, self.position_slider.maximum))
        self.position_slider.set_value(position)
        self.elapsed_label.text = self.format_duration(position)
        for player in self.playback_players.values():
            player.position = position
        self.elapsed_label.text = self.format_duration(position)

    def seek_by(self, delta_ms: int) -> None:
        duration = self.position_slider.maximum
        position = max(0, min(duration, self.position_slider.value + delta_ms))
        self.position_slider.value = position
        self.seek_mix(position)
        self.elapsed_label.text = self.format_duration(position)

    def seek_by(self, delta_ms: int) -> None:
        duration = self.position_slider.maximum
        position = max(0, min(duration, self.position_slider.value + delta_ms))
        self.position_slider.value = position
        self.seek_mix(position)


    def play_mix(self) -> None:
        if self.stem_paths:
            self.stop_preview()
            self.stop_preview()
            position = self.position_slider.value
            duration = self.position_slider.maximum

            if duration and position >= duration:
                position = 0

            players = []

            for key, path in self.stem_paths.items():
                player = self.ensure_playback_player(key, path)
                player.set_position(position)
                players.append(player)

            self.update_playback_volumes()

            for player in players:
                player.play()

            if self.vis_files:
                self.vis_timer.start()

        else:
            self.status_bar().show_message(
                "Choose a track and separate its stems before playing the mix."
            )


    def pause_mix(self) -> None:
        for player in self.playback_players.values():
            player.pause()
        self.vis_timer.stop()


    def stop_mix(self) -> None:
        self.stop_playback_players()
        self.position_slider.set_value(0)
        self.vis_timer.stop()
        self.spectrum.clear()

    # -- keyboard + media keys ---------------------------------------------
    def install_shortcuts(self) -> None:
        bindings = (
            (Qt.Key.Key_Space, self.toggle_play),
            (Qt.Key.Key_MediaTogglePlayPause, self.toggle_play),
            (Qt.Key.Key_MediaPlay, self.play_mix),
            (Qt.Key.Key_MediaPause, self.pause_mix),
            (Qt.Key.Key_MediaStop, self.stop_mix),
            (Qt.Key.Key_Escape, self.escape_pressed),
            (Qt.Key.Key_Left, lambda: self.arrow_pressed(-1)),
            (Qt.Key.Key_Right, lambda: self.arrow_pressed(1)),
            (Qt.Key.Key_S, self.solo_selected),
            (Qt.Key.Key_M, self.mute_selected),
            (Qt.Key.Key_R, self.repeat_button.toggle),
            (Qt.Key.Key_MediaPrevious, lambda: self.seek_by(-SEEK_STEP_MS)),
            (Qt.Key.Key_MediaNext, lambda: self.seek_by(SEEK_STEP_MS)),
            (Qt.Key.Key_Home, lambda: self.seek_by(-self.position_slider.maximum)),
        ) + tuple(
            (key, lambda stem=stem: self.select_stem(stem))
            for key, stem in STEM_HOTKEYS.items()
        )
        self.shortcuts: list[QShortcut] = []
        for key, action in bindings:
            shortcut = QShortcut(QKeySequence(key), self)
            shortcut.context = Qt.ShortcutContext.WindowShortcut
            shortcut.activated.connect(
                lambda action=action: self.run_transport_shortcut(action)
            )
            self.shortcuts.append(shortcut)

    def run_transport_shortcut(self, action) -> None:
        # Keep typing in the search box (spaces, arrows) working normally,
        # and ignore transport keys until a mix is loaded.
        if self.search_input.focus or not self.play_button.enabled:
            return
        action()

    def select_stem(self, key: str | None) -> None:
        # Pressing the same letter again deselects it.
        if key == self.selected_stem:
            key = None
        self.selected_stem = key
        for stem_key, row in self.stem_rows.items():
            row.set_selected(stem_key == key)
        if key is None:
            self.status_bar().show_message("No stem selected \u00b7 \u2190/\u2192 seek 5s")
        else:
            name = key.capitalize()
            self.status_bar().show_message(
                f"{name} selected \u00b7 \u2190/\u2192 volume \u00b7 S solo \u00b7 M mute"
            )

    def arrow_pressed(self, direction: int) -> None:
        if self.selected_stem is None:
            self.seek_by(direction * SEEK_STEP_MS)
            return
        slider = self.stem_rows[self.selected_stem].slider
        slider.value = max(0, min(100, slider.value + direction * VOLUME_STEP))

    def solo_selected(self) -> None:
        if self.selected_stem is None:
            self.status_bar().show_message("Select a stem first (V D B G P O)")
            return
        self.stem_rows[self.selected_stem].solo_button.toggle()

    def mute_selected(self) -> None:
        if self.selected_stem is None:
            self.status_bar().show_message("Select a stem first (V D B G P O)")
            return
        self.stem_rows[self.selected_stem].mute_button.toggle()

    def escape_pressed(self) -> None:
        if self.selected_stem is not None:
            self.select_stem(None)
        else:
            self.stop_mix()

    def repeat_toggled(self, on: bool) -> None:
        self.status_bar().show_message("Repeat on" if on else "Repeat off")

    def handle_media_status(self, status) -> None:
        if (
            status == QMediaPlayer.MediaStatus.EndOfMedia
            and self.repeat_button.checked
            and self.stem_paths
        ):
            # Restart every stem together so they stay in sync.
            for player in self.playback_players.values():
                player.set_position(0)
            self.position_slider.value = 0
            for player in self.playback_players.values():
                player.play()
            if self.vis_files:
                self.vis_timer.start()

    # -- iTunes search -----------------------------------------------------
    def set_search_enabled(self, enabled: bool) -> None:
        self.search_input.enabled = enabled
        self.search_button.enabled = enabled
        for row in self.result_rows:
            row.mix_button.enabled = enabled

    def run_search(self) -> None:
        term = self.search_input.text.strip()
        if not term:
            return
        # Pressing Search/Return again for the same term would only rebuild
        # the same list, so leave what's on screen alone.
        if term == self.last_search_term and self.results_scroll.visible:
            if self.open_album_id is not None and self.album_results:
                self.back_to_albums()  # same search from a song list: show its albums
            return
        self.last_search_term = term
        self.search_status.text = f"Searching for \u201c{term}\u201d\u2026"
        self.itunes.search(term)

    def clear_results(self) -> None:
        self.stop_preview()
        for row in self.result_rows + self.album_rows:
            self.results_layout.remove_widget(row)
            row.delete_later()
        self.result_rows.clear()
        self.album_rows.clear()
        # Remove anything else (album header) but keep the trailing stretch.
        while self.results_layout.count() > 1:
            item = self.results_layout.take_at(0)
            if item.widget() is not None:
                item.widget().delete_later()

    def add_result_widget(self, widget: QWidget) -> None:
        # Insert above the trailing stretch so rows stay packed at the top.
        self.results_layout.insert_widget(self.results_layout.count() - 1, widget)

    def set_results_visible(self, visible: bool) -> None:
        # Only the first show/hide changes the window size; refilling the
        # list afterwards happens inside the fixed-height scroll box.
        if self.results_scroll.visible != visible:
            self.results_scroll.visible = visible
            self.fit_to_content()

    def show_search_results(self, albums: list) -> None:
        self.album_results = albums
        self.open_album_id = None
        self.album_scroll_value = 0
        if not albums:
            self.clear_results()
            self.search_status.text = "No albums matched that search."
            self.set_results_visible(False)
            return
        self.render_albums()

    def render_albums(self) -> None:
        self.clear_results()
        albums = self.album_results
        self.search_status.text = (
            f"{len(albums)} album{'s' if len(albums) != 1 else ''} "
            "\u00b7 pick one to see its songs"
        )
        for album in albums:
            row = AlbumRow(album)
            row.open_button.clicked.connect(
                lambda _=False, album=album: self.open_album(album)
            )
            self.album_rows.append(row)
            self.add_result_widget(row)
            self.itunes.fetch_artwork(album.get("artworkUrl100") or "")
        self.set_results_visible(True)

    def open_album(self, album: dict) -> None:
        self.album_scroll_value = self.results_scroll.vertical_scroll_bar().value
        self.open_album_id = album["collectionId"]
        self.open_album_info = album
        self.search_status.text = (
            f"Loading songs from \u201c{album.get('collectionName')}\u201d\u2026"
        )
        self.itunes.lookup_album(album["collectionId"])

    def show_album_tracks(self, collection_id: int, tracks: list) -> None:
        if collection_id != self.open_album_id:
            return  # the user moved on before this reply arrived
        album = self.open_album_info
        self.clear_results()

        header = QWidget()
        header_layout = QHBoxLayout(header)
        header_layout.content_margins = (0, 0, 0, 2)
        back = QPushButton("\u2190 Albums")
        back.object_name = "linkButton"
        back.cursor = QCursor(Qt.CursorShape.PointingHandCursor)
        back.clicked.connect(self.back_to_albums)
        name = QLabel(album.get("collectionName") or "")
        name.object_name = "resultTitle"
        name.minimum_width = 0
        name.size_policy = QSizePolicy(
            QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred
        )
        header_layout.add_widget(back)
        header_layout.add_widget(name, 1)
        self.add_result_widget(header)

        if not tracks:
            self.search_status.text = "No previews are available for this album."
        else:
            self.search_status.text = (
                f"{len(tracks)} song{'s' if len(tracks) != 1 else ''} with previews "
                "\u00b7 click \u25b6 to preview"
            )
        art = album.get("artworkUrl100") or ""
        for track in tracks:
            track.setdefault("artworkUrl100", art)
            row = ResultRow(track)
            row.preview_button.clicked.connect(
                lambda _=False, row=row: self.toggle_preview(row)
            )
            row.mix_button.clicked.connect(
                lambda _=False, row=row: self.mix_preview(row.result)
            )
            row.mix_button.enabled = self.worker_thread is None
            self.result_rows.append(row)
            self.add_result_widget(row)
            self.itunes.fetch_artwork(track.get("artworkUrl100") or art)
        self.results_scroll.vertical_scroll_bar().value = 0
        self.set_results_visible(True)

    def back_to_albums(self) -> None:
        self.open_album_id = None
        self.render_albums()
        # Restore where the user was once the rebuilt list has been laid out.
        QTimer.single_shot(
            0,
            lambda: setattr(
                self.results_scroll.vertical_scroll_bar(),
                "value",
                self.album_scroll_value,
            ),
        )

    def search_failed(self, message: str) -> None:
        self.last_search_term = ""  # let the user retry the same term
        self.search_status.text = "Search failed \u2014 check your internet connection."
        self.status_bar().show_message(f"iTunes search failed: {message}")

    def apply_artwork(self, url: str, pixmap: QPixmap) -> None:
        # Covers that arrive after their rows were replaced match nothing.
        for row in self.album_rows:
            if row.album.get("artworkUrl100") == url:
                row.set_artwork(pixmap)
        for row in self.result_rows:
            if row.result.get("artworkUrl100") == url:
                row.set_artwork(pixmap)

    def toggle_preview(self, row: ResultRow) -> None:
        playing = (
            self.preview_player.playback_state
            == QMediaPlayer.PlaybackState.PlayingState
        )
        if self.previewing_row is row and playing:
            self.preview_player.pause()
            return
        if self.previewing_row is not row:
            self.previewing_row = row
            self.preview_player.set_source(QUrl(row.result["previewUrl"]))
        self.pause_mix()
        self.preview_player.play()

    def stop_preview(self) -> None:
        self.preview_player.stop()
        self.previewing_row = None
        self.update_preview_icons()

    def update_preview_icons(self, *args) -> None:
        playing = (
            self.preview_player.playback_state
            == QMediaPlayer.PlaybackState.PlayingState
        )
        for row in self.result_rows:
            row.set_previewing(playing and row is self.previewing_row)

    def preview_error(self, *args) -> None:
        self.status_bar().show_message(
            f"Preview couldn't play: {self.preview_player.error_string}"
        )
        self.stop_preview()

    def mix_preview(self, result: dict) -> None:
        if self.worker_thread is not None:
            return
        self.stop_preview()
        self.pending_preview = result
        destination = ITUNES_CACHE / f"{result['trackId']}.m4a"
        if destination.exists():
            self.preview_downloaded(str(destination))
            return
        self.set_search_enabled(False)
        self.separation_progress.visible = True
        self.search_status.text = "Downloading preview\u2026"
        self.status_bar().show_message("Downloading preview\u2026")
        self.itunes.download(result["previewUrl"], destination)

    def preview_downloaded(self, path: str) -> None:
        result = self.pending_preview
        self.pending_preview = None
        if result is None:
            return
        title = result.get("trackName") or "Untitled"
        artist = result.get("artistName") or "Unknown artist"
        self.search_status.text = ""
        self.load_track(
            Path(path),
            f"{artist} \u2013 {title}",
            "iTunes 30-second preview",
        )
        self.separate_stems()

    def preview_download_failed(self, message: str) -> None:
        self.pending_preview = None
        self.separation_progress.visible = False
        self.set_search_enabled(True)
        self.search_status.text = "Couldn't download that preview."
        self.status_bar().show_message(f"Preview download failed: {message}")

    def fit_to_content(self) -> None:
        self.ensure_polished()                  
        page = self.central_widget
        page.layout().activate()
        hint = page.size_hint

        status_height = self.status_bar().size_hint.height()
        available = self.screen().available_geometry
        title_bar = self.frame_geometry.height() - self.geometry.height()

        width = max(self.width, hint.width())
        height = min(hint.height() + status_height, available.height() - title_bar)
        self.resize(width, height)

        if not self.visible or self.maximized or self.full_screen:
            return

        frame = self.frame_geometry
        side_borders = frame.width() - self.geometry.width()
        max_x = available.x() + available.width() - width - side_borders
        max_y = available.y() + available.height() - height - title_bar
        self.move(
            max(available.x(), min(frame.x(), max_x)),
            max(available.y(), min(frame.y(), max_y)),
        )

    # Handles arrow key left/right skips
    def skip(self, offset: int) -> None:
        self.seek_mix(self.position_slider.value + offset)


def main() -> int:
    # If a native crash happens, record the Python line that triggered it.
    try:
        CACHE_ROOT.mkdir(parents=True, exist_ok=True)
        faulthandler.enable(file=open(CACHE_ROOT / "crash.log", "a"))
    except OSError:
        faulthandler.enable()
    # If a native crash happens, record the Python line that triggered it.
    try:
        CACHE_ROOT.mkdir(parents=True, exist_ok=True)
        faulthandler.enable(file=open(CACHE_ROOT / "crash.log", "a"))
    except OSError:
        faulthandler.enable()
    app = QApplication(sys.argv)
    window = MixerWindow()
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
