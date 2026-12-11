# nkcolor-webui

nkcolor-webui is a modernized replacement for Nikon Scan intended to run headless on a computer connected to the scanner and connected to via a client on another machine. It features Nikon's exact color pipeline for identical inversions. Most features that Nikon Scan offered remain, as well as some major quality of life improvements.

The software is currently in beta. The main scanning flow is pretty well-tested, but some more edge case features may be buggy.

## Notable QOL improvements:

### Core/WebUI
- Headless scanning. No need to have the scanner on your desk
- Runs on Mac, Windows and Linux
- Web UI can be synchronized across browsers. You can edit on one monitor and use another for color reference, including full-screen viewer.
- Unlike Nikon Scan, the original negative scan and all its metadata required for Nikon Inversion are preserved in a single TIFF. Edits are non-destructive and operate on the original negative. Edit history in a SQLite DB.
  
### Scanner behavior
- Better negative exposure options
- Full CCD width scanning; 120 film with rebate/border.
- Overscan around each frame.
- Dust removal during the scan or scan with a saved infrared layer.
- Banding removal for multi-line CCD scanners (LS-5000, LS-8000, LS-9000), per frame in the Edit tab
  
### Inversion fixes
- LS-8000 black point fix: lets the LS-8000 reach true black. Nikon Scan
  never does on this scanner.
- Clipped highlight recovery
- Override Nikon color balance (frames that Nikon Scan produces hard-to-correct casts are usually caused by this)
- WIP Pre-calibration tab for cinema film (Nikon Scan was not set up to handle Vision3) or C41/ECN-2 film cross processed. Turn it on in Preferences, Experimental.
- Digital DEE that matches Nikon's own DEE pixel for pixel.
  
### Editor features
- Lightroom-style editing: Whites, Highlights, Mids, Shadows and Blacks
  sliders, HSL for each colour, colour grading wheels, and temperature.
- Automatic crop, fine rotation, and a level tool.
- View raw negative
- Exports TIFF, PNG, JPEG, JPEG XL, WebP and AVIF, in RGB or Grayscale, with a colour profile.
- WIP: Uploads to Immich.
- WIP: Customizable keyboard shortcuts
- WIP: Lens color fringe correction.
- WIP: batch editing

## Notable shortcomings/WIP

- Exact Nikon colour is validated on the LS-50, LS-5000 and LS-8000. The
  LS-9000, LS-4000 and LS-40 run the same Nikon code, but are not validated
  against Nikon Scan. The LS-4000 and LS-40 have no colour management yet.
- Nikon's slide processing (Positive and Kodachrome) is rebuilt but not
  validated. On the LS-50, LS-5000 and LS-9000 the small red black level
  Nikon subtracts is not measured yet. Slides have no colour management yet.
- Black and white negatives work on the LS-50, LS-5000 and LS-9000, not
  validated. Colour management is off for them.
- Colour management gives Nikon sRGB only. There is no Adobe RGB or other
  colour space.
- No Digital ROC, Digital GEM, or Scan Image Enhancer.
- No Unsharp Mask.

## Setup

Scanner handling is driven by nkscan. This means the prerequisites for driver and software are the same. Windows requires a generic USB driver while Mac and Linux should work out of the box.

The release executables are portable and don't need installing. It will create a folder in your Pictures directory for shared metadata.

## LLM Disclaimer

Creation of this program heavily leveraged LLMs.

## Acknowledgements

- **[nkscan](https://github.com/activexray/nkscan)** by activexray (MIT / Apache-2.0) — the Nikon Coolscan scanner driver, Python bindings, and infrared dust removal that power all hardware scanning (used via our fork at [wtouchstone/nkscan](https://github.com/wtouchstone/nkscan)).
- **[NegPy](https://github.com/marcinz606/NegPy)** (GPL-3.0) — the automatic film-border crop detector (`src/nkcolor_webui/autocrop.py`, adapted from commit `ed7cc6fc9cf510c71e451e7fcc81bc167c436298`) and film-process detection (`src/nkcolor_webui/project.py`). See [THIRD_PARTY.md](THIRD_PARTY.md).
- **[imagecodecs](https://github.com/cgohlke/imagecodecs)** and **[tifffile](https://github.com/cgohlke/tifffile)** by Christoph Gohlke — JPEG XL and AVIF export and TIFF support.
- **[OpenCV](https://opencv.org/)** (`opencv-python-headless`) and **[NumPy](https://numpy.org/)** — geometry detection and array processing.
- **[Immich](https://immich.app/)** — optional direct export integration.
- **[nkcolor](https://github.com/wtouchstone/nkcolor)** — the Rust and Python colour pipeline and bundled native image codecs (`libwebp`, `zlib`, `libdeflate`, `Zstandard`, `wgpu`, `rayon`).
- **Nikon data files:** Nikon Scan lookup tables and colour-management profiles bundled via `nkcolor` are proprietary data belonging to Nikon Corporation and are not covered by this repository's GPL-3.0 licence.

