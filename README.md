# ViewportAtlas

Unity 双屏适配巡检工具。使用 ULoop 在编辑模式模拟宿主界面，比较普通竖屏、Duo 竖屏和 Duo 横屏。输出单文件 HTML，支持按项目、作者和状态筛选，勾选后导出包含原图和相对路径清单的 ZIP。

## 环境

Windows、Python 3.10+、ripgrep、Pillow、Unity 2022.3 和 ULoop CLI。Libra 适配器面向 Hometown、LoveHouse、ChatRoom 及其 Libra 包。需要本机另备项目和资源。

- 在 adapters/libra/projects.py 的 PROJECTS 配置三个项目根目录。
- 在 adapters/libra/recipes.py 的 SOFA 配置设施样例 FBX 及同目录贴图。缺失时记录待补。
- bindings.json 保存宿主与子项的映射。edit_rules.json 保存共享模拟规则和项目覆盖项。

## 通用 UGUI 项目

指定陌生 Unity 项目根目录会自动选择 ugui。省略根目录沿用 Libra 三项目模式。要在已登记的项目上强制走通用路径，显式添加 --adapter ugui。

~~~powershell
python -X utf8 edit_scan.py --root D:/MyGame
python -X utf8 edit_preview.py --root D:/MyGame --plan-only
python -X utf8 edit_preview.py --root D:/MyGame --host Assets/UI/A.prefab
python -X utf8 edit_preview.py --root D:/MyGame --report
~~~

扫描支持 Assets 和嵌入式非 Unity 包里的文本序列化 UGUI Prefab，跟踪 RectTransform、根 Canvas、变体和嵌套引用。场景引用作为独立使用的线索。仅嵌套使用且没有根 Canvas 的资源默认随父级显示。名称不决定角色。场景内没有 Prefab 的 UI、二进制资源和 UI Toolkit 不在扫描范围内。脚本运行后才创建的内容需要额外配置。输出按项目路径隔离在 workspaces 下。

扫描和截图都可传 --config local.json。每次运行使用同一配置。示例

~~~json
{
  "defaults": {"author": "UI Team"},
  "overrides": {
    "Assets/UI/A.prefab": {
      "role": "prefab", "layout": "partial", "body": "Card",
      "reference": [1080, 1920], "match": 0.5,
      "activate": ["Card"], "texts": {"Card/Label": "示例文字"}
    },
    "Assets/UI/B.prefab": {"role": "child"},
    "Assets/UI/C.prefab": {"layout": "full", "fillRoot": true}
  }
}
~~~

优先使用显式 reference 和 match，其次读取根 CanvasScaler，缺少时按 1 像素每单位预览。外部场景 Canvas 的缩放可放在 defaults。full 检测漏底，partial 按 body 相对路径比较比例，未声明用途的界面交给人工复核。needs 可写明无法模拟的依赖，记录待补。角色支持 prefab、child、support。

## 扩展适配器

adapters/__init__.py 负责选择模块和输出目录。新增模块需注册 CLI 名称和工作区规则，实现 rules、scan、compile_plans、source、infer_layout、group、build，并声明 rescan。共享引擎处理分辨率、ULoop、离屏渲染、空图、几何检测、报告和导出。模块通过 header、scale、setup 及可选 allocate、release 模板定制场景。Libra 专用模拟和模型资源处理位于 adapters/libra。

## Libra 首次使用

在仓库目录运行以下命令，生成清单并离线核对配置。

~~~powershell
python -m pip install -r requirements.txt
python -X utf8 edit_scan.py
python -X utf8 edit_preview.py --simulation-only --plan-only
~~~

确认 Unity 项目处于编辑模式后，先试单个宿主。

~~~powershell
python -X utf8 edit_preview.py --project Hometown --host ProfileWindow
~~~

指定 --host 或 --selection 时默认快速验证。终端打印每个宿主的 preview.jpg，直接打开即可核对各分辨率。2 到 10 个有效宿主还会生成一张总览图。原始 PNG 和尺寸数据保存在 quick-runs 下。不会更新全量 HTML 或生成 ZIP。

## 快速验证

~~~powershell
python -X utf8 edit_preview.py --selection "D:/任务/tasks.json" --keep 5
python -X utf8 edit_preview.py --project LoveHouse --host LoveIslandUpgradeWindow --items 3
~~~

- --quick 可强制仅截图。--report 可将指定宿主合并到全量 HTML。未指定宿主或任务包的批量巡检沿用全量报告流程。
- --keep 默认保留最近 3 批。成功生成新预览后，只清理 quick-runs 内带完成标记的旧批次工具输出，不清理全量报告资源。长期保留的截图请另存。
- --items 可指定 1 至 10 行样例，适用于开启列表模拟且只有一个 Item 模板的布局。恋爱岛升级默认两行，可用三行做压力验证。
- 编辑器重载时最多等待约一分钟。执行失败或空图可在对应批次 pending.json 查看原因。

全量报告为 Duo-界面适配清单.html。模拟样例不能替代运行时切屏和镜头验证。批量执行及任务包说明见 [README.md](README.md)。

## 分辨率与执行说明

在 settings.json 中设置默认 profile 和 guide。初始值是 Duo 和 README.md。也可单次指定，扫描与截图命令都接受这两个参数。

~~~powershell
python -X utf8 edit_preview.py --profile Phone --guide README.md --plan-only
~~~

去掉 --plan-only 才会请求截图。README.md 是给接收者的只读审核说明。可改用自定义 .md 文件（相对于仓库或绝对路径）。文档全文会嵌入报告并作为 instructions.md 打包，请仅选择可分享的内容。工具不执行 Markdown 中的命令。

profiles 下可新增命名方案。每项依次为显示名称、宽、高和布局模式，模式支持 portrait、widePortrait、landscape。第一项作为比例与重叠对照。reference 是 Unity 竖屏设计参考尺寸，横屏自动交换宽高。不同方案独立缓存，仍共用一个 HTML 输出文件。复跑其他方案的任务包时请指定对应 --profile。
