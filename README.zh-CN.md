<p align="center"><img src="docs/brand/header.png" width="100%" alt="ViewportAtlas · Offline Unity UI previews"></p>

<p align="center"><a href="README.md">English</a> · <b>简体中文</b> &nbsp; / &nbsp; <a href="https://github.com/TristinWen/ViewportAtlas/releases/latest/download/ViewportAtlas-Skill.zip"><b>下载 Skill + CLI</b></a> · <a href="examples/orbit/suite.json">示例清单</a> · <a href="https://github.com/TristinWen/ViewportAtlas/issues">Issues</a></p>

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
python viewportatlas.py init --root examples/orbit --manifest examples/orbit/suite.json --output workspaces/orbit --config workspaces/orbit.local.json
python viewportatlas.py verify --config workspaces/orbit.local.json
```

只需初始化一次。打开 `workspaces/orbit/orbit/480x800/offline.png` 和 `workspaces/orbit/orbit/960x540/offline.png`。系统字体不同，文字效果可能略有差异。

**首次运行会看到什么？** 全景图刻意铺到了屏幕外，两档越界提示会在 `groups.json` 中合并成一组 `Orbit/Panorama`。这种出血符合设计意图。保持文件不变再运行一次 `verify`，应看到 `rendered: 0` 和 `checked: 0`。

只查看出发按钮，无需展开整棵节点树。

```sh
python viewportatlas.py inspect --config workspaces/orbit.local.json --case orbit --size 480x800 --match Launch
```

输出包含 `Orbit/Launch` 和 `[300, 686, 150, 54]`，依次为相对左上角的 x、y、宽度和高度，单位为像素。

安装依赖后，运行 `python viewportatlas.py demo`，打开 `orbit-preview/index.html`，查看两张预览图和背景越界的局部裁剪。需要独立环境时，可先用 `python viewportatlas.py setup` 创建新的虚拟环境，再用它输出的 Python 路径执行后续命令。已有环境可用 `doctor` 自检。

## 换成自己的工程

```sh
python viewportatlas.py init --root "/path/to/Game" --match /UI/ --limit 3
python viewportatlas.py verify
python viewportatlas.py benchmark
```

在独立工作目录执行。自动发现默认选取六档尺寸，可重复传入 `--size 390x844 --size 844x390` 指定尺寸。自动扫描会跳过纯脚本空宿主。需要动态挂载的界面用显式清单和 Composition。字体清单仅供排查，缺失字体可能触发替代。查看 `viewportatlas-output/index.html`，按需打开节点及渲染告警。失败会返回非零状态，检查 `failures.json`，不会覆盖上次成功的验证基线。基准在临时目录比较首轮与缓存轮输出，统计字节数和耗时。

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
| 修复后有没有引入新问题？ | `verify` 将新增、变化和已解决的提示写入 `changes.json`，每次成功后更新基准。 |

## 和 Unity 实拍有多接近？

在一次真实项目验证中，我们用相同输入对比了 **9 个界面 × 6 种分辨率**，共 54 组 Unity 编辑器实拍和离线渲染。

| 指标 | 该样本的结果 |
|---|---|
| 像素符合率 | 逐帧平均 **96.74%**。在 0–255 范围内，RGB 三个通道与 Unity 的差值都不超过 10 才计入。 |
| 布局 | 1,854 个直接匹配的矩形和通过所属文本关联的 318 个 TMP 子网格，四边误差均在 1px 以内。 |
| 文本 | 690 条 TMP 记录的行数和溢出标志均一致，其中只有 6 条溢出正例。 |

这些数字来自私有样本，换工程后需要重新测量。公开的 Orbit 是精简离线样例。要测自己的工程，请打开 Unity 并保持编辑模式，连接 ULoop，在以下命令中指定真实工程配置。

```sh
python viewportatlas.py preview --config workspaces/game.local.json --backend both --force
```

对照每帧的 `unity.png`、`offline.png`、`diff.png` 和 `metrics.json`，确认两端使用了相同的自定义缩放逻辑和运行时数据。

## 交给 AI Agent

渲染、缓存和聚合都由本地 CLI 完成。先让 Agent 读 JSON 摘要，按需打开变化节点的证据。[下载 Skill 压缩包](https://github.com/TristinWen/ViewportAtlas/releases/latest/download/ViewportAtlas-Skill.zip)，把其中的 `viewportatlas` 文件夹解压到 `~/.codex/skills/`。进入解压出的 `viewportatlas` 文件夹，执行 `python -m pip install -r scripts/requirements.txt`，然后新开 Codex 会话。包内已包含离线 CLI 和 Orbit 示例。

> $viewportatlas 按项目配置的分辨率离线检查商城和背包，只报告新增问题、节点路径和每组一张局部图。

## 支持范围与参与方式

离线端读取文本序列化的 uGUI 资源、嵌套 Prefab 和支持的布局组件。自定义 C# 不会执行，可通过已审核规则或模拟数据表达项目行为。自定义 Shader、动画、3D 内容和运行时逻辑请回到 Unity 验收。离线端暂不支持二进制 Prefab 和 UI Toolkit。

[矢量 Logo](docs/brand/logo.svg)

**ViewportAtlas 帮你发现了适配问题？** 欢迎给[项目点个 Star](https://github.com/TristinWen/ViewportAtlas)，让更多 Unity 开发者找到它。发现还原差异时，请在 [Issue](https://github.com/TristinWen/ViewportAtlas/issues/new) 附上 Unity 版本、分辨率和可公开的最小复现，避免上传私有素材。

## 隐私与许可

离线渲染器在本机读取工程，不主动上传工程内容。依赖安装会访问配置的 Python 包源。缓存默认放在 `~/.viewportatlas`，可设置 `VIEWPORTATLAS_HOME`。预览图、路径和节点文字可能包含私有数据，分享报告或交给外部 Agent 前请检查。可选实拍使用本地 Unity 和 ULoop。

[MIT 许可证](LICENSE) 适用于本项目。Pillow、PyYAML、NumPy 由用户环境单独安装，分别遵循各自许可。
