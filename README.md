<p align="center"><img src="docs/brand/header.png" width="100%" alt="ViewportAtlas · Offline Unity UI previews"></p>

<p align="center"><b>English</b> · <a href="README.zh-CN.md">简体中文</a>  · <a href="https://github.com/TristinWen/ViewportAtlas/releases/tag/v1.0.0">v1.0.0</a> · <a href="https://github.com/TristinWen/ViewportAtlas/releases/download/v1.0.0/ViewportAtlas-Skill.zip"><b>Skill + CLI ↓</b></a> · <a href="https://github.com/TristinWen/ViewportAtlas/releases/download/v1.0.0/ViewportAtlas-Plugin-1.0.0.zip"><b>Plugin ↓</b></a> · <a href="LICENSE">MIT</a></p>

# Preview Unity UI without installing Unity

Give ViewportAtlas a text-serialized uGUI Prefab and its assets. **One Python command renders every screen size you choose.** See where a button goes offscreen, inspect its exact node path, and rerun only the frames affected by your fix.

<p align="center"><img src="docs/brand/portrait.png" width="24.3%" alt="Orbit · 480 × 800"> <img src="docs/brand/landscape.png" width="72%" alt="Orbit · 960 × 540"></p>

**One Prefab, two offline renders.** Watch the planet crop change while the Deploy button stays pinned to the lower right. Both PNGs above came straight from the [Orbit example](examples/orbit).

## Try it on a clean machine

Use Python 3.10+ in a virtual environment. The demo includes its own assets. No Unity project setup, editor session or model API is required.

```sh
git clone https://github.com/TristinWen/ViewportAtlas.git
cd ViewportAtlas
python -m pip install -r requirements.txt
python viewportatlas.py demo
```

Open **`orbit-preview/index.html`**. Both screenshots flag `Orbit/Panorama`. Its background deliberately extends beyond the screen. The report groups the two findings so you can review them together. Run `demo` again and expect `rendered: 0` and `checked: 0` on unchanged inputs.

Run `python viewportatlas.py doctor` to check dependencies. To install into a fresh virtual environment, use `python viewportatlas.py setup` and run subsequent commands with the Python path it prints.

## Bring your own UI

From the repository, replace the project path. Run `init` once to select up to three candidate Prefabs whose paths contain `/UI/`.

```sh
python viewportatlas.py init --root "/path/to/Game" --match /UI/ --limit 3
python viewportatlas.py verify
python viewportatlas.py benchmark
```

Discovery picks six default sizes. Repeat `--size 390x844 --size 844x390` to choose your own. Script-only hosts may need an explicit manifest and composition. Discovered fonts are listed for troubleshooting. Open `viewportatlas-output/index.html` and follow node links for warnings. Failed offline frames produce a nonzero exit and `failures.json` while preserving the last verified baseline. Benchmark checks first-run and cached outputs in a temporary directory, measuring bytes and time.

From the repository root, replace the project and Prefab paths. This example expands a portrait reference canvas and swaps its dimensions in landscape.

```sh
python viewportatlas.py render --root "/path/to/Game" --host Assets/UI/Home.prefab --reference 1125x2436 --expand --fill-root --size 1125x2436 --size 1827x2436 --size 2436x1125 --output workspaces/home --summary workspaces/home/report.json
```

For a repeatable review, copy [suite.json](examples/orbit/suite.json). Set `reference`, `sizes` and `cases`, then run `init` with your project root, the new manifest and separate output and config paths. Keep outputs outside Assets and Packages.

| Question | What to use |
|---|---|
| Which Prefabs should I check? | `scan --match /UI/` lists candidates under Assets and embedded Packages. |
| What happens with longer names or a full inventory? | Supply text overrides and nested items through the same composition manifest across all sizes. |
| Did one layout drift? | Compare controls and text across three or more sizes in the same layout group. Separate tablet variants with `checks.layoutGroups`. |
| What needs attention? | Start with `groups.json` and the cropped evidence. Inspect clipping, hit-area overlap, stretched icons and TMP overflow. |
| What changed since my last fix? | `verify` writes added, changed and resolved findings to `changes.json`. Every successful run advances the baseline. |

## How close is it to Unity?

For 1.0 we compared **three screens at six sizes** against saved Unity captures from one project. Two landscape captures omitted the project's scaling logic. The second row replaces just those two captures with versions that applied it.

| 18-frame sample | Mean SSIM8 | Pixels within 10 per RGB channel | Rectangles within 1 px on all edges |
|---|---:|---:|---:|
| Original captures | 0.9725 | 95.77% | 270 / 306 |
| Matched scaling | 0.9912 | 98.78% | 306 / 306 |

SSIM8 uses 8×8 luminance blocks. We matched 300 rectangles directly and six TMP submeshes through their owners. All 60 TMP line counts agreed in both comparisons. Results depend on fonts, assets and project behavior. To measure your project, connect ULoop to Unity in Edit Mode and run this command.

```sh
python viewportatlas.py preview --backend both --force
```

Compare `unity.png`, `offline.png`, `diff.png` and `metrics.json` side by side. Check that custom scaling and runtime data are equivalent on both sides.

## For AI agents

- **Skill + CLI**. Extract the ZIP's `viewportatlas` folder into `~/.codex/skills/`. From that folder run `python -m pip install -r scripts/requirements.txt`, then start a new Codex session.
- **Plugin**. For desktop hosts supporting local plugin execution, this ZIP bundles `plugin.json`, the same skill, scripts and demo. Choose one installation method.

Read summaries first and open crops on demand. Across 36 frames in three projects, the full node JSON took 30,771 tokens and the three summaries took 422 (`o200k_base`). This measures text only, excluding images and other session costs.

> $viewportatlas Check the shop and inventory offline using the configured sizes. Show only new issues, their node paths and one crop per issue.

## Scope and contributions

The offline path reads text-serialized uGUI assets, nested Prefabs and supported layout components. Custom C# does not run. Model project-specific behavior with reviewed rules or mock data. Use Unity for final checks involving custom shaders, animation, 3D content or runtime logic. Binary Prefabs and UI Toolkit are outside the offline scope.

[Logo](docs/brand/logo.svg)

**Did ViewportAtlas catch a layout bug?** A [GitHub star](https://github.com/TristinWen/ViewportAtlas) helps other Unity developers find it. For a mismatch, [open an issue](https://github.com/TristinWen/ViewportAtlas/issues/new) with the Unity version, resolution and a minimal, shareable example. Keep proprietary assets private.

## Privacy

The offline renderer reads local assets without uploading them. Installation contacts your configured Python package index. Local caches default to ``/.viewportatlas` and can be relocated with `VIEWPORTATLAS_HOME`. Reports can contain paths, UI text and images. Review them before sharing or sending to an external agent. Optional captures use local Unity and ULoop.

## License

[MIT](LICENSE). Pillow, PyYAML and NumPy are installed separately under their respective licenses.
