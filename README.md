# ViewportAtlas

Unity 双屏适配巡检工具。使用 ULoop 在编辑模式模拟宿主界面，比较普通竖屏、Duo 竖屏和 Duo 横屏。输出单文件 HTML，支持按项目、作者和状态筛选，勾选后导出包含原图和相对路径清单的 ZIP。

## 环境

Windows、Python 3.10+、ripgrep、Pillow、Unity 2022.3 和 ULoop CLI。当前规则面向 Hometown、LoveHouse、ChatRoom 及其 Libra 包。需要本机另备项目和资源。

- 在 duo.py 的 PROJECTS 配置三个项目根目录。
- 在 recipes.py 的 SOFA 配置设施样例 FBX 及同目录贴图。缺失时记录待补。
- bindings.json 保存宿主与子项的映射。edit_rules.json 保存共享模拟规则和项目覆盖项。

## 首次使用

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

打开 Duo-界面适配清单.html 查看结果。模拟样例不能替代运行时切屏和镜头验证。批量执行及任务包说明见 [README.md](README.md)。
