# MiniMax H3 视频工坊

管理图片、视频和音频素材，按片段编排并生成长视频。

基于 ComfyUI 的 MiniMax H3 Ref2VA 视频创作节点，当前版本为 **0.1.0rc13**。

## 功能

- 图片、视频、音频统一管理，支持上传、排序和逐段分配。
- 每段独立填写 H3 提示词，通过 `@` 插入本段参考素材。
- 分段标签与时间轴视图，支持秒／帧编辑和片段衔接。
- 支持两阶段采样、AV Latent 续接、锁定原音和静音。
- 支持逐段缓存、恢复、重跑，以及项目 ZIP 导入导出。
- 输出图像、音频与帧率，连接 ComfyUI 官方节点保存成片。

## 安装

需要 ComfyUI 0.45.0 或更新版本，以及可运行 MiniMax H3 的模型和环境。

在 `ComfyUI/custom_nodes` 目录打开终端并执行：

```bash
git clone https://github.com/zhengzhongqi66-art/MiniMax-H3-Video-Workshop.git ComfyUI-H3-Director-Workbench
```

也可以下载仓库 ZIP，解压后将文件夹命名为 `ComfyUI-H3-Director-Workbench`，放入 `ComfyUI/custom_nodes/`。

安装或更新后重启 ComfyUI，并刷新浏览器页面。已有安装时更新原目录，避免安装重复副本。

依赖使用 ComfyUI 现有环境。仓库不包含模型、VAE、CLIP、LoRA、放大器权重和用户素材。

## 开始使用

1. 搜索并添加 **MiniMax H3 视频工坊**，菜单分类为 `MiniMax H3/视频工坊`。
2. 连接 `model`、`video_vae`、`audio_vae` 和 `clip`。
3. 上传素材，将需要的图片、视频或音频分配给相应片段。
4. 为每段填写提示词，设置时长、尺寸、声音和衔接参数。
5. 将 `images / audio / fps` 连接到官方 `CreateVideo`，再连接 `SaveVideo`，加入队列生成。

示例工作流见 [example_workflows](example_workflows/)。

### 素材引用

素材上传后进入素材库，分配到片段后才成为该段的模型参考。输入 `@` 可选择本段素材；本段同类素材的顺序决定 Picture / Video / Audio 编号。

调整素材顺序不会改写提示词中已有的编号，需确保引用编号与素材顺序对应。

### 声音

普通参考音频按片段设置区间；如需保留全片原音，在主操作区选择锁定原音及共用来源。新增片段会沿用该来源，切回生成声音或静音后停用原音主轨。

### 片段衔接

输出为 24fps。每段时长包含衔接的重复前缀，合并时去掉重复部分。例如两段各 192 帧、衔接 22 帧，最终输出 362 帧。

### 参考画面

图片和视频默认保留源比例与内容，按 H3 的尺寸要求处理。高级设置可指定参考画布、源区间、视频用途和画面适配；降低参考分辨率可减少编码负担，也可能损失细节。

### 采样与输出

SelfLift 使用 Euler；关闭 SelfLift 后可选择其他原生采样器。外接 `SAMPLER` 或 `SIGMAS` 时，对应控制由外部节点接管。

标准输出为完整 `IMAGE / AUDIO / fps`，交由 `CreateVideo → SaveVideo` 编码和预览。低内存模式保留 `VIDEO` 输出，可直接连接 `SaveVideo`。

节点注册 ID 为 `H3DirectorWorkbench`，输入输出接口保持兼容。当前为候选版本，模型效果和资源需求取决于素材、配置与运行环境。

## 开发

贡献代码、运行测试和打包的方法见 [贡献指南](CONTRIBUTING.md)。

## 许可

本项目以 GPLv3 组合衍生发行。完整许可和第三方来源见 [LICENSE](LICENSE)、[NOTICE](NOTICE) 和 [LICENSES](LICENSES/)。模型与素材授权由其提供方单独规定。
