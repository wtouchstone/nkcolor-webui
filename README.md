# nkcolor-webui

## What we added over Nikon Scan

- Runs on Mac, Windows and Linux. Nikon no longer offers Nikon Scan.
- Uses the generic USB driver. You do not need Nikon's driver.
- Runs on the computer with the scanner. You use it from a web browser on any
  computer on your network.
- Several browsers can be open at once. They stay in sync.
- Each scan is one file with the raw scan and all the data Nikon's colour
  needs. You can render it again later without scanning again.
- Edits never change the scan. Every edit is saved, with its history.
- You can turn Nikon colour management on or off after the scan.
- Multi-sampling on the LS-50.
- On the LS-8000, each colour gets enough light for its own film base. The
  raw film base comes out neutral. Nikon's colour does not change.
- LS-8000 black point fix: lets the LS-8000 reach true black. Nikon Scan
  never does on this scanner.
- Scans 120 film with its border.
- Overscan around each frame.
- An autofocus button on each frame.
- Moves a frame in millimetres.
- A scan queue that shows the time left.
- Dust removal during the scan, or later from a saved infrared layer.
- Removes banding on scanners with several sensor lines, such as the LS-8000.
- Removes colour fringes from camera lenses.
- Recovers clipped highlights.
- Lets you set the colour balance by hand in place of Nikon's automatic
  balance.
- Automatic crop, fine rotation, and a level tool.
- A view of the raw negative.
- Lightroom-style editing: Whites, Highlights, Mids, Shadows and Blacks
  sliders, HSL for each colour, colour grading wheels, and temperature.
- Batch edits on many frames at once.
- Exports TIFF, PNG, JPEG, JPEG XL, WebP and AVIF.
- File name templates for export.
- Uploads to Immich.
- Keyboard shortcuts that you can change.
- A full-screen viewer that can follow another browser.
- Experimental, off by default: a Pre-calibration tab for ECN-2 film and
  C-41 film developed in ECN-2. It has the roll film base, test chart
  correction, automatic neutral grey, and the daylight and tungsten light
  shift.

## Where we fall short of Nikon Scan

- Exact Nikon colour works only on the LS-50, LS-5000 and LS-8000. Other
  scanners get an approximation.
- Slides and Kodachrome are shown as scanned. Nikon's slide processing is not
  rebuilt.
- Black and white negatives work only on the LS-50 and LS-5000. Colour
  management is off for them. There is no Grayscale output.
- Colour management gives Nikon sRGB only. There is no Adobe RGB or other
  colour space.
- Exported files have no colour profile inside them.
- Digital ROC and Digital GEM are not available.
- Dust removal is nkscan's own method. It is not Nikon's Digital ICE.
- No sharpening (Nikon's Unsharp Mask).
- No eyedroppers in Curves for black, grey and white.
- Curves have no number boxes for black, white and gamma.
- The LCH editor works after colour management. Nikon's works inside it.
- Scans are always 16-bit. There is no 8-bit scan.
- No output size, print resolution or scale controls.
- No Scan Image Enhancer.
- The slide feeder and the roll film adapter are not tested.
- Thumbnails do not start by themselves when film goes in.
- No help pages inside the app.
- No printing.
