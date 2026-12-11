# SLAM Analyzer · v0.1

用于离线检查 SLAM3D 建图结果的本地三维工作台。浏览器负责显示，Python 服务只读解析本机结果目录。无需启动 ROS、RViz 或重新运行建图。

## 启动

以 Ubuntu、Python 3.12、Node.js 22.12+ 和 npm 为目标环境。首次安装需要网络，以及 Python venv、开发头文件和 C 编译器，用于安装 LZF 解压模块。可选安装 zenity 使用本地目录选择器。

```bash
git clone git@github.com:carbondioxideox/Rviz-show.git slam-analyzer
cd slam-analyzer
./start.sh
```

启动脚本创建项目虚拟环境，安装锁定的 Python 依赖，按需构建 Vue 前端并打开浏览器。默认监听 127.0.0.1:8765。可用 `./start.sh --no-browser` 关闭自动打开，或用 `./start.sh --port 0 /path/to/run` 启动另一个实例。前台运行时按 Ctrl+C 停止。

## 输入

在「打开目录」中选择一次运行的根目录。也可直接选择含 graph/graph.json 的地图目录。以下为可识别的布局。

```text
run/
  node.log                       # 或 slam3d.log
  version.txt                    # 可选
  maps/
    <map>/
      graph/graph.json           # 必需，含 keyframe 节点和毫秒时间戳
      3D/global.pcd              # 可选
      frame_data/clouds/<ms>.pcd # 可选，按时间戳索引
    SLAM_DATA/<map>/frame_data/clouds/<ms>.pcd
```

若有多幅地图，请选择具体地图并确认它与根目录的日志对应。使用单次运行、单轨迹结果。每个服务实例维护一份当前数据，多个标签页共用。只打开可信的本地目录。

## 使用

- 在 KF 输入框键入编号并回车，或直接点选轨迹上的关键帧、回环弧线及得分点。左键旋转、右键平移、滚轮缩放。右上角工具可聚焦或重置视角。
- 左栏点击状态名筛选事件，点击眼睛调整整类连线的显示。选中的帧对始终高亮。回环分析开关可隐藏检查器中的回环内容、事件面板和连线。
- 时间轴按传感器时间播放，显示已保存的最终图及当前帧。得分面板只画有得分的事件。事件列表可按来源、状态和方向筛选。同向为不超过 30°，反向为至少 150°，其余为斜向。优先使用 FOV 日志方向差，缺失时使用最终图航向差估算。
- 检查器按历史帧到当前帧显示。同一帧的多个尝试可分别选择。匹配结果与仲裁、挂起、恢复、激活分开记录。点「原始日志」核实来源和行号。主检、在线补查和保存补查按尝试来源分类，后续状态单独标注。
- 「双帧点云」按最终图位姿叠加两份单帧 PCD，假设点坐标在对应帧局部坐标系。橙色为历史帧，青色为当前帧。该视图不能还原实际配准子地图或配准前后变换。截图仅保存三维画布。

## 适用范围

首版面向 SLAM3D graph 2.1 及其文本日志。无日志时仅展示图中边及 level，无法推断匹配过程。未输出逐对结果的尝试单列为明细缺失。补查未记录的门限保持为空。不同日志格式、交错的多次建图或多轨迹数据可能需要新适配器。当前读取 binary 和 binary_compressed PCD，每个文件及其解压结果上限 256 MiB，最多预览 45 万点。尚不读取原始 rosbag，也不做真值精度评估。

## 开发

- `adapters/` 将图和 PCD 转换为时间索引及 XYZ 数据，`core/` 定义统一帧模型与插件注册。
- `plugins/loop_closure/` 负责回环解析。发现 JSON 清单后只运行显式注册的内置解析器。新增插件还需要注册 UI。
- `backend/` 提供本机接口。前端位于 `frontend/src/`，使用 Vue、TypeScript、Three.js 和 Canvas 与 CSS 图形。无需 WebGL 时可退回 Canvas 渲染。
- 本地可将默认运行目录写入 `.local/dataset`，初始帧号写入 `.local/initial_kf`。也可在地址后加 `?kf=42`。数据、日志、路径配置和构建产物不入库。

```bash
.venv/bin/python -m unittest discover -s tests -v
(cd frontend && npm run build)
```

测试使用合成数据。仓库不包含真实地图、录包或私有算法源码。
