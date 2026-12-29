# magpie-privacy-ensemble

给 [Magpie](https://usemagpie.ai/docs/zh/plugins) 用的**本地隐私模型插件**（`magpie.privacyModels`）。它把三路本地 PII 检测器合并在一个 Python 桥接进程里，通过 Magpie 的 `pf-serve` 协议对外提供一个可选的脱敏模型：

| 检测器 | 运行时 | 擅长 | 权重体积 |
|---|---|---|---|
| **AstrLink Guard** | int8 ONNX，CPU 批推理 | 中英文邮箱、电话、账号、支付卡、IP、URL、密钥、地址、人名 | 约 39 MB |
| **GLiNER2-PII** | PyTorch（有 CUDA 自动上 GPU） | 多语言人名、地址、邮箱、电话 | 约 1.2 GB |
| **OpenAI Privacy Filter** | `pf-serve`（Vulkan 优先，回退 CPU）+ q8 GGUF | 英文为主的上下文相关 PII | 约 1.6 GB |

三路结果按 **分数高者优先、长跨度优先** 合并去重，再交给 Magpie 做占位符替换。模型权重不随仓库分发（合计约 3 GB），请按下方步骤自备。

## 预设档位

`variants/<id>/profile.json` 是各档位的配置模板：

| 档位 | `profile` | 检测器 | 关键参数 | 说明 |
|---|---|---|---|---|
| `daily` | `daily` | AstrLink | 阈值 0.8 | 最快，只跑 AstrLink；配合 Magpie 自带规则使用 |
| `safe` | `daily` | AstrLink | 阈值 0.5 | 同 `daily`，召回更高 |
| `balanced` | `balanced` | AstrLink + GLiNER2 | `gliner2Budget: 2.0` | 轻量双路 |
| `strict` | `strict` | AstrLink + GLiNER2 + Privacy Filter | 阈值 0.5，`gliner2Budget: 2.5`，`pfBudget: 5.0` | 全量三路，最稳 |

`profile.json` 可用字段：`profile`（`daily` / `balanced` / `strict`）、`threshold`（AstrLink 阈值，默认 0.8）、`gliner2Budget`、`pfBudget`（慢检测器的单请求秒数上限）、`heavy`（`false` 时关闭 GLiNER2 与 Privacy Filter，只留 AstrLink）。

## 安装

### 1. 添加插件

在 Magpie 里搜索「发现 → 非官方插件 · GitHub」，或直接：

```bash
magpie plugin add github:48ytw4q7zg-sudo/magpie-privacy-ensemble
```

浏览器里也可以打开分享页（需要 Magpie 已安装）：`https://usemagpie.ai/p/github/48ytw4q7zg-sudo/magpie-privacy-ensemble`。

插件声明了 `magpie.privacyModels`，只有这一项的插件不会启动 JS 插件宿主，Magpie 只负责在需要时拉起仓库里的 `scripts/run.cmd`，并把用户选中的模型目录追加为最后一个参数：

```
scripts/run.cmd  <模型目录>   →   .venv\Scripts\python.exe bridge.py <模型目录>
```

> 目前 `pf-serve` 运行时只有 Windows 可执行文件，因此插件按 **Windows + Python 3.13** 准备。`run.cmd` 优先使用插件目录下的 `.venv`，还没创建时回退到系统的 `py -3.13` / `python`。

### 2. 准备 Python 环境

找到插件安装目录（`magpie plugin --json` 或 `~/.config/magpie/plugins/node_modules/magpie-privacy-ensemble`），在该目录执行：

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -U pip
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

没有 NVIDIA 显卡时，把 `requirements.txt` 里的 `torch==2.14.1+cu126` 改为 `torch==2.14.1`；bridge 会自动走 CPU。

### 3. 放置模型权重

把权重放到本机的任意目录（下文用 `C:\models\privacy` 举例），每个档位一个子目录：

```
C:\models\privacy\<档位>\
├─ profile.json                 # 从 variants/<档位>/profile.json 复制
├─ astrlink\
│  ├─ model_int8.onnx
│  ├─ model_int8.onnx_data
│  └─ tokenizer.json
├─ gliner2\                     # strict / balanced 需要
│  ├─ config.json
│  ├─ encoder_config\config.json
│  ├─ model.safetensors
│  ├─ tokenizer.json
│  └─ tokenizer_config.json
├─ pf-serve\                    # strict 需要
│  ├─ pf-serve-vulkan.exe       # 没有 Vulkan 时改用 pf-serve.exe
│  └─ ...
└─ privacy-filter-q8.gguf       # strict 需要
```

上游参考（请以各自仓库的许可与文件清单为准）：

- **AstrLink Guard**：AstrLink 开源网关的本地隐私模型，Hugging Face 上的 `QuantumNous/astrlink-guard`。
- **GLiNER2-PII**：`fastino/gliner2-privacy-filter-PII-multi`（Apache-2.0）。
- **OpenAI Privacy Filter**：`openai/privacy-filter`（Apache-2.0）；本插件使用 q8 GGUF 量化与 `privacy-filter.cpp` 提供的 `pf-serve` 运行时（MIT）。

### 4. 在 Magpie 里登记模型

插件选项沿用 Magpie `privacyModels` 的格式，`models[].path` 必须是**绝对路径**：

```json
{
  "models": [
    {
      "id": "daily",
      "name": "极致精简 · AstrLink 0.8",
      "path": "C:\\models\\privacy\\daily",
      "revision": "r1",
      "minScore": 0.5
    },
    {
      "id": "strict",
      "name": "极致安全 · AstrLink+GLiNER2+PrivacyFilter",
      "path": "C:\\models\\privacy\\strict",
      "revision": "r1",
      "minScore": 0.5
    }
  ]
}
```

写入 `~/.config/magpie/plugins.json` 里该插件的 `options`，或在插件页面里编辑插件选项。之后到「设置 → 隐私与安全」就能在 AstrLink Guard、Privacy Filter 旁边看到并选择它们；`revision` 变化或模型文件变化时 Magpie 会重启桥接进程。

## 工作方式

- **协议**：`bridge.py` 在 stdin/stdout 上讲 Magpie 的 `pf-serve` 协议——小端 u32 分帧；加载完成后先输出一行 JSON `hello`（`device` / `gpu` / `ms` / `models` / `profile`），随后按「请求计数 → 每条文本长度+UTF-8 字节 → 命中列表」收发。stdout 只写协议，日志全部走 stderr（Magpie 日志里以 `bridge:` 开头）。
- **AstrLink**：21 个 BIO 标签的 int8 ONNX 模型，510 token 窗口、128 重叠，按 `BATCH = 16` 跨文本合并窗口批推理；只保留 `private_person`、`private_address`、`private_phone`、`private_email`、`account_number`、`secret` 六类。
- **GLiNER2**：`GLiNER2.from_pretrained` 加载，检测 person / address / email / phone；对 `private_person`、`private_address` 只接受长度 ≥ 4 且首字母大写的片段，过滤掉普通小写词。
- **Privacy Filter**：优先启动 `pf-serve-vulkan.exe`，不存在时回退 `pf-serve.exe`，同样按 u32 分帧调用。
- **预算**：GLiNER2、Privacy Filter 是慢检测器，单请求默认上限 2.0 s / 4.0 s（`gliner2Budget` / `pfBudget` 可覆盖），并随文本条数按 `min(1.0, max(0.15, 10 / 文本数))` 收缩；单条文本超过 20 000 字节或一次超过 40 条文本时跳过这两个慢检测器，只跑 AstrLink。
- **冷启动**：AstrLink 在握手前加载完；GLiNER2 / Privacy Filter 在首条请求回答之后才在后台加载，并先用一条假文本预热（torch/CUDA 首次调用可能约 10 s），避免预热耗在真实请求上。

## 已知限制

- Magpie 等待本地脱敏模型的时间硬编码约 15 s；超时后该请求只用规则脱敏。完全重启 Magpie 后的第一条请求可能赶不上桥接进程握手。
- 修改 `bridge.py`、`profile.json` 或插件选项后，需要完全退出并重新打开 Magpie。
- 20 000 字节以上的超长请求、或一次 40 条以上的批量请求不会经过 GLiNER2 / Privacy Filter。
- 仅覆盖文本；图片里的文字不在本插件范围内。

## 目录结构

```
.
├─ package.json          # magpie.privacyModels 声明与市场卡片信息
├─ bridge.py             # 三路检测器桥接（pf-serve 协议）
├─ scripts/run.cmd       # Magpie 调用的启动器：优先 .venv，其次系统 Python 3.13
├─ requirements.txt      # Python 依赖（Windows x64 / Python 3.13）
├─ variants/             # 各档位 profile.json 模板
│  ├─ daily/profile.json
│  ├─ safe/profile.json
│  ├─ balanced/profile.json
│  └─ strict/profile.json
└─ README.md
```

## 许可与致谢

本项目（含 `bridge.py`、插件配置、启动脚本与文档）采用 **MIT + NO ANTHROPIC License (MITNA-Strict-1.0)**，SPDX 标识符 `LicenseRef-MITNA-Strict-1.0`，全文见仓库根目录的 [`LICENSE`](LICENSE)。它是带附加限制的自定义源码可用许可证，**不是** OSI 认可的开源许可证，也不等同于标准 MIT。许可证模板固定取自 [all_license_na](https://github.com/48ytw4q7zg-sudo/all_license_na/blob/main/licenses/MIT_NA_STRICT.md) 的提交 `94f0f02043094db065f2917fd4e66b4baecefef4`，仅替换了 `LICENSE` 原文中的版权年份与版权持有者占位符（`2026` / `Qxw`）。

三路模型与 `pf-serve` 运行时来自各自上游项目，遵循其原始许可（GLiNER2-PII 与 OpenAI Privacy Filter 为 Apache-2.0，`privacy-filter.cpp` 运行时为 MIT），本仓库不重新分发这些权重与二进制。