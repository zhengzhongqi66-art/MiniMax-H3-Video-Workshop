# MiniMax H3 视频工坊

**RunningHub 专用版** · 本仓库的 `main` 供 RH 同步。本地 ComfyUI 请使用[标准版仓库](https://github.com/zhengzhongqi66-art/MiniMax-H3-Video-Workshop-Standard)。

管理图片、视频和音频素材，按片段编排并生成长视频。

基于 ComfyUI 的 MiniMax H3 Ref2VA 视频创作节点，RunningHub 适配版 **v0.1.3+RH**。

## 功能

- 图片、视频、音频统一管理，支持上传、排序和逐段分配。
- 每段独立填写 H3 提示词，通过 `@` 插入本段参考素材。
- 分段标签与时间轴视图，支持缩放滑块、秒／帧刻度尺、时长编辑和片段衔接。
- 支持两阶段采样、AV Latent 续接、锁定原音和静音。
- SelfLift 按权重结构识别 H3 2D 和 3D Latent 放大模型，支持调节 2D 锐度。
- 支持逐段缓存、恢复、重跑和单段音画导出。RH 版导入和导出项目 JSON，素材另行上传。
- 输出图像、音频与帧率，连接 ComfyUI 官方节点保存成片。

## RunningHub 部署

从本仓库的 `main` 同步，插件目录名保持为 `MiniMax-H3-Video-Workshop`。节点显示名为「MiniMax H3 视频工坊」，注册 ID 为 `H3DirectorWorkbench`。本版素材库标题旁显示 `v0.1.3+RH`。模型权重由运行环境提供，不包含在仓库内。

## 本地标准版迁移

本地用户如果是从旧地址克隆的标准版，**请先切换更新地址**。在插件的 Git 目录中确认工作区干净、当前分支为 `main`，且尚未拉取 RH 版，再执行：

```bash
git remote set-url origin https://github.com/zhengzhongqi66-art/MiniMax-H3-Video-Workshop-Standard.git
git pull --ff-only origin main
```

如果已经拉取 RH 版、使用 ZIP 安装或有本地改动，请先备份工作流与自定义文件，再按[标准版安装说明](https://github.com/zhengzhongqi66-art/MiniMax-H3-Video-Workshop-Standard#安装)单独安装。两个版本注册相同的 `H3DirectorWorkbench` 节点，不要在同一套 ComfyUI 中同时启用。

## 开始使用

1. 搜索并添加 **MiniMax H3 视频工坊**，菜单分类为 `MiniMax H3/视频工坊`。
2. 连接 `model`、`video_vae`、`audio_vae` 和 `clip`。
3. 上传素材，将需要的图片、视频或音频分配给相应片段。
4. 为每段填写提示词，设置时长、尺寸、声音和衔接参数。
5. 将 `images / audio / fps` 连接到官方 `CreateVideo`，再连接 `SaveVideo`，加入队列生成。

示例：[工作流](<example_workflows/H3-Workbench-(示例工作流).json>)、[素材与剧情项目包](<example_workflows/H3-Workbench-(示例项目).zip>)、[生成结果](<example_workflows/H3-Workbench-(生成结果).mp4>)。导入步骤见 [示例说明](example_workflows/README.md)。

### 素材引用

素材上传后进入素材库，分配到片段后才成为该段的模型参考。输入 `@` 可选择本段素材；本段同类素材的顺序决定 Picture / Video / Audio 编号。

调整素材顺序不会改写提示词中已有的编号，需确保引用编号与素材顺序对应。

### 声音

普通参考音频按片段设置区间；如需保留全片原音，在主操作区选择锁定原音及共用来源。新增片段会沿用该来源，切回生成声音或静音后停用原音主轨。

### 可选提示词优化

默认关闭，使用各段原文。需要优化时，请确认平台提供 [T8 H3 Prompt Enhancer](https://github.com/T8mars/comfyui-minimax-h3-prompt-enhancer-T8)，将完整增强器的 `enhanced_prompt` 直接连接到工坊的 `prompt_optimizer`，取消该增强器的忽略状态。在增强器上直接设置模型、渠道和参数，然后打开工坊的「提示词优化」。

RH 版从工作流中读取增强器配置，不改写提交队列，也不自动切换画布节点的忽略状态。工坊按片段传入原文、时长及参考图像或视频。使用云端服务时，请确认该渠道允许处理相应素材。

### 片段衔接

输出为 24fps。每段时长包含衔接的重复前缀，合并时去掉重复部分。例如两段各 192 帧、衔接 22 帧，最终输出 362 帧。

### 参考画面

图片和视频默认保留源比例与内容，按 H3 的尺寸要求处理。高级设置可指定参考画布、源区间、视频用途和画面适配；降低参考分辨率可减少编码负担，也可能损失细节。

### RH 版 SelfLift 放大

[高级设置说明](ADVANCED_SETTINGS.md)

在“高级设置 → SelfLift → Latent 放大模型”选择平台已提供的 H3 权重。2D Conv v1 支持 1–6 档锐度，默认 1，数值越大越锐。切换到 3D 或不支持锐度的旧 2D 模型时，保留档位，但不应用。旧工作流无需重接节点。

模型名单沿用原有的 ComfyUI `LatentUpscaleModelLoader`，读取 `latent_upscale_models` 分类。无需连接独立放大节点。可选模型包括平台提供的 `minimax_h3_latent_upscaler_2d_conv_v1_fp16.safetensors`。能读取权重信息时，列表会标出 [2D]、[3D] 或 [不兼容]。如果平台尚未挂载权重或没有返回相关信息，列表保留原文件名，可以预选锐度，运行时再按实际权重确认。模型不会打包进工坊，放大结束后仍由 RH 版卸载放大器。

### 采样与输出

SelfLift 使用 Euler；关闭 SelfLift 后可选择其他原生采样器。外接 `SAMPLER` 或 `SIGMAS` 时，对应控制由外部节点接管。

标准输出为完整 `IMAGE / AUDIO / fps`，交由 `CreateVideo → SaveVideo` 编码和预览。低内存模式保留 `VIDEO` 输出，可直接连接 `SaveVideo`。

范围选择“重跑当前片段”时，只输出选中片段的画面与对应声音，自动去掉续接的重复前缀；`frame_count` 为本段实际输出帧数。继续使用同一条 `images / audio / fps → CreateVideo → SaveVideo` 接线即可保存单段。前置片段按需恢复或补跑，后续片段不在本次运行中处理；需要整片时再选择“全部片段”。输出报告的 `output_scope` 区分单段与全片，`complete` 仍表示本次是否处理到全片末尾。

升级工坊运行代码会改变缓存签名，首次重跑可能需要重新生成前置片段；升级后的新缓存仍可按原规则恢复。

帧缓存按设置选择 raw 或 FFV1，每段保存一种画面格式及独立的音画恢复状态；低内存视频输出使用 FFV1。采样预览沿用外接 Model Preview Override，在工坊执行期间最多抽取 16 帧、输出长边不超过 512、帧率不超过 12fps。工坊状态栏显示当前片段及低清／高清阶段，编码、采样、解码与缓存耗时记录在控制台和输出报告的 `segment_timings` 中。

节点注册 ID 为 `H3DirectorWorkbench`，输入输出接口保持兼容。模型效果和资源需求取决于素材、配置与运行环境。

## 开发

贡献代码、运行测试和打包的方法见 [贡献指南](CONTRIBUTING.md)。

## 许可

本项目以 GPLv3 组合衍生发行。完整许可和第三方来源见 [LICENSE](LICENSE)、[NOTICE](NOTICE) 和 [LICENSES](LICENSES/)。模型与素材授权由其提供方单独规定。
