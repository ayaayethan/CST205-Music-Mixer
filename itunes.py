"""iTunes Search API client and audio decoding helpers for the Stem Mixer.

Like ``spectrum.py``, this module does NOT enable ``snake_case``/``true_property``
so it uses the standard camelCase PySide6 API.

* ``ItunesClient`` searches the public iTunes Search API (no key needed) for
  albums, looks up an album's songs, and downloads 30-second ``previewUrl`` clips and artwork, all asynchronously via
  ``QNetworkAccessManager`` so the UI never blocks.
* ``decode_to_wav`` turns any file Qt's bundled FFmpeg backend can read (m4a,
  aac, mp3, ...) into a WAV that soundfile and Demucs can load. It blocks, so
  call it from a worker thread.
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import soundfile as sf
from PySide6.QtCore import QEventLoop, QObject, QUrl, QUrlQuery, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtMultimedia import QAudioDecoder, QAudioFormat
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkReply, QNetworkRequest

SEARCH_URL = "https://itunes.apple.com/search"
LOOKUP_URL = "https://itunes.apple.com/lookup"
ALBUM_LIMIT = 50
ALBUM_FIELDS = (
    "collectionId",
    "collectionName",
    "artistName",
    "artworkUrl100",
    "trackCount",
)
RESULT_FIELDS = (
    "trackId",
    "trackNumber",
    "trackName",
    "artistName",
    "collectionName",
    "artworkUrl100",
    "previewUrl",
)


class ItunesClient(QObject):
    results_ready = Signal(list)  # albums
    album_ready = Signal(int, list)  # (collectionId, tracks with previews)
    search_failed = Signal(str)
    downloaded = Signal(str)
    download_failed = Signal(str)
    artwork_ready = Signal(str, QPixmap)  # (artwork url, pixmap)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._manager = QNetworkAccessManager(self)
        # One manager-level connection to a plain method handles every reply.
        # Per-reply lambdas and @Slot handlers are avoided on purpose: a
        # network reply once sent PySide into endless slot recursion.
        self._manager.finished.connect(self._reply_finished)
        self._pending: dict[int, tuple] = {}
        self._next_request = 0
        self._search_reply: QNetworkReply | None = None
        self._download_reply: QNetworkReply | None = None
        self._lookup_reply: QNetworkReply | None = None
        self._artwork_cache: dict[str, QPixmap] = {}
        self._artwork_pending: set[str] = set()

    def _get(self, url: QUrl, handler, *args) -> QNetworkReply:
        """Start a GET; ``handler(reply, *args)`` runs when it finishes."""
        reply = self._manager.get(self._request(url))
        self._next_request += 1
        reply.setProperty("itunesRequest", self._next_request)
        self._pending[self._next_request] = (handler, reply, args)
        return reply

    def _reply_finished(self, reply: QNetworkReply) -> None:
        entry = self._pending.pop(reply.property("itunesRequest"), None)
        if entry is None:
            reply.deleteLater()
            return
        handler, original, args = entry
        handler(original, *args)

    def _request(self, url: QUrl) -> QNetworkRequest:
        request = QNetworkRequest(url)
        request.setAttribute(
            QNetworkRequest.Attribute.RedirectPolicyAttribute,
            QNetworkRequest.RedirectPolicy.NoLessSafeRedirectPolicy,
        )
        request.setTransferTimeout(15000)
        return request

    def _read_json(self, reply: QNetworkReply):
        """Return the decoded JSON body, or None after emitting search_failed."""
        if reply.error() == QNetworkReply.NetworkError.OperationCanceledError:
            return None
        if reply.error() != QNetworkReply.NetworkError.NoError:
            self.search_failed.emit(reply.errorString())
            return None
        try:
            return json.loads(bytes(reply.readAll().data()).decode("utf-8"))
        except (ValueError, UnicodeDecodeError) as exc:
            self.search_failed.emit(f"Unexpected response from iTunes: {exc}")
            return None

    # -- album search -----------------------------------------------------
    def search(self, term: str) -> None:
        term = term.strip()
        if not term:
            self.results_ready.emit([])
            return

        # Only the newest request matters; drop anything still in flight.
        for reply in (self._search_reply, self._lookup_reply):
            if reply is not None:
                reply.abort()

        query = QUrlQuery()
        query.addQueryItem("term", term)
        query.addQueryItem("media", "music")
        query.addQueryItem("entity", "album")
        query.addQueryItem("limit", str(ALBUM_LIMIT))
        url = QUrl(SEARCH_URL)
        url.setQuery(query)

        self._search_reply = self._get(url, self._search_finished)

    def _search_finished(self, reply: QNetworkReply) -> None:
        reply.deleteLater()
        if reply is not self._search_reply:
            return  # superseded by a newer search
        self._search_reply = None

        payload = self._read_json(reply)
        if payload is None:
            return

        albums = []
        for item in payload.get("results", []):
            if item.get("wrapperType") != "collection" or not item.get("collectionId"):
                continue
            album = {key: item.get(key) for key in ALBUM_FIELDS}
            album["year"] = (item.get("releaseDate") or "")[:4]
            albums.append(album)
        self.results_ready.emit(albums)

    # -- album tracks -----------------------------------------------------
    def lookup_album(self, collection_id: int) -> None:
        if self._lookup_reply is not None:
            self._lookup_reply.abort()

        query = QUrlQuery()
        query.addQueryItem("id", str(collection_id))
        query.addQueryItem("entity", "song")
        url = QUrl(LOOKUP_URL)
        url.setQuery(query)

        self._lookup_reply = self._get(url, self._lookup_finished, collection_id)

    def _lookup_finished(self, reply: QNetworkReply, collection_id: int) -> None:
        reply.deleteLater()
        if reply is not self._lookup_reply:
            return
        self._lookup_reply = None

        payload = self._read_json(reply)
        if payload is None:
            return

        tracks = [
            item
            for item in payload.get("results", [])
            if item.get("wrapperType") == "track" and item.get("previewUrl")
        ]
        tracks.sort(key=lambda t: (t.get("discNumber") or 1, t.get("trackNumber") or 0))
        self.album_ready.emit(
            collection_id, [{key: t.get(key) for key in RESULT_FIELDS} for t in tracks]
        )

    # -- preview download -------------------------------------------------
    def download(self, url: str, destination: Path) -> None:
        if self._download_reply is not None:
            self._download_reply.abort()

        self._download_reply = self._get(QUrl(url), self._download_finished, destination)

    def _download_finished(self, reply: QNetworkReply, destination: Path) -> None:
        reply.deleteLater()
        if reply is not self._download_reply:
            return
        self._download_reply = None

        if reply.error() == QNetworkReply.NetworkError.OperationCanceledError:
            return
        if reply.error() != QNetworkReply.NetworkError.NoError:
            self.download_failed.emit(reply.errorString())
            return

        data = bytes(reply.readAll().data())
        if not data:
            self.download_failed.emit("The preview download was empty.")
            return
        try:
            destination.parent.mkdir(parents=True, exist_ok=True)
            partial = destination.with_suffix(destination.suffix + ".part")
            partial.write_bytes(data)
            partial.replace(destination)
        except OSError as exc:
            self.download_failed.emit(f"Could not save the preview: {exc}")
            return
        self.downloaded.emit(str(destination))

    # -- artwork ----------------------------------------------------------
    def fetch_artwork(self, url: str) -> None:
        if not url:
            return
        cached = self._artwork_cache.get(url)
        if cached is not None:
            self.artwork_ready.emit(url, cached)
            return
        if url in self._artwork_pending:
            return  # already on its way; the existing reply will notify
        self._artwork_pending.add(url)
        self._get(QUrl(url), self._artwork_finished, url)

    def _artwork_finished(self, reply: QNetworkReply, url: str) -> None:
        reply.deleteLater()
        self._artwork_pending.discard(url)
        if reply.error() != QNetworkReply.NetworkError.NoError:
            return
        pixmap = QPixmap()
        if pixmap.loadFromData(reply.readAll()):
            self._artwork_cache[url] = pixmap
            self.artwork_ready.emit(url, pixmap)


class DecodeError(Exception):
    pass


def decode_to_wav(
    source: Path, destination: Path, sample_rate: int = 44100, channels: int = 2
) -> Path:
    """Decode ``source`` with Qt's media backend and write a float WAV.

    Blocks until decoding finishes by running a private event loop, so it is
    safe to call from a QThread worker (not intended for the UI thread).
    """
    fmt = QAudioFormat()
    fmt.setSampleRate(sample_rate)
    fmt.setChannelCount(channels)
    fmt.setSampleFormat(QAudioFormat.SampleFormat.Float)

    decoder = QAudioDecoder()
    decoder.setAudioFormat(fmt)
    decoder.setSource(QUrl.fromLocalFile(str(source)))

    chunks: list[np.ndarray] = []
    errors: list[str] = []
    out_rate = [sample_rate]
    out_channels = [channels]
    loop = QEventLoop()

    def on_buffer() -> None:
        while decoder.bufferAvailable():
            buffer = decoder.read()
            if not buffer.isValid():
                continue
            buf_fmt = buffer.format()
            n_channels = max(1, buf_fmt.channelCount())
            raw = bytes(buffer.constData())
            if buf_fmt.sampleFormat() == QAudioFormat.SampleFormat.Float:
                samples = np.frombuffer(raw, dtype=np.float32)
            elif buf_fmt.sampleFormat() == QAudioFormat.SampleFormat.Int16:
                samples = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
            elif buf_fmt.sampleFormat() == QAudioFormat.SampleFormat.Int32:
                samples = np.frombuffer(raw, dtype=np.int32).astype(np.float32) / 2147483648.0
            elif buf_fmt.sampleFormat() == QAudioFormat.SampleFormat.UInt8:
                samples = (np.frombuffer(raw, dtype=np.uint8).astype(np.float32) - 128.0) / 128.0
            else:
                errors.append("Unsupported decoded sample format.")
                loop.quit()
                return
            usable = len(samples) - len(samples) % n_channels
            chunks.append(samples[:usable].reshape(-1, n_channels))
            out_rate[0] = buf_fmt.sampleRate() or sample_rate
            out_channels[0] = n_channels

    def on_error(_error) -> None:
        errors.append(decoder.errorString() or "The audio could not be decoded.")
        loop.quit()

    decoder.bufferReady.connect(on_buffer)
    decoder.finished.connect(loop.quit)
    decoder.error.connect(on_error)
    decoder.start()
    if decoder.error() != QAudioDecoder.Error.NoError:
        on_error(decoder.error())
    else:
        loop.exec()
    on_buffer()  # drain anything left after "finished"
    decoder.stop()

    if errors:
        raise DecodeError(errors[0])
    if not chunks:
        raise DecodeError("The file contains no audio.")

    audio = np.concatenate(chunks)
    if out_channels[0] == 1 and channels == 2:
        audio = np.repeat(audio, 2, axis=1)

    destination.parent.mkdir(parents=True, exist_ok=True)
    partial = destination.with_name(destination.stem + ".part.wav")
    sf.write(str(partial), audio, out_rate[0], subtype="FLOAT")
    partial.replace(destination)
    return destination
