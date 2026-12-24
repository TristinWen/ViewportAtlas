<p align="center"><img src="docs/brand/header.png" width="100%" alt="ViewportAtlas · Offline Unity UI previews"></p>

<p align="center"><b>English</b> · <a href="README.zh-CN.md">简体中文</a> &nbsp; / &nbsp; <a href="https://github.com/TristinWen/ViewportAtlas/releases/latest/download/ViewportAtlas-Skill.zip"><b>Download Skill + CLI</b></a> · <a href="examples/orbit/suite.json">Example</a> · <a href="https://github.com/TristinWen/ViewportAtlas/issues">Issues</a></p>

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
python viewportatlas.py init --root examples/orbit --manifest examples/orbit/suite.json --output workspaces/orbit --config workspaces/orbit.local.json
python viewportatlas.py verify --config workspaces/orbit.local.json
```

Run `init` once. Open `workspaces/orbit/orbit/480x800/offline.png` and `workspaces/orbit/orbit/960x540/offline.png`. Font rendering varies by OS.

**What should you find?** The panorama intentionally extends past both screens. On a fresh run, `groups.json` groups two bounds warnings under `Orbit/Panorama`. A warning invites review. Here the crop is intentional. Run `verify` again without edits and expect `rendered: 0` and `checked: 0`.

Inspect one specific element without loading the entire UI tree.

```sh
python viewportatlas.py inspect --config workspaces/orbit.local.json --case orbit --size 480x800 --match Launch
```

The result includes `Orbit/Launch` and `[300, 686, 150, 54]` in top-left pixel coordinates (x, y, width, height).

After installing dependencies, run `python viewportatlas.py demo` and open `orbit-preview/index.html` for two previews and cropped evidence. For a fresh virtual environment, run `python viewportatlas.py setup` first and use the printed Python path for subsequent commands. Run `doctor` to check an existing installation.

## Bring your own UI

```sh
python viewportatlas.py init --root "/path/to/Game" --match /UI/ --limit 3
python viewportatlas.py verify
python viewportatlas.py benchmark
```

Use a dedicated workspace. Discovery picks six default sizes. Repeat `--size 390x844 --size 844x390` to choose your own. Script-only hosts may need an explicit manifest and composition. Discovered fonts are listed for troubleshooting. Open `viewportatlas-output/index.html` and follow node links for warnings. Failed offline frames produce a nonzero exit and `failures.json` while preserving the last verified baseline. Benchmark checks first-run and cached outputs in a temporary directory, measuring bytes and time.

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

In one project, we compared **9 screens × 6 resolutions** against 54 Unity Editor captures with matching inputs.

| Measurement | Observed result |
|---|---|
| Pixel agreement | **96.74%** averaged across frames. Each RGB channel was within 10 of Unity on a 0–255 scale. |
| Layout | All 1,854 directly matched rectangles and 318 TMP submeshes compared via their owners were within 1 px on all edges. |
| Text | 690 of 690 TMP line counts and overflow flags agreed. Only six overflow cases were positive. |

These figures describe a private sample. They do not predict accuracy on a new project. The public Orbit fixture exercises the offline flow only. To measure your own project, open it in Unity Edit Mode with ULoop connected and run the following command using your real project config.

```sh
python viewportatlas.py preview --config workspaces/game.local.json --backend both --force
```

Compare `unity.png`, `offline.png`, `diff.png` and `metrics.json` side by side. Check that custom scaling and runtime data are equivalent on both sides.

## For AI agents

The CLI handles rendering, caching and grouping locally. Give the agent the JSON summary first, then load evidence only for changed nodes. [Download the Skill ZIP](https://github.com/TristinWen/ViewportAtlas/releases/latest/download/ViewportAtlas-Skill.zip), extract the `viewportatlas` folder into `~/.codex/skills/`, and run `python -m pip install -r ~/.codex/skills/viewportatlas/scripts/requirements.txt` (on Windows, run `python -m pip install -r scripts/requirements.txt` from the extracted folder). Start a new Codex session. The ZIP includes the offline CLI and Orbit demo.

> $viewportatlas Check the shop and inventory offline using the configured sizes. Show only new issues, their node paths and one crop per issue.

## Scope and contributions

The offline path reads text-serialized uGUI assets, nested Prefabs and supported layout components. Custom C# does not run. Model project-specific behavior with reviewed rules or mock data. Use Unity for final checks involving custom shaders, animation, 3D content or runtime logic. Binary Prefabs and UI Toolkit are outside the offline scope.

[Logo](docs/brand/logo.svg)

**Did ViewportAtlas catch a layout bug?** A [GitHub star](https://github.com/TristinWen/ViewportAtlas) helps other Unity developers find it. For a mismatch, [open an issue](https://github.com/TristinWen/ViewportAtlas/issues/new) with the Unity version, resolution and a minimal, shareable example. Keep proprietary assets private.

## Privacy

The offline renderer reads local assets without uploading them. Installation contacts your configured Python package index. Local caches default to `~/.viewportatlas` and can be relocated with `VIEWPORTATLAS_HOME`. Reports can contain paths, UI text and images. Review them before sharing or sending to an external agent. Optional captures use local Unity and ULoop.

## License

[MIT](LICENSE). Pillow, PyYAML and NumPy are installed separately under their respective licenses.
