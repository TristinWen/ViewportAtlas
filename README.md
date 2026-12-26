<p align="center"><img src="docs/brand/header.png" width="100%" alt="ViewportAtlas · Offline Unity UI previews"></p>

<p align="center"><b>English</b> · <a href="README.zh-CN.md">简体中文</a>  · <a href="https://github.com/TristinWen/ViewportAtlas/releases/tag/v1.0.0">1.0 release archives</a> · <a href="https://github.com/TristinWen/ViewportAtlas/releases/download/v1.0.0/ViewportAtlas-Skill.zip"><b>Skill + CLI ↓</b></a> · <a href="https://github.com/TristinWen/ViewportAtlas/releases/download/v1.0.0/ViewportAtlas-Plugin-1.0.0.zip"><b>Plugin ↓</b></a> · <a href="LICENSE">MIT</a></p>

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

To install the CLI from this checkout, run `python -m pip install .` in the virtual environment. From outside the checkout, use `va demo`, `viewportatlas demo` or `python -m viewportatlas demo`.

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
| What changed since my last fix? | `verify` writes added, changed and resolved findings to `changes.json`. Eligible scopes advance unless frozen or in comparison mode. |

## What's new in the 2.0 source tree

Try `python viewportatlas.py demo --repair` to move the Orbit button offscreen with a temporary override, restore it and compare the two images in `orbit-preview/repair.png`. The Prefab stays unchanged. The demo pins Pillow's font so the same text is rendered across operating systems. Other projects use their own fonts by default.

After `init`, choose the smallest query that answers the question.

| Task | Arguments after `python viewportatlas.py` |
|---|---|
| Show hosts, resolutions and output without rendering | `plan` |
| Check geometry without writing PNGs | `verify --geometry-only --detail summary` |
| Find the top three causes and representative frames | `verify --detail focus --limit 3 --evidence` |
| Select evidence by group | `focus --id GROUP --detail full` |
| Inspect a control and trace layout | `verify --trace` then `inspect --case ID --size 480x800 --match Launch --fields sourceId,rect,trace` |
| Review a change against a stable baseline | `baseline freeze`, `verify --detail focus --delta`, then `baseline accept` only after review |
| Check freshness or resume a session | `status` or `handoff` |
| Plan edits or compare named data patches | `impact --since HEAD` or `trial --case ID --options trials.json` |
| Refresh the Prefab inventory | `scan --match /UI/ --limit 20` or `scan --full` to reclassify all assets |
| Recheck affected hosts and neighboring controls | `impact --since HEAD --verify` or `impact --all --verify` |
| Pick representative frames for Unity | `sample --limit 3 --calibrate-every 10` |
| Trace a node through binding, layout, visibility and checks | `inspect --case ID --size 480x800 --match Label --stages` |
| Reduce repeated fields in agent output | `focus --dictionary --limit 5 --budget 2000` |
| Check cached and forced output equality | `benchmark --extended --repeat 3` |
| Gate a previously baselined suite in CI | `verify --fail-on new --fail-on unknown` |
| Compare validated 2.0 editor evidence on another machine | `compare --reference-dir CAPTURE_OUTPUT` |

Each command accepts `--config FILE`. Geometry checks use a separate `.layout` workspace and leave pixel checks pending. Verification keeps untested scopes, separates hidden and deleted nodes, and preserves frozen evidence. `--compare-only` leaves approvals unchanged. CI exits with 2 on a blocked policy, including missing baselines for the new-issue gate. A failed run exits with 1.

<details><summary>Scenes, evidence and automation</summary>

- Use `profiles` and `profile` to select named size sets. Per-size `devices` can specify `safeInsets` in left, top, right, bottom order, DPI and scale mode. `matrix` on a case can vary states, locales, counts and scroll positions. The separate `matrix --options FILE` command suggests pairwise combinations without changing the suite.
- A trial file maps labels to temporary patches, for example `{"move":{"data":{"overrides":[{"path":"Orbit/Launch","anchoredPosition":[50,0]}]}}}`. A disappearing warning alone cannot establish that a fix is safe. Check the adjacent controls, unknown scopes and other languages.
- Use `focus --evidence --max-images 2 --max-pixels 3000000` to prioritize high-risk groups. Add `sourceChain` to `inspect --fields` to locate project-local Prefab files and YAML lines in the current frame.
- `breakpoint --case ID --kind KIND --options input.json` probes text prefixes like `{"axis":"text","path":"Label","text":"Alex Chen"}` or list lengths like `{"axis":"items","mount":"List"}`. Check `exhaustive` before interpreting sampled transitions.
- `trial --case ID --options candidates.json` also accepts `{"candidates":[{"path":"Launch","field":"anchoredPosition","values":[[-30,60],[100,250]]}]}`. Test up to 24 independent overrides. Review the replay data before applying any changes.
- `benchmark --extended --repeat 3` checks incremental edits against forced renders, using a temporary Orbit copy for the shared texture test. Process peak RSS spans the process lifetime. Stage samples may miss short peaks.
- `serve` accepts one JSON request per line for one configured offline project. `watch --interval 2` watches changes. Use `costs` for local text volume. Exact counts require an installed tokenizer and cached vocabulary. `--budget` uses a conservative UTF-8 byte bound and preserves required status fields even when they exceed it.
- For TMP Editor captures that hit the width adjustment iteration limit, set `{"textShaping":{"monoAutoSize":true}}` in private `assets.local.json`. This emulates Mono rounding and fractional point sizes for supported fonts. Compare a representative long name before enabling it for a project.
- Run `verify` first. `impact --verify` writes `impact.json` separately from the approved baseline. Unknown dependencies trigger a full check. Review untested frames and visibility losses before accepting a fix.
- `sample` only recommends frames by default. Full calibration can exceed the requested limit. Add `--capture` for real screenshots with the matching Unity project open in Edit Mode and the editor bridge connected. `sample --all --capture` requests every frame.
- Preview allowlisted state with `snapshot --case ID --name Menu --source state.json --map fields.json`, or check legacy bindings with `migrate --case ID --name Menu --source bindings.json`. Add `--apply` after review to save a private snapshot or recipe. Snapshot text retains length only.
- `costs --events usage.jsonl` includes supplied session events. Image events such as `{"kind":"image","width":480,"height":800}` have unknown token cost unless you supply `tokens`.
- `feedback package --destination review.zip` omits images by default. To share cropped evidence, add `--images --mask-file masks.json`. A mask such as `[{"rect":[0,0,120,40]}]` covers screen pixels from the top left. Review every crop before sharing.
- `feedback blind --destination questions.zip` separates the questionnaire from the local answer key. Fill in `reviewerType` (`human` or `assisted`), verdicts and reasons in the extracted `review.json`. Run `feedback grade --destination review.json` in the same workspace. Scores describe the reviewed sample only.
- `feedback fixture --group ID` previews an anonymized reproduction. Specify a new `--destination FILE.json` to save it. Inspect all material before sharing. `feedback score` uses local labels, including non-alerting samples.
- `setup --wheelhouse DIR` installs dependencies from a local wheel directory. `--locked` selects the Python 3.14 reference constraints. Set `VIEWPORTATLAS_STRICT_CACHE=1` to bypass the small-file metadata index. Frame image and node digests are checked in either mode.

</details>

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

Read summaries first and open crops on demand. In the 1.0 benchmark across 36 frames in three projects, the full node JSON took 30,771 tokens and the three summaries took 422 (`o200k_base`). This measures text only, excluding images and other session costs.

> $viewportatlas Check the shop and inventory offline using the configured sizes. Show only new issues, their node paths and one crop per issue.

## Scope and contributions

The offline path reads text-serialized uGUI assets, nested Prefabs and supported layout components. Custom C# does not run. Model project-specific behavior with reviewed rules or mock data. Use Unity for final checks involving custom shaders, animation, 3D content or runtime logic. Binary Prefabs and UI Toolkit are outside the offline scope.

[Logo](docs/brand/logo.svg)

**Did ViewportAtlas catch a layout bug?** A [GitHub star](https://github.com/TristinWen/ViewportAtlas) helps other Unity developers find it. For a mismatch, [open an issue](https://github.com/TristinWen/ViewportAtlas/issues/new) with the Unity version, resolution and a minimal, shareable example. Keep proprietary assets private.

## Privacy

The offline renderer reads local assets without uploading them. Installation contacts your configured Python package index. Local caches default to `~/.viewportatlas` and can be relocated with `VIEWPORTATLAS_HOME`. Reports can contain paths, UI text and images. Review them before sharing or sending to an external agent. Optional captures use local Unity and ULoop.

## License

[MIT](LICENSE). Pillow, PyYAML and NumPy are installed separately under their respective licenses.
