# 构建与验证 AgentDisk

普通用户可以直接[下载安装包](../README.md#下载安装)。以下命令在仓库根目录运行。

## 开发环境

使用 macOS、Xcode Command Line Tools、Python 3.13、Node.js 24 及 Google Chrome。Chrome 用于构建图标和 Playwright 测试。应用运行时使用系统 WKWebView。发布构建还需要支持目标架构的 Rust 稳定工具链。

```sh
python3.13 -m venv .venv
.venv/bin/python -m pip install -r App/requirements-build.txt
npm --prefix UI ci
sh Scripts/build-core.sh
npm --prefix UI run build
.venv/bin/python App/preview.py
```

只运行源码时可将依赖文件换成 `App/requirements.txt`。缺少 Rust 时，本地预览使用 Python 计量目录，发布构建会停止。只启动 Vite 无法连接本机索引、菜单栏或废纸篓。

## 验证和本机打包

```sh
.venv/bin/python -B -m unittest discover -s Tests
npm --prefix UI test
for scenario in --startup --disk --workspace --sessions --media --pictures; do
  .venv/bin/python -B Tests/desktop_smoke.py "$scenario" || exit 1
done
.venv/bin/python -B Tests/desktop_smoke.py
Scripts/build-preview.sh --release
```

测试使用临时用户目录、合成文件和模拟移动操作。原生窗口测试需要图形会话，菜单栏会读取实时系统计数器。安装了 Codex CLI 时，可另行运行 `.venv/bin/python -B Tests/codex_loopback.py`，通过本地模拟服务验证请求内容，无需账户。

| 命令 | 输出 |
| --- | --- |
| `Scripts/build-preview.sh` | 当前架构的 `dist/AgentDisk.app` |
| `Scripts/build-preview.sh --dmg` | 另外生成 `dist/AgentDisk-preview-macOS-<架构>.dmg` |
| `Scripts/build-preview.sh --release` | 生成 `dist/<版本>/<架构>/AgentDisk-<版本>-macOS-<架构>.dmg` 并输出校验值 |

版本来自 `UI/package.json`。默认使用本机架构。推荐分别在 Apple Silicon 和 Intel Mac 上构建，避免混入不兼容的原生依赖。交叉构建可设置 `AGENTDISK_ARCH=arm64` 或 `AGENTDISK_ARCH=x86_64`，同时提供含有目标架构的 Python、扩展模块、PyInstaller 引导程序及 Rust 目标。可用 `AGENTDISK_PYTHON` 指定隔离的构建解释器。切换架构不会自动安装这些依赖。

构建脚本以只读方式挂载 DMG，检查应用签名、版本、图标、前端页面、主程序和“应用程序”链接。发布构建还会逐个核对 Mach-O 架构。在原生机器上，`Tests/check_bundle.py` 会从镜像加载 Rust 库，并在隔离目录中两次启动实际可执行文件，验证 MCP 任务登记、持久化和交付物保留。随后复制应用并以独立的临时用户目录启动图形界面，验证首次扫描已完成且未移动样本文件。交叉构建仅做静态检查，不能替代目标机器上的运行测试。

## 发布到 GitHub

[发布工作流](../.github/workflows/release.yml) 分别在 macOS 26（Apple Silicon）和 macOS 15（Intel）运行器上验证工具链、执行后端测试、构建镜像、运行界面测试及原生冷启动检查。构建任务对仓库只有读取权限。普通代码提交不会发布版本。

1. 更新 `UI/package.json` 及对应锁文件的版本，准备 `docs/releases/v<版本>.md` 和首页下载链接。本地完成上述验证。
2. 修改发布说明后，以 `release: AgentDisk v<版本>` 为提交标题开头推送至 `main`。也可在 GitHub Actions 选择 **Build and release macOS**，在 `main` 手动运行。手动运行默认只构建，需勾选发布选项才会创建 Release。
3. 两份构建都通过后，发布任务会检查主分支提交和标签，上传两份 DMG 及 `SHA256SUMS.txt`，再重新下载核对摘要。已有标签不会被覆盖。

仓库仅保存源码、测试和文档。安装镜像通过 GitHub Releases 分发。当前脚本生成临时签名的应用，不包含 Developer ID 签名或 Apple 公证步骤。
