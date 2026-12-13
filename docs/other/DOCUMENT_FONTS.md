# Document font assets

The website uses Inter for body text and Inter Tight at weight 600 for headings
and the Gallup Again wordmark. Document PDFs use the same families and weights.

- [`Inter.ttf`](../../frontend/public/fonts/Inter.ttf) is the existing variable font, default body weight 400.
- [`Inter-SemiBold.ttf`](../../frontend/public/fonts/Inter-SemiBold.ttf) is a static instance of `Inter.ttf`, weight 600, optical size 14.
- [`InterTight-SemiBold.ttf`](../../frontend/public/fonts/InterTight-SemiBold.ttf) is a static instance of [`InterTight.ttf`](../../frontend/public/fonts/InterTight.ttf), weight 600.

The static instances were generated with FontTools 4.68.0 because jsPDF does not
select weights from the source fonts' variable axes. Their original SIL Open Font
Licenses and copyright notices remain in [`Inter-OFL.txt`](../../frontend/public/fonts/Inter-OFL.txt) and [`InterTight-OFL.txt`](../../frontend/public/fonts/InterTight-OFL.txt).
No font download occurs at runtime; the application serves these local assets.

Regeneration is optional authoring work, not part of installation or builds.
With FontTools available in a separate authoring environment, run these commands from the repository root.

```sh
cd frontend/public/fonts
fonttools varLib.instancer Inter.ttf wght=600 opsz=14 --update-name-table --output Inter-SemiBold.ttf
fonttools varLib.instancer InterTight.ttf wght=600 --update-name-table --output InterTight-SemiBold.ttf
```

FontTools was used from a temporary directory; it is not a new project runtime,
root Python/npm dependency, or prerequisite for `npm ci`/`npm run build`.
