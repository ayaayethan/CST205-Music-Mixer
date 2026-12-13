# CST205 Music Mixer

A PySide6 desktop stem mixer powered by Demucs. Upload an audio track, extract
vocals, drums, bass, guitar, piano, and other stems, then adjust each stem's
volume or mute state and play the resulting mix.

By Ethan Ayaay, Daniel Everman, and Rishabh Patel

Fall 2026

[GitHub Link](https://github.com/ayaayethan/CST205-Music-Mixer)

[Design Document Link](https://docs.google.com/document/d/1yirRUquBrpsxls4E55LNZXLhYKkFa1HYr5Jlg-wBr2Y/edit?usp=sharing)

## Run

Using the existing CST205 environment from this repository directory:

```bash
../cst205env/bin/python main.py
```

Or create an environment and install the app dependency:

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python main.py
```

## Search iTunes

The landing page has a search bar backed by the public iTunes Search API (no key
needed). Search shows matching albums; pick one with **Songs ›** to list its
tracks (**← Albums** goes back). Each song can play its 30-second preview;
**Mix this preview**
downloads the clip, decodes it with Qt's bundled FFmpeg backend (no system
ffmpeg required) and runs it through Demucs. Previews and their stems are cached
in `~/.cache/stem-mixer`, so mixing the same preview again is instant.

## Keyboard

| Key | Action |
| --- | --- |
| V / D / B / G / P / O | Select Vocals / Drums / Bass / Guitar / Piano / Other (press again to deselect) |
| ← / → | Selected stem: volume −/+ 5%. No stem selected: seek −/+ 5 s |
| S | Solo the selected stem |
| M | Mute the selected stem |
| R | Repeat on/off (the song restarts when it ends) |
| Space | Play / pause |
| Esc | Deselect the stem, or stop if none is selected |
| Home | Back to the start |

Media keys (play/pause, stop, next/previous) work while the window is focused.

The first separation downloads Demucs' `htdemucs_6s` model if it is not already
cached. CPU separation can take a few minutes; the app stays responsive while
it runs. The generated stems and current mix are stored in a temporary session
directory and removed by the operating system when the session ends.
