# Third-party code

The film-bound detector in `src/nkcolor_webui/autocrop.py` is adapted from
NegPy commit `ed7cc6fc9cf510c71e451e7fcc81bc167c436298`.

NegPy is Copyright its contributors and is licensed under GPL-3.0. The Web UI
repository must retain GPL-3.0-compatible terms when this detector is included.
The separate `nkcolor` and `nkscan` repositories do not import this file.

The standalone packages include imagecodecs for lossless JPEG XL export.
imagecodecs and its bundled JPEG XL libraries retain their own license files
inside the Python package metadata.

Source: https://github.com/cgohlke/imagecodecs
