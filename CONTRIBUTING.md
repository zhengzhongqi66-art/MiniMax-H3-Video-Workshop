# 贡献指南

## 代码目录

- `workbench/`：节点执行、素材、缓存和成片处理。
- `web/workbench/`：节点界面与交互。
- `vendor/`：带来源声明的内部运行时。
- `tests/`：前后端 CPU 测试。
- `example_workflows/`：示例工作流。

根目录 `__init__.py` 注册节点。修改时保持已有节点 ID、输入输出类型和项目格式兼容。

## 测试

前端使用 Node.js 与内存 DOM：

```bash
npm ci
npm test
```

后端测试使用 ComfyUI 的 Python 环境。将环境变量 `COMFYUI_ROOT` 设置为 ComfyUI 源码目录后执行：

```bash
python -m unittest discover -s tests -p "test_workbench_*.py"
```

这些测试覆盖 CPU 逻辑与接口；模型成片质量、GPU 资源使用和真实浏览器交互需要分别验证。

## 打包

将本次修改加入暂存区后更新文件清单：

```bash
python scripts/package_release.py --refresh-manifest
```

将源码与清单一起提交，再执行：

```bash
python scripts/package_release.py --output <仓库外的发布目录>
```

发布工具要求工作区干净、清单与源码一致，并检查安装包内文件的校验值。

提交仅包含项目源码、通用文档、测试和示例。素材、模型、凭据、机器配置与个人工作笔记保留在本地。
