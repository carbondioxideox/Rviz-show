# SLAM Analyzer · v0.2.0

本机 SLAM 调试工作台，支持 ROS 2 SQLite 录包、SLAM3D 原生结果和其他建图算法的通用结果。浏览器展示各阶段证据，数据由本地服务只读读取。查看已保存的录包或结果无需 ROS 节点。

- **录包**可按录制时间逐帧查看原始点云、点字段范围、IMU 曲线、静态 TF 和话题间隔。点云支持三维旋转、正交投影、按字段着色、筛选、点选和两点测距。消息头时间与包内相对时间分别显示。
- **地图与回环**可浏览三维轨迹、逐帧点云、候选检索、匹配指标和约束历程。未检索、未尝试、配准前拒绝和匹配失败各有明确状态。
- **阶段与配置**按传感器、预处理、去畸变、LIO、关键帧、回环、位姿图、地图、定位、重定位及融合展示证据。选择算法实际导出的阶段事件时可查看输入输出点云、指标与参数。原生运行日志有对应来源。历史包未保存的中间状态显示为未记录。

## 启动

以 Ubuntu、Python 3.12、Node.js 22.12+ 和 npm 为目标环境。首次安装需要网络，以及 Python venv、开发头文件和 C 编译器，用于安装 LZF 解压模块。可选安装 zenity 使用本地目录选择器。

```bash
git clone git@github.com:carbondioxideox/Rviz-show.git slam-analyzer
cd slam-analyzer
./start.sh
```

启动脚本创建项目虚拟环境，安装锁定的 Python 依赖，按需构建 Vue 前端并打开浏览器。默认监听 127.0.0.1:8765。可用 `./start.sh --no-browser` 关闭自动打开，或用 `./start.sh --port 0 /path/to/run` 启动另一个实例。前台运行时按 Ctrl+C 停止。

## ROS 2 录包

打开带有 metadata.yaml 和 db3 文件的已保存录包目录。每次索引最多 400 万条 SQLite 消息，逐帧按需解码。预览 PointCloud2、Imu 和 TFMessage 的 CDR1 消息。其他类型仍能统计数量和包内记录间隔。预览播放只移动查看时间，不发布 ROS 消息。

点云坐标、距离和可见点数以采样后的当前帧为准。强度、环号、线号和雷达 ID 依赖消息中的对应字段。将已有建图结果的绝对路径逐行写入 `.local/related_runs` 后，工作台会根据各结果 `run.json` 的 `source_bag` 匹配录包，在录包页提供建图结果入口。

## 通用数据

点击「打开目录」，选择下列数据目录。也可以直接粘贴单个 `.tum` 或 `.txt` 文件的绝对路径，此时只读轨迹，不关联旁边的点云或回环。目录同时含 SLAM3D 图时优先使用图。

```text
run/
  trajectory.tum       # 必需，也可命名为 trajectory.txt，二者选一
  global.pcd           # 可选，已转换到轨迹世界坐标系的地图
  clouds/0.pcd         # 可选，按位姿从 0 编号，每个点云使用该帧局部坐标
  clouds/1.pcd
  loops.jsonl          # 可选，每行一次尝试
```

轨迹采用 [TUM 位姿格式](https://cvg.cit.tum.de/data/datasets/rgbd-dataset/file_formats)，每行以空格分隔 `timestamp tx ty tz qx qy qz qw`。时间单位为秒，位置单位为米，四元数表示局部到世界的旋转。用于方向比较时请统一前向和向上轴，默认按世界 Z 轴计算航向。换算为毫秒后时间须严格递增，支持空行和 `#` 注释。最多 10 万个位姿，轨迹文件上限 64 MiB。最小示例为

```text
0.000 0 0 0 0 0 0 1
1.200 2 0 0 0 0 0 1
3.000 0 1 0 0 0 1 0
```

`loops.jsonl` 是本平台约定的附加文件，上限 32 MiB。以下两次尝试引用同一对位姿。

```jsonl
{"old":0,"new":2,"phase":"online","status":"rejected","score":0.31,"threshold":0.5,"reason":"匹配得分不足","fov_deg":175}
{"old":0,"new":2,"phase":"save","status":"active","score":0.81,"threshold":0.5}
```

- 必填 `old`、`new` 和 `status`。下标为去除空行和注释后的位姿序号，满足 `0 ≤ old < new < 位姿数`。每次尝试只填一条记录及其最后已知状态。
- 匹配失败用 `rejected`，仅确认匹配通过用 `passed`，确认约束生效才用 `active`。其他可选状态有 `pending`、`suppressed`、`suspended`、`quarantined`、`incomplete` 和 `unknown`。
- 可选 `phase` 支持 `online`、`audit`、`save`、`unspecified`。可附加文本 `reason`、归一化得分 `score` 和门限 `threshold`（0 到 1）、方向差 `fov_deg`（0 到 180°）、换帧后估计视场中心距 `center_distance_m`、非负误差 `ndt_fitness` 及其收敛标志 `ndt_converged`。未知值请省略，平台不从分数或轨迹自交推断成功。
- 只有轨迹时默认关闭回环面板。要查看匹配过程，请由算法按上述约定导出记录。缺少优化快照时仅统计明确的状态，不能复原在线与保存阶段的有效边数。

已有 SLAM3D 结果时可执行以下命令创建通用样例。目标目录必须尚不存在。省略 `--clouds` 可只导出轨迹和尝试摘要。导出会重新按时间编号，只保留逐对摘要，不含批次汇总、仅图边、完整状态历史和原始日志。

```bash
.venv/bin/python -m adapters.export /path/to/run /path/to/new-directory --clouds
```

### 接入其他算法的阶段数据

通用 TUM 目录可增加 run.json 标注算法与运行版本。阶段明细放入 stages.jsonl，每一行是一条 JSON 事件。

```json
{"schema_version":1,"algorithm":"Your Mapper","version":"1.0","mode":"mapping"}
```

```jsonl
{"stage":"preprocess","frame":0,"status":"observed","text":"过滤输入点","metrics":{"input_points":36240,"output_points":28101},"parameters":{"voxel_size_m":0.1},"coordinate_frame":"lidar","input_cloud":"000-input.pcd","output_cloud":"000-output.pcd"}
```

- stage 支持 input、preprocess、deskew、odometry、keyframe、retrieval、registration、graph、mapping、localization、relocalization 和 fusion。
- frame 引用当前轨迹帧号。也可直接用 time_ms 提供该事件的传感器时间。时间为毫秒。status 支持 observed、passed、rejected、skipped、not_attempted、disabled 和 unknown。
- metrics 和 parameters 以具名标量记录，将单位写入键名或说明。coordinate_frame 说明输入输出 PCD 共用的坐标系。input_cloud 与 output_cloud 使用 stage_clouds 下的相对路径。坐标系不同的输入和输出可以各自作为一条事件。
- run.json 可以提供可选的 source_bag 本机录包路径。原生 SLAM3D 目录也支持这两份文件。阶段日志与导出附件来自具体运行，缺少数据时显示未记录。
- 算法继续使用自身流程运行。工作台导入其实际输出。更换算法时以同一录包、坐标基准和时间口径采集两套证据。

## SLAM3D 原生输入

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

若有多幅地图，请选择具体地图并确认它与根目录的日志对应。使用单次运行、单轨迹结果。每个服务实例缓存最近打开的六个数据源，不同标签页可各自保持当前数据。只打开可信的本地目录。

## 回环方向与终端

1. 在左栏「回环分析」选择同向、反向或斜向。地图的青色圆点标记有对应配准尝试的当前关键帧。左栏按记录数计，地图按当前帧去重。单帧可能包含多个方向。仅由最终图得到的边不计为配准触发点。
2. 勾选「仅 FOV 日志」排除以最终图航向估算的条目。没有日志方向差的帧对会被排除，这种筛选不适合估计所有方向的实际分布。
3. 底部「回环终端」默认打开。点击青点或「上一处 / 下一处」在有记录的关键帧之间跳转。播放和拖动时随帧更新，上滚可看最近 12 个有配准记录的关键帧。点击行号核查原文。
4. 终端按当前关键帧归集，展示完整主检批次计数和符合方向的逐对记录。在线补查、保存补查和后续约束历程单独标明。回看时显示的是已保存的结果，不能当作相同传感器时刻已经生效的约束。缺少日志不能证明没有检索。
5. 需要只看有效约束时，在所选方向下点左栏「已生效」，或到「事件列表」按状态和阶段继续筛选。

## 固定帧对回环实验

打开建图结果，在顶部选「回环实验」，也可从「阶段与配置」的回环检索和配准进入。选择查询帧、历史目标和原运行记录。页面显示检索池、视场换帧、配准得分、失败原因和对应日志。

有运行器的 SLAM3D 结果可修改粗重叠率下限、NDT 误差上限和精配准分数下限。每次点击「运行并比较」会按原配置和编辑后的阈值各运行一次。子图以目标雷达为坐标系，逐步显示初值、NDT 输出和精配准输出。两组视角联动。页面地址保留本机实验结果，刷新后可恢复比较。

运行器读取保存的关键帧点云、位姿和配置。原运行分数取自日志。复跑分数取自本次实际配准。结果只到单对配准判定，回环仲裁、约束入图和地图优化仍由建图流程完成。已保存结果可能缺少原运行时的地面就绪状态和当前图快照。

本机运行配置位于 `.local/loop_replay.json`。其中 `dataset`、`version` 指向已核验的原生结果，`home` 对应隔离容器的 `/replay`，原始运行只读挂载到 `/baseline`。`/replay/build` 保存 `run_loop_pair_replay`，`/replay/config` 保存对应的配置及参数资源，`/replay/jobs` 保存逐次实验。`frontend_up` 来自保存轨迹基准中的重力方向，`defaults` 用于预填界面。其他结果仍可检查其已记录的候选与配准数据。

## 全程概览

在底部点「全程概览」或访问 `http://127.0.0.1:8765/?panel=overview`。概览始终统计全方向。主检配准次数按批次统计，补查单列。在线和保存分别取该阶段最后一条优化快照。只有全部批次的候选、去重、通过和拒绝计数均能核对时才汇总批次原因，否则按明确的逐对记录统计。原因占比以全部对应尝试为分母。换帧后视场中心距分组只采用有距离和 NDT 误差的主检记录，显示超限次数与该组总数。距离分界只用于比较。

## 使用

- 在 KF 输入框键入编号并回车，或直接点选轨迹上的关键帧、回环弧线及得分点。左键旋转、右键平移、滚轮缩放。右上角工具可聚焦或重置视角。
- 左栏点击状态名筛选事件，点击眼睛调整整类连线的显示。选中的帧对始终高亮。回环分析开关可隐藏检查器中的回环内容、事件面板和连线。
- 时间轴按传感器时间播放，显示已保存的最终图及当前帧。得分面板只画有得分的事件。事件列表可按来源、状态和方向筛选。同向为不超过 30°，反向为至少 150°，其余为斜向。优先使用 FOV 日志方向差，缺失时使用最终图航向差估算。
- 检查器按历史帧到当前帧显示。同一帧的多个尝试可分别选择。匹配结果与仲裁、挂起、恢复、激活分开记录。点「原始日志」核实来源和行号。主检、在线补查和保存补查按尝试来源分类，后续状态单独标注。
- 「双帧点云」按最终图位姿叠加两份单帧 PCD，假设点坐标在对应帧局部坐标系。橙色为历史帧，青色为当前帧。该视图不能还原实际配准子地图或配准前后变换。截图仅保存三维画布。

## 适用范围

原生适配器面向 SLAM3D graph 2.1 及其文本日志。无日志时仅展示图中边及 level，无法推断匹配过程。未输出逐对结果的尝试单列为明细缺失。补查未记录的门限保持为空。不同日志格式、交错的多次建图或多轨迹数据可能需要新适配器。当前读取 binary 和 binary_compressed PCD，每个文件及其解压结果上限 256 MiB，最多预览 45 万点。原始录包查看独立于建图结果。当前不做真值精度评估，也不由浏览器启动其他算法或修改正在运行的配置。

## 开发

- `adapters/` 将图和 PCD 转换为时间索引及 XYZ 数据，`core/` 定义统一帧模型与插件注册。
- `plugins/loop_closure/` 负责回环解析。发现 JSON 清单后只运行显式注册的内置解析器。新增插件还需要注册 UI。
- `backend/` 提供本机接口。前端位于 `frontend/src/`，使用 Vue、TypeScript、Three.js 和 Canvas 与 CSS 图形。无需 WebGL 时可退回 Canvas 渲染。
- 本地可将默认运行目录写入 `.local/dataset`，初始帧号写入 `.local/initial_kf`。也可在地址后加 `?kf=42`。数据、日志、路径配置和构建产物不入库。

```bash
.venv/bin/python -m unittest discover -s tests -v
node --experimental-strip-types --test tests/loops.test.mjs
(cd frontend && npm run build)
```

测试使用合成数据。仓库不包含真实地图、录包或私有算法源码。
