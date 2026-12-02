import shutil
import sys
import tempfile
from pathlib import Path

import numpy as np
import soundfile as sf
from PySide6.QtCore import QSize, Qt
from PySide6.QtCore import QObject, QThread, QTimer, Signal, Slot, QUrl
from PySide6.QtGui import QCursor, QWheelEvent
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
from PySide6.QtWidgets import (
    QApplication,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSlider,
    QStyle,
    QVBoxLayout,
    QWidget,
)

from __feature__ import snake_case, true_property

from spectrum import SpectrumView, spectrum_db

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
            from demucs.api import Separator
            from demucs.audio import save_audio

            # The six-source model includes guitar and piano in addition to
            # vocals, drums, bass, and other.
            separator = Separator(model="htdemucs_6s")
            _, separated = separator.separate_audio_file(str(self.source_path))
            model_dir = self.output_dir / self.source_path.stem
            model_dir.mkdir(parents=True, exist_ok=True)

            stem_paths: dict[str, str] = {}
            # Demucs returns a mapping from source names to tensors.  Source
            # names belong to the loaded model; Separator itself has no
            # ``sources`` attribute in the current API.
            for source, audio in separated.items():
                destination = model_dir / f"{source}.wav"
                save_audio(audio, str(destination), samplerate=separator.samplerate)
                stem_paths[source] = str(destination)
            self.finished.emit(stem_paths)
        except Exception as exc:
            self.failed.emit(f"{type(exc).__name__}: {exc}")


class VolumeSlider(QSlider):
    def wheel_event(self, event: QWheelEvent) -> None:
        # Let the enclosing scroll area handle wheel and trackpad scrolling.
        event.ignore()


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


class MixerWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.title = "Stem Mixer"
        self.minimum_size = QSize(800, 600)
        self.resize(960, 860)
        self.track_path: Path | None = None
        self.stem_paths: dict[str, str] = {}
        self.output_dir = Path(tempfile.mkdtemp(prefix="stem-mixer-"))
        self.worker_thread: QThread | None = None
        self.worker: SeparationWorker | None = None
        self.stem_rows: dict[str, StemRow] = {}
        self.mix_path: Path | None = None
        self.mix_timer = QTimer(self)
        self.mix_timer.single_shot = True
        self.mix_timer.interval = 120
        self.mix_timer.timeout.connect(self.render_mix)

        self.playback_players: dict[str, QMediaPlayer] = {}
        self.playback_outputs: dict[str, QAudioOutput] = {}
        self.playback_master: QMediaPlayer | None = None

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

        source_card = QFrame()
        source_card.object_name = "card"
        source_layout = QVBoxLayout(source_card)
        source_layout.content_margins = (18, 14, 18, 14)
        source_layout.spacing = 10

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
            row.slider.valueChanged.connect(self.schedule_mix)
            row.mute_button.toggled.connect(self.schedule_mix)
            row.solo_button.toggled.connect(self.schedule_mix)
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

        self.elapsed_label = QLabel("0:00")
        self.elapsed_label.object_name = "mutedText"
        self.elapsed_label.fixed_width = 42

        self.position_slider = QSlider(Qt.Orientation.Horizontal)
        self.position_slider.object_name = "scrubber"
        self.position_slider.set_range(0, 0)
        self.position_slider.cursor = QCursor(Qt.CursorShape.PointingHandCursor)
        self.position_slider.accessible_name = "Mix playback position"
        self.position_slider.sliderMoved.connect(self.seek_mix)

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

        self.set_playback_controls_enabled(False)

        self.playback_row.add_widget(self.play_button)
        self.playback_row.add_widget(self.stop_button)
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

        self.set_mixer_content_visible(False)

        # Wrap the whole page so nothing is clipped on shorter screens.
        self.page_scroll = QScrollArea()
        self.page_scroll.object_name = "pageScroll"
        self.page_scroll.widget_resizable = True
        self.page_scroll.frame_shape = QFrame.Shape.NoFrame
        self.page_scroll.set_widget(central_widget)
        self.set_central_widget(self.page_scroll)

        self.style_sheet = """
            QWidget#app {
                background: #111419;
                color: #eef0f4;
                font-family: "Avenir Next", "Helvetica Neue", sans-serif;
            }
            QLabel#title {
                color: #6c727b;
                font-size: 26px;
                font-weight: 800;
                letter-spacing: 0.5px;
            }
            QLabel#subtitle, QLabel#mutedText, QLabel#footer {
                color: #8d929c;
                font-size: 13px;
            }
            QLabel#trackIcon {
                background: #222833;
                border: 1px solid #2d333d;
                border-radius: 9px;
                color: #72d6bd;
                font-size: 20px;
            }
            QLabel#statusPill {
                background: #16271f;
                color: #72d6bd;
                border: 1px solid #273a30;
                border-radius: 13px;
                padding: 5px 14px;
                font-size: 12px;
                font-weight: 700;
            }
            QFrame#card {
                background: #191d24;
                border: 1px solid #292e37;
                border-radius: 12px;
            }
            QLabel#sectionHeading {
                color: #9da3ad;
                font-size: 11px;
                font-weight: 700;
                letter-spacing: 1.4px;
            }
            QLabel#trackLabel {
                color: #f2f4f7;
                font-size: 15px;
                font-weight: 700;
            }
            QFrame#stemRow {
                background: #20252d;
                border-radius: 8px;
            }
            QScrollArea#pageScroll, QScrollArea#pageScroll > QWidget > QWidget {
                background: #111419;
                border: none;
            }
            QProgressBar#separationProgress {
                background: #282e37;
                border: none;
                border-radius: 3px;
            }
            QProgressBar#separationProgress::chunk {
                background: #72d6bd;
                border-radius: 3px;
            }
            QLabel#stemName {
                color: #eef0f4;
                font-size: 15px;
                font-weight: 700;
            }
            QLabel#volumeLabel {
                color: #eef0f4;
                font-size: 14px;
            }
            QSlider::groove:horizontal {
                height: 5px;
                background: #3a404a;
                border-radius: 2px;
            }
            QSlider::sub-page:horizontal {
                background: #72d6bd;
                border-radius: 2px;
            }
            QSlider::handle:horizontal {
                width: 14px;
                margin: -5px 0;
                background: #f4f6f7;
                border: 2px solid #72d6bd;
                border-radius: 7px;
            }
            QPushButton {
                background: #282e37;
                color: #eef0f4;
                border: 1px solid #383f4a;
                padding: 9px 14px;
                border-radius: 7px;
                font-size: 12px;
                font-weight: 700;
            }
            QPushButton:hover {
                background: #333a45;
            }
            QPushButton#primaryButton {
                background: #72d6bd;
                color: #101714;
                border: none;
            }
            QPushButton#primaryButton:hover {
                background: #8be2cc;
            }
            QPushButton#secondaryButton {
                background: #282e37;
                color: #d7dbe2;
                border: 1px solid #383f4a;
            }
            QPushButton#secondaryButton:hover {
                background: #333a45;
            }
            QPushButton:checked {
                background: #583b40;
                color: #ffb7b0;
                border: 1px solid #80545a;
            }
            QPushButton#stemButton, QPushButton#soloButton {
                background: #222833;
                color: #aab0ba;
                border: 1px solid #343b45;
                padding: 0;
                font-size: 13px;
            }
            QPushButton#stemButton:hover, QPushButton#soloButton:hover {
                background: #2b323c;
            }
            QPushButton#stemButton:checked {
                background: #eef0f4;
                color: #101418;
                border: 1px solid #eef0f4;
            }
            QPushButton#soloButton:checked {
                background: #72d6bd;
                color: #101714;
                border: 1px solid #72d6bd;
            }
            QPushButton#playButton {
                background: #72d6bd;
                border: none;
                border-radius: 24px;
            }
            QPushButton#playButton:hover {
                background: #8be2cc;
            }
            QPushButton#playButton:disabled {
                background: #2b3a36;
            }
            QPushButton#linkButton {
                background: transparent;
                color: #9da3ad;
                border: none;
                padding: 4px 6px;
                font-weight: 600;
            }
            QPushButton#linkButton:hover {
                color: #d7dbe2;
                background: transparent;
            }
            QSlider#masterSlider::groove:horizontal {
                height: 4px;
            }
            """

    
    def choose_track(self) -> None:
        file_path, _ = QFileDialog.get_open_file_name(
            self,
            "Choose an audio track",
            "",
            "Audio files (*.wav *.mp3 *.flac *.m4a *.ogg);;All files (*)",
        )
        if not file_path:
            return

        self.track_path = Path(file_path)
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
        self.track_label.text = self.track_path.name
        self.track_detail.text = str(self.track_path)
        self.footer.text = "Separate the stems to start mixing."
        self.status_bar().show_message(f"Selected {self.track_path.name}")


    def separate_stems(self) -> None:
        if not self.track_path:
            QMessageBox.warning(
                self, "No track selected", "Choose an audio file first."
            )
            return

        if self.worker_thread is not None:
            return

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
        self.footer.text = "Mix updated · changes play instantly"
        self.status_bar().show_message("Stems ready")
        self.open_vis_files()
        self.render_mix()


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
        QMessageBox.critical(
            self,
            "Stem separation failed",
            "Demucs could not process this track.\n\n" + message,
        )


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


    def schedule_mix(self) -> None:
        if self.stem_paths:
            self.mix_timer.start()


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

            self.set_playback_controls_enabled(True)
            self.status_bar().show_message("Mix updated")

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
            self.volume_icon,
            self.master_slider,
        ):
            widget.visible = visible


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
        self.schedule_mix()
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

        source = QUrl.from_local_file(path)

        if player.source != source:
            player.set_source(source)

        self.playback_outputs[key].set_volume(self.effective_volume(key))
        return player


    def reset_to_upload(self) -> None:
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
        self.position_slider.enabled = enabled
        self.master_slider.enabled = enabled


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
        self.position_slider.set_value(position)
        self.elapsed_label.text = self.format_duration(position)


    @Slot(int)
    def update_playback_duration(self, duration: int) -> None:
        self.position_slider.set_range(0, max(0, duration))
        self.duration_label.text = self.format_duration(duration)


    @Slot(int)
    def seek_mix(self, position: int) -> None:
        for player in self.playback_players.values():
            player.position = position


    def play_mix(self) -> None:
        if self.stem_paths:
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


def main() -> int:
    app = QApplication(sys.argv)
    window = MixerWindow()
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
