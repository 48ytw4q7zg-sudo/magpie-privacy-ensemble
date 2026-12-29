# Contributing

感谢你考虑改进 Magpie Privacy Ensemble。

## 开发环境

- Python 3.13。
- Windows 10/11 x64 是当前受支持的运行目标。
- 单元测试不需要下载模型权重，也不需要安装 PyTorch、ONNX Runtime 或 GLiNER2。

## 提交前检查

在仓库根目录执行：

~~~powershell
py -3.13 -m compileall -q bridge.py scripts tests
py -3.13 -m unittest discover -s tests -v
~~~

同时检查 package.json 和 variants/*/profile.json 均为合法 JSON。

## 代码约定

- stdout 仅用于 Magpie 协议。诊断信息必须输出到 stderr。
- 不记录完整输入文本、识别出的 PII、模型权重路径以外的个人信息或密钥。
- 任何协议字段都要设置上限，并处理 EOF、短读、非法 UTF-8 和无效跨度。
- 检测结果的 start/end 必须是 UTF-8 字节偏移，而不是 Python 字符下标。
- 新的检测类别必须同时考虑 Magpie 的标签语义、置信度、误报风险和测试覆盖。
- 第三方权重、可执行文件、缓存和本机配置不得提交。

## Pull request

请说明变更动机、兼容性影响、验证命令和未覆盖的边界情况。不要在 issue 或 pull request 中粘贴真实 PII、模型权重或 API 密钥。
