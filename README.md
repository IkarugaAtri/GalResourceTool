# GalResourceTool

面向 Galgame 资源浏览与安全提取的中文桌面工具，提供 Tkinter 图形界面及命令行入口。不运行游戏，也不修改原始资源包；仅用于你有权访问、处理的资源。

**当前版本仅支持标准、未受保护的 XP3 资源包。** 项目名称不限定引擎，未来将按具体格式逐步扩展；目前没有实现其他格式的解析器或通用插件架构，也不是全引擎万能解包工具。

项目地址：https://github.com/IkarugaAtri/GalResourceTool

## 下载独立 EXE

前往 [GitHub Releases](../../releases)，在对应版本的 Assets 中下载 `GalResourceTool.exe`。Windows 用户无需另行安装 Python。若尚无发布版本，请使用下方源码启动方式，或自行构建。

发布附件同时提供 `GalResourceTool.exe.sha256`，可在下载目录中用 PowerShell 核对：

```powershell
Get-FileHash ./GalResourceTool.exe -Algorithm SHA256
Get-Content ./GalResourceTool.exe.sha256
```

请将工具放在独立工作文件夹中，而不是游戏目录中；试听缓存和默认导出目录位于工具旁边。

## 功能与使用

1. 选择一个或多个 XP3 文件，或选择包含资源包的文件夹；选择后自动扫描完整索引，可切换是否搜索子文件夹。
2. 在“全部音频”“全部资源”或文件名前缀分组之间切换，使用文件名通配符筛选。**分组只是文件名前缀启发式，不是声纹识别，不识别人物或说话者。**
3. 点击“预览文件”刷新索引列表。列表最多显示 2000 条，这不等于提取数量限制；提取默认最多 5 条，清空数量框表示全部匹配条目。
4. 选择普通音频后可“试听所选”或“随机试听当前组”。试听会先安全导出并校验到独立缓存，再调用系统关联的**外部播放器**，不是内嵌播放；是否可播放取决于系统关联程序及其格式支持。
5. 将输出位置设为整个游戏目录之外的独立文件夹，再开始提取。提取会生成 JSON 记录，并校验长度及 Adler-32、计算 SHA-256；普通单流 Ogg Vorbis 的时长仅作元数据估算。

### 只读与防覆盖

- 原 XP3 仅以只读方式打开；不写回资源包，不执行游戏或其中的脚本。
- 输出及试听缓存不得位于任一输入资源包所在目录或其子目录中；工具不能推断整个游戏目录边界，仍需自行确认输出在整个游戏目录之外。
- 已存在的输出文件跳过，不覆盖；校验通过后才以独占方式发布导出文件。
- 拒绝危险相对路径、路径穿越及输出路径上的符号链接、junction/reparse point。请仍仅处理可信、已获授权的输入，并保留原始资源备份。

### XP3 支持范围

仅支持当前解析器可识别的标准 XP3（普通及 zlib 压缩索引/分段）。不支持加密、受保护文件、游戏自定义解密或未知格式变体；不会绕过访问控制、加密或其他保护。索引单块上限为 64 MiB，总解压索引上限为 256 MiB；不符合格式、边界或校验要求时会报错，不能保证适用于所有 XP3 游戏。

## 从源码启动

安装 **Python 3.11**，并确保包含 Tcl/Tk 与 `tkinter`（Windows 官方安装器通常提供该组件）。运行时只使用 Python 标准库，无需安装构建依赖即可启动：

```powershell
python --version
python -m tkinter
python ./xp3_gui.py
```

外部播放器调用基于 Windows 系统关联，当前主要面向 Windows。命令行可查看帮助：

```powershell
python ./xp3_tool.py --help
python ./xp3_tool.py list --help
python ./xp3_tool.py stats --help
python ./xp3_tool.py extract --help
```

## 本地构建与测试

在仓库根目录使用 PowerShell 运行构建脚本（脚本负责准备虚拟环境并安装构建依赖）：

```powershell
pwsh ./build_exe.ps1
```

构建产物为 `dist/GalResourceTool.exe`。如需手动验证和构建，可使用 Python 3.11：

```powershell
python -m pip install -r requirements-build.txt
python -m unittest discover -v
python -m PyInstaller --noconfirm --clean --onefile --windowed --name GalResourceTool xp3_gui.py
```

## 发布版本（仓库维护者）

确认代码、测试及构建配置已准备好，并已将要发布的提交推送到远程仓库后，创建并推送版本标签：

```powershell
git tag v0.1.0
git push origin v0.1.0
```

推送 `v*` 标签会触发 GitHub Actions：在 Windows / Python 3.11 上安装构建依赖、运行测试、生成单文件 EXE、计算 SHA-256，并将 EXE 与校验文件上传至对应 GitHub Release。也可从 Actions 页面手动运行工作流；手动运行仅保留构建 artifact，不创建 Release。

## 授权、隐私与许可状态

- 使用前请确认你对相关游戏资源拥有合法访问、提取及使用授权，并遵守适用法律与权利人的条款。购买游戏不当然等于获得复制、传播或再利用其中资源的许可。
- **不要向本仓库、Issue、Pull Request、Actions artifact 或 Release 上传游戏语音、其他游戏资源或提取结果。** 报错反馈请使用自行制作、可公开的最小样本；日志、截图和 JSON 记录中也可能包含本机路径或资源名称，提交前请脱敏。
- 当前仓库**尚未选定或声明许可协议**。公开可见不代表授予源码修改、再分发或其他使用许可；不能将“未选择 license”理解为自动授权。建议仓库主人后续根据意愿选定并明确许可协议；需要额外使用权限时请先联系权利人。
