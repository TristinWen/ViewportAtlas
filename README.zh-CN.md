<p align="center"><img src="docs/brand/header.png" width="100%" alt="ViewportAtlas · Offline Unity UI previews"></p>

<p align="center"><a href="README.md">English</a> · <b>简体中文</b>  · <a href="https://github.com/TristinWen/ViewportAtlas/releases/tag/v1.0.0">1.0 已发布下载包</a> · <a href="https://github.com/TristinWen/ViewportAtlas/releases/download/v1.0.0/ViewportAtlas-Skill.zip"><b>Skill + CLI ↓</b></a> · <a href="https://github.com/TristinWen/ViewportAtlas/releases/download/v1.0.0/ViewportAtlas-Plugin-1.0.0.zip"><b>Plugin ↓</b></a> · <a href="LICENSE">MIT</a></p>

# 没装 Unity，也能预览 Unity UI

把文本序列化的 uGUI Prefab 和素材交给 ViewportAtlas，**一条 Python 命令就能渲染多种分辨率**。按钮在哪个尺寸出了屏？定位到具体节点，修改后只重跑受影响的画面。

<p align="center"><img src="docs/brand/portrait.png" width="24.3%" alt="Orbit · 480 × 800"> <img src="docs/brand/landscape.png" width="72%" alt="Orbit · 960 × 540"></p>

**同一个 Prefab，两张离线实渲图。** 旋转屏幕后，星球背景的取景变了，出发按钮仍固定在右下角。上图直接来自仓库中的 [Orbit 示例](examples/orbit)。

## 从零跑出第一张图

建议在 Python 3.10+ 虚拟环境中运行。示例已包含所需素材，无需配置 Unity 工程、启动编辑器或接入模型 API。

```sh
git clone https://github.com/TristinWen/ViewportAtlas.git
cd ViewportAtlas
python -m pip install -r requirements.txt
python viewportatlas.py demo
```

打开 **`orbit-preview/index.html`**。两张截图中的 `Orbit/Panorama` 都超出屏幕。这里是刻意保留的背景出血，报告会将两条提示合并成一组。再次运行 `demo`，未变化的画面会命中缓存，输出 `rendered: 0` 和 `checked: 0`。

运行 `python viewportatlas.py doctor` 检查环境。需要独立安装依赖时，可用 `python viewportatlas.py setup` 创建虚拟环境，后续使用它输出的 Python 路径。

要从源码安装 CLI，可在虚拟环境中运行 `python -m pip install .`。切换到仓库以外的目录后，可用 `va demo`、`viewportatlas demo` 或 `python -m viewportatlas demo` 启动示例。

## 换成自己的工程

在仓库目录执行，替换工程路径。`init` 只需运行一次，下面的命令会选取最多三个路径包含 `/UI/` 的候选 Prefab。

```sh
python viewportatlas.py init --root "/path/to/Game" --match /UI/ --limit 3
python viewportatlas.py verify
python viewportatlas.py benchmark
```

自动发现默认选取六档尺寸，可重复传入 `--size 390x844 --size 844x390` 指定尺寸。自动扫描会跳过纯脚本空宿主。需要动态挂载的界面用显式清单和 Composition。字体清单仅供排查，缺失字体可能触发替代。查看 `viewportatlas-output/index.html`，按需打开节点及渲染告警。失败会返回非零状态，检查 `failures.json`，不会覆盖上次成功的验证基线。基准在临时目录比较首轮与缓存轮输出，统计字节数和耗时。

在仓库根目录执行，替换工程和 Prefab 路径。下例使用 Expand 缩放，横屏时自动交换参考宽高。

```sh
python viewportatlas.py render --root "/path/to/Game" --host Assets/UI/Home.prefab --reference 1125x2436 --expand --fill-root --size 1125x2436 --size 1827x2436 --size 2436x1125 --output workspaces/home --summary workspaces/home/report.json
```

需要反复验收时，复制 [suite.json](examples/orbit/suite.json)，修改 `reference`、`sizes` 和 `cases`。用自己的工程根目录、清单、独立输出目录和配置路径执行 `init`。输出应放在 Assets 和 Packages 之外。

| 想解决的问题 | 对应能力 |
|---|---|
| 哪些 Prefab 值得检查？ | `scan --match /UI/` 在 Assets 和内嵌 Packages 下列出候选。 |
| 长昵称、满背包会怎样？ | 通过组合清单覆盖文本、嵌套列表条目，各档共用模拟数据。 |
| 只有一档按钮偏移？ | 在同一布局组内对比至少三种尺寸的控件和文字，用 `checks.layoutGroups` 单列平板等变体。 |
| 先看哪些问题？ | 从 `groups.json` 和局部裁剪图开始，复核裁剪、点击区域重叠、图标拉伸和 TMP 溢出。 |
| 修复后有没有引入新问题？ | `verify` 将新增、变化和已解决的提示写入 `changes.json`，成功后只更新可比较且未冻结的范围。 |

## 2.0 源码版新增能力

运行 `python viewportatlas.py demo --repair`，通过临时覆盖让 Orbit 按钮出屏、恢复，再查看 `orbit-preview/repair.png` 的前后对照。整个过程不改 Prefab。示例固定使用 Pillow 内置字体，便于跨系统比较。实际工程默认沿用自己的字体。

完成 `init` 后，可以按任务选择命令。

| 任务 | 追加到 `python viewportatlas.py` 后的参数 |
|---|---|
| 查看宿主、尺寸和输出计划 | `plan` |
| 只验几何布局，跳过 PNG | `verify --geometry-only --detail summary` |
| 查前三组问题及代表帧 | `verify --detail focus --limit 3 --evidence` |
| 按组取证据 | `focus --id GROUP --detail full` |
| 查看控件的布局计算过程 | `verify --trace` 后执行 `inspect --case ID --size 480x800 --match Launch --fields sourceId,rect,trace` |
| 用固定基线验收修改 | `baseline freeze` 后执行 `verify --detail focus --delta`，审核通过才执行 `baseline accept` |
| 检查结果是否过期、跨会话恢复 | `status` 或 `handoff` |
| 查改动范围、比较多个临时方案 | `impact --since HEAD` 或 `trial --case ID --options trials.json` |
| 更新 Prefab 清单 | `scan --match /UI/ --limit 20`，或用 `scan --full` 重新分类全部资源 |
| 复验受影响的宿主和相邻控件 | `impact --since HEAD --verify` 或 `impact --all --verify` |
| 为 Unity 实拍挑选代表帧 | `sample --limit 3 --calibrate-every 10` |
| 追踪节点的绑定、布局、可见性和检查结果 | `inspect --case ID --size 480x800 --match Label --stages` |
| 减少 Agent 输出中的重复字段 | `focus --dictionary --limit 5 --budget 2000` |
| 比较增量和强制重算结果 | `benchmark --extended --repeat 3` |
| CI 检查新增高风险或证据不足 | `verify --fail-on new --fail-on unknown` |
| 用另一台机器导出的 2.0 编辑器参考图对照 | `compare --reference-dir CAPTURE_OUTPUT` |

这些命令均可指定 `--config FILE`。几何预检使用独立的 `.layout` 工作区，像素检查标为待验。局部复验保留未测范围，并区分删除、隐藏和修复。冻结期间保留已批准证据。`--compare-only` 不更新已批准基线。CI 策略阻断时退出码为 2，检查新增问题时缺少基线也会阻断。运行失败退出码为 1。

<details><summary>场景、证据与自动化</summary>

- 通过 `profiles` 和 `profile` 选择命名尺寸组。`devices` 可按尺寸指定 DPI、缩放模式和左上右下顺序的 `safeInsets`。用例的 `matrix` 可组合状态、语言、条目数、滚动位置。独立命令 `matrix --options FILE` 提供两两覆盖建议，不改写套件。
- 预演文件按方案名提供临时覆盖，例如 `{"move":{"data":{"overrides":[{"path":"Orbit/Launch","anchoredPosition":[50,0]}]}}}`。告警消失后仍需复核相邻控件、未验证范围和其他语言。
- `focus --evidence --max-images 2 --max-pixels 3000000` 优先覆盖高风险组。给 `inspect --fields` 加上 `sourceChain`，可按需定位当前帧工程内的 Prefab 文件和 YAML 行号。
- `breakpoint --case ID --kind KIND --options input.json` 可测文本前缀 `{"axis":"text","path":"Label","text":"Alex Chen"}` 或列表长度 `{"axis":"items","mount":"List"}`。用 `exhaustive` 区分穷举结果和抽样命中的区间。
- `trial --case ID --options candidates.json` 也支持 `{"candidates":[{"path":"Launch","field":"anchoredPosition","values":[[-30,60],[100,250]]}]}`。最多独立测试 24 组覆盖，修改工程前请核对重放数据。
- `benchmark --extended --repeat 3` 将增量编辑结果与强制渲染比对，共享图测试使用临时 Orbit 副本。进程内存峰值覆盖进程整个生命周期，各阶段的采样值可能遗漏短时峰值。
- `serve` 接收单工程离线 JSONL 请求。`watch --interval 2` 监听变化。`costs` 统计文本体量。精确 Token 计量依赖已安装的分词器和本地词表。`--budget` 用 UTF-8 字节数作保守上界，必要状态字段即使超限也保留。
- 如果 TMP 在编辑器中达到字宽调整迭代上限，可以在私有 `assets.local.json` 设置 `{"textShaping":{"monoAutoSize":true}}`，模拟 Mono 浮点舍入和受支持字体的小数字号。启用前先用长名字对照实拍。
- 先运行 `verify`。`impact --verify` 将结果单独写入 `impact.json`，保留已批准的基线。依赖范围不明确时会全量检查。接受修复前，请核对未测范围和可见性损失。
- `sample` 默认仅推荐帧。定期全量校准时，推荐数量可能超过指定上限。加 `--capture` 才会实拍，需要用 Unity 打开对应工程，保持编辑模式并连接编辑器桥接工具。`sample --all --capture` 请求实拍全部帧。
- 用 `snapshot --case ID --name Menu --source state.json --map fields.json` 预览白名单内的状态，或用 `migrate --case ID --name Menu --source bindings.json` 检查旧版绑定。核对后加 `--apply` 保存私有快照或配方。快照中的文本只保留长度。
- `costs --events usage.jsonl` 可纳入提供的会话记录。对于 `{"kind":"image","width":480,"height":800}` 这样的图片事件，只有提供 `tokens` 后才会计入已知 Token 用量。
- `feedback package --destination review.zip` 默认不含图片。分享局部图时可加 `--images --mask-file masks.json`。例如 `[{"rect":[0,0,120,40]}]` 会从屏幕左上角起遮盖 120 × 40 像素。分享前仍需逐张检查。
- `feedback blind --destination questions.zip` 将问卷与本地评分键分开保存。在解压出的 `review.json` 中填写 `reviewerType`（`human` 或 `assisted`）、判定及理由，再在同一工作区运行 `feedback grade --destination review.json`。评分只代表本次复核样本。
- `feedback fixture --group ID` 可预览脱敏复现，指定新的 `--destination FILE.json` 后保存。分享前仍需检查。`feedback score` 可统计本地标注，包括无告警样本。
- `setup --wheelhouse DIR` 用本地 wheel 安装，`--locked` 使用 Python 3.14 参考依赖。设置 `VIEWPORTATLAS_STRICT_CACHE=1` 可绕过小文件元数据索引。两种模式均校验图片和节点摘要。

</details>

## 和 Unity 实拍有多接近？

1.0 复测使用同一工程的 **3 个界面 × 6 档尺寸**。两档横屏的原始 Unity 实拍没有执行工程的缩放逻辑。第二行只替换了这两张图，使用执行过缩放的历史补拍。

| 18 帧对照 | 平均 SSIM8 | RGB 各通道误差 ≤ 10 的像素占比 | 四边误差均 ≤ 1 px 的矩形 |
|---|---:|---:|---:|
| 原始实拍 | 0.9725 | 95.77% | 270 / 306 |
| 对齐缩放行为后 | 0.9912 | 98.78% | 306 / 306 |

SSIM8 使用 8×8 亮度块。300 个矩形直接匹配，6 个 TMP 子网格通过所属文本关联。两组的 60 条 TMP 行数均一致。样本有限，实际结果取决于字体、资源和项目逻辑。要验证自己的工程，请让 Unity 保持编辑模式，连接 ULoop，然后执行以下命令。

```sh
python viewportatlas.py preview --backend both --force
```

对照每帧的 `unity.png`、`offline.png`、`diff.png` 和 `metrics.json`，确认两端使用了相同的自定义缩放逻辑和运行时数据。

## 交给 AI Agent

- **Skill + CLI**。将 ZIP 中的 `viewportatlas` 文件夹放入 `~/.codex/skills/`。进入该文件夹，执行 `python -m pip install -r scripts/requirements.txt`，然后新开 Codex 会话。
- **Plugin**。面向支持本地执行的桌面插件宿主，包含 `plugin.json`、同一份 Skill、脚本和示例。使用一种安装方式即可。

先读摘要，再按需打开裁剪图。1.0 版本跨三个工程的 36 帧抽查中，完整节点 JSON 为 30,771 tokens，三份摘要合计 422 tokens（`o200k_base`）。这里只比较文本，不含图像或整次会话开销。

> $viewportatlas 按项目配置的分辨率离线检查商城和背包，只报告新增问题、节点路径和每组一张局部图。

## 支持范围与参与方式

离线端读取文本序列化的 uGUI 资源、嵌套 Prefab 和支持的布局组件。自定义 C# 不会执行，可通过已审核规则或模拟数据表达项目行为。自定义 Shader、动画、3D 内容和运行时逻辑请回到 Unity 验收。离线端暂不支持二进制 Prefab 和 UI Toolkit。

[矢量 Logo](docs/brand/logo.svg)

**ViewportAtlas 帮你发现了适配问题？** 欢迎给[项目点个 Star](https://github.com/TristinWen/ViewportAtlas)，让更多 Unity 开发者找到它。发现还原差异时，请在 [Issue](https://github.com/TristinWen/ViewportAtlas/issues/new) 附上 Unity 版本、分辨率和可公开的最小复现，避免上传私有素材。

## 隐私与许可

离线渲染器在本机读取工程，不主动上传工程内容。依赖安装会访问配置的 Python 包源。缓存默认放在 `~/.viewportatlas`，可设置 `VIEWPORTATLAS_HOME`。预览图、路径和节点文字可能包含私有数据，分享报告或交给外部 Agent 前请检查。可选实拍使用本地 Unity 和 ULoop。

[MIT 许可证](LICENSE) 适用于本项目。Pillow、PyYAML、NumPy 由用户环境单独安装，分别遵循各自许可。
