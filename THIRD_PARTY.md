# Third-party components

Repaint Composer's own code is MIT-licensed; this does not change the licenses of dependencies or media.

- `repaint_composer/align_core.py` is copied from [Repaint Align](https://github.com/nii-101-km/repaint-align), copyright 2026 nii-101-km, under MIT. Its complete license is retained in `LICENSE-REPAINT-ALIGN`.
- PySide6 and Shiboken 6.8.3 are available under LGPL-3.0-only, GPL-2.0-only, GPL-3.0-only, or a commercial license. Qt libraries and plugins have their own notices. Choose and comply with the applicable license when distributing binaries.
- NumPy 2.4.6 is BSD-3-Clause with additional notices for bundled components; SciPy 1.17.1 is BSD-licensed with notices for bundled components.
- SoundFile 0.14.0 is BSD-3-Clause; libsndfile has its own LGPL terms. CFFI and other transitive packages have separate licenses.
- The installed Qt Multimedia runtime reports FFmpeg as LGPL; actual package builds and their bundled components may vary by platform.

The local Python environment, model weights, generated audio, projects and screenshots are not included in the repository. Before distributing an installer or bundled executable, audit the exact included library versions, license texts and LGPL obligations for that distribution. This document is an inventory, not a completed binary-distribution audit.
