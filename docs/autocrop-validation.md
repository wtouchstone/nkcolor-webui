# Autocrop validation

Source image: `images/verification/ls50/complete-20260902/scan.tiff`

NegPy source: commit `ed7cc6fc9cf510c71e451e7fcc81bc167c436298`

NegPy rejected the false inner rectangle. It used its fallback crop. Its final
full-resolution bounds were:

```text
left 141, top 102, right 5762, bottom 3849
```

The first nkcolor port incorrectly grouped threshold results whose right edges
did not agree. Its bounds were:

```text
left 414, top 231, right 5049, bottom 3741
```

The corrected port applies NegPy's edge-agreement limit before it accepts a
group. Version 3 also keeps the detected edges. It does not force them into a
standard print ratio. Its bounds are:

```text
left 148, top 0, right 5782, bottom 3946
```

The Web UI stores this result as autocrop format `nkcolor-autocrop-v3`.
