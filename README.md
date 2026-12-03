# Repaint Composer v0.2.0

<img src="assets/pavlusha.png" alt="Pavlusha, the Repaint Composer mascot, playing a xylophone" width="500">

A local Linux desktop application for selecting and safely inserting ACE-Step multi-mask repaint regions. The original is immutable; MASTER is rebuilt from non-overlapping accepted replacements. No network, account, telemetry, or GPU is required at runtime.

This is an early build for human acceptance and listening, not proof of inaudible splices. Private demo audio must not be published.

![Repaint Composer showing original, master and repaint tracks](assets/repaint-composer-en.png)

## Install and run

Ubuntu, Python 3.11/3.12, a graphical session and a Qt-compatible audio device are required. Install the open dependencies using the configured package index:

```bash
./install.sh
./run.sh
```

If you have separately prepared a local demo (one original, three ACE-Step variants, five masks), open it with:

```bash
./run.sh --project demo/demo.rcproj
```

The demo project and its audio are private local data and are not included in the repository. It stores absolute paths; if moved, rebuild it with `PYTHONPATH=. .venv/bin/python scripts/build_demo.py`. With a separate ACE-Step installation and suitable audio, `scripts/generate_demo.py --help` describes generation of new examples.

## Workflow

1. Open the original WAV or FLAC and add one or more WAV or FLAC generations. Rates and channel counts must match; no hidden conversion is performed.
2. Import ACE-Step JSON (`repainting_regions` or `repainting_start/end`) per track, or enter/edit several intervals manually. A matching WAV or FLAC sidecar JSON is imported automatically. The selected track's masks can be applied to the other tracks.
3. Set an approximate offset in seconds: positive places the generation later on the original timeline. Optionally specify an anchor in generation time. The refinement range is ±100 ms.
4. Click a repaint to select it and play from the clicked position. Replay and comparison use two seconds of context by default. Original/Master/Repaint buttons switch the source while retaining the timeline position; clicking any lane starts playback at that position. Zoom and scrolling are synchronized.
5. Press **Accept** to run safety checks asynchronously. Clicking to preview does not accept anything. MASTER shows actual replacement boundaries and source. Accepting a repaint replaces every overlapping edit as one undoable step, including overlaps between transition areas.
6. Remove an accepted edit from the list or use Undo/Redo. Resetting MASTER requires confirmation. A track with accepted edits cannot be removed or have its alignment/masks changed.
7. Save the project or export MASTER as float64 WAV, without normalization or peak limiting. Exact decoded sample values outside accepted edits are preserved. Input audio files cannot be overwritten.

## Automatic discovery

Choose **File → ACE-Step results folder…** once per computer; the path is kept in local application settings. With **Auto-scan** enabled, the folder is scanned in the background every 15 seconds without stopping playback or modifying MASTER. The separate **Scan** button checks immediately. Missing files under the results folder are removed from the list if unused; tracks used by accepted edits remain with a warning until their files are restored. The folder is configurable and is not assumed to be the same on different computers.

By default, the project's original is the expected generation source. If ACE-Step used a cropped file, select **File → Generation source for scanning…**, choose that exact crop and give its approximate position in the full original. This only positions new tracks; acceptance still aligns and validates against ORIGINAL. Save the project to retain the chosen source and offset.

Only WAV/FLAC files with ACE-Step repaint JSON and an accessible `src_audio` whose SHA-256 matches the selected source are imported. Masks are read automatically. Existing and byte-identical outputs, recently modified files, and user-removed tracks are skipped. If Gradio's cached source is gone, identity cannot be verified and that output is not auto-imported; it may be added manually. The removed-track exclusion list is saved in the project.

## Safety and limits

The target is aligned against ORIGINAL using two mask-free 0.8 s anchors and the MIT-licensed Repaint Align FFT-NCC implementation. Weak, ambiguous or disagreeing anchors are rejected. A direct splice requires at least 20 ms of **exact matching in both channels** on each side, within 0.5 s of the mask. The 20 ms check is an engineering guard, not a listening-quality guarantee. Full mask and existing ACE transitions are retained; no extra crossfade is applied. Actual insertion ranges do not overlap: accepting a new edit removes any existing edits whose insertion ranges overlap it.

Input hashes are checked on open, save and accept; saved edits are revalidated on reopening. Original/generation files must not be edited concurrently. Undo/Redo is in memory and is not restored on reopen; changing settings of an unused track can invalidate history referring to its old edits. Aggressive generations may be listened to, but are accepted only if the same strict checks pass. Boundary masks, too-close masks, weak/periodic anchors and converted or normalized files may be refused.

Qt Multimedia plays float32 using the source rate/channel count. An unsupported output device is reported; export does not depend on audio hardware. Waveform envelopes are cached, while full sources and MASTER remain in RAM; very long tracks and many generations need substantial memory. Human listening and interactive acceptance remain outstanding.

See [Russian README](README.ru.md), [architecture](ARCHITECTURE.md), [project format](PROJECT_FORMAT.md), and [test report](TEST_REPORT.md). The app is MIT licensed; `align_core.py` is reused from Repaint Align under its [MIT license](LICENSE-REPAINT-ALIGN). Qt/PySide and other open dependencies retain their own licenses; see [THIRD_PARTY.md](THIRD_PARTY.md).
