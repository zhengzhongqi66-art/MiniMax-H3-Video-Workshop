# 示例工作流

- [H3-Workbench-(示例工作流).json](<H3-Workbench-(示例工作流).json>)：完整 ComfyUI 工作流，保留模型、采样、T8 接线、布局、原提示词及素材分配。
- [H3-Workbench-(示例项目).zip](<H3-Workbench-(示例项目).zip>)：标准版项目包，RH 用户请先解压，包含九张原参考图、完整剧情提示词和对应参数。
- [H3-Workbench-(生成结果).mp4](<H3-Workbench-(生成结果).mp4>)：这份剧情和素材对应的现有生成结果，1504×832、24fps、294 帧，时长 12.25 秒，带音轨。

## RunningHub 导入

1. 将工作流 JSON 拖入 ComfyUI。解压示例项目 ZIP，保留 `project.json` 和 `assets` 文件夹。
2. 在工坊中使用「导入项目」选择 `project.json`，不要选择 ZIP。上传 `assets` 中的参考图，按原顺序检查并重新分配各段素材。项目 JSON 不会复制图片。
3. 选择平台可用的 H3 模型、VAE、CLIP、LoRA 和放大器，检查其他节点是否可用。
4. 提示词优化默认关闭。需要优化时，取消完整 T8 增强器的忽略状态，确认 `enhanced_prompt` 直接接到 `prompt_optimizer`，配置模型或渠道，再开启工坊的提示词优化。
5. 通过官方创建视频与保存视频节点输出。
