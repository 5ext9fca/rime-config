# Rime 配置与同步用户指南

在 Windows、macOS 和 Linux 上同步自定义短语与自动学习词典，自动升级完整雾凇方案和万象模型，并在资源变化后按空闲策略部署。

**个人配置由 chezmoi 分发。** 直接编辑实际 Rime 用户目录下的 `custom_phrase.txt`，例如 macOS 的 `~/Library/Rime/custom_phrase.txt`。该文件是唯一的本地短语源。同步服务不会运行 chezmoi，也不再写入个人补丁、个人 Lua 或 Linux 桌面偏好。

开发架构、协议、实现约束与验证要求见 [PROJECT.md](PROJECT.md)；VPS 安装、备份与恢复见 [服务端部署指南](server/README.md)。

## 1. 安装与首次运行

使用 [uv](https://docs.astral.sh/uv/) 安装客户端。需要 Python 3.9 或更新版本，Windows 建议 3.12 或更新版本。客户端核心无需额外 Python 包。

先安装前端、Lua 和语法模型运行库插件，启动输入法生成 installation.yaml。默认自动安装雾凇、OpenCC、Lua 和万象模型。旧机先阅读[接管步骤](#4-第三方资源升级)。

| 平台 | 使用前准备 | 默认发现位置 |
| --- | --- | --- |
| Windows | 小狼毫、原生 Python；后台任务另需同一安装的 `pythonw.exe`、Windows PowerShell 5.1 和任务计划程序 | `%APPDATA%\Rime` |
| macOS | 鼠须管，在已登录的图形会话中运行 | `~/Library/Rime` |
| Ubuntu | Rime 前端；内置首次词典导入需要 `rime_dict_manager` | `~/.config/ibus/rime`、`~/.config/fcitx5/rime`、`~/.config/fcitx/rime`、`~/.local/share/fcitx5/rime` |

Fedora KDE 也可使用 Linux Fcitx5 客户端。安装依赖：`sudo dnf install fcitx5 fcitx5-rime fcitx5-configtool librime-tools librime-lua librime-octagram python3-gobject`。KDE Wayland 在系统设置的“虚拟键盘”中选择 Fcitx 5，由 KWin 启动；Fedora 的验证覆盖与剩余边界见 [PROJECT.md](PROJECT.md#能力与验证边界)。

Linux 支持 `XDG_CONFIG_HOME` 和 `XDG_DATA_HOME`。不支持 WSL，请使用 Windows 原生客户端。

### 安装客户端

从源码根目录执行 `uv tool install .`。也可以用 Git 地址直接安装，将下面占位地址换成真实仓库地址。

```bash
uv tool install git+https://github.com/<owner>/rime-config.git
rime-sync --version
rime-sync
```

若命令不在 PATH 中，运行 `uv tool update-shell` 并重新打开终端。裸命令只显示帮助。各平台均可从任意目录调用，选项放在完整子命令后面。

### 新设备

```bash
rime-sync target discover
rime-sync init
rime-sync plan --json
rime-sync run
```

init 仅在使用云同步时需要。离线管理可先创建个人短语源，或使用 `rime-sync resources update` 独立安装资源。run 按周期运行一轮，sync 立即发起云同步并保留其余周期策略。watch 持续运行，可用 --sync-on-start 强制首轮同步。run、sync、watch 可用 --refresh-resources 强制首轮检查上游。watch、plan 和 service install 可用 --resources-only 限制为资源维护。

### 升级到 1.2.0

1.2.0 开始双向校验版本。1.x 系列最低为 1.2.0，后续仅允许同一大版本互通。公网地址不变。先备份实际短语、私有配置及同步状态，记录后台服务参数，停止服务和手动 watch。已注册的设备保留身份、令牌和基线，无需重新 init。仍依赖独立短语副本的设备须先在 1.1.0 完成目录切换。

```bash
rime-sync service uninstall
uv tool install --force git+https://github.com/5ext9fca/rime-config.git@v1.2.0
rime-sync --version
```

对照模板补齐已有配置，保留自己的地址、目录和周期。

- [remote.json](remote.json.example) 必须包含 `token_refresh_seconds`（建议 2592000，0 关闭）和 `auto_expand_dictionaries`（建议 true）。删除 token_env，使用本机设备身份。
- [automation.json](automation.json) 必须包含 backups 和 deployment.watch_files，移除 linux_theme。
- [paths.json](paths.json) 必须声明 windows、macos、linux，路径记忆中也不能含 wsl。
- [第三方清单](third-party.json) 仅支持完整 v2 格式。自定义短语是同步清单唯一允许的配置文件。请检查上游和可执行 Lua，再启用资源更新。

用 `rime-sync plan --json` 检查配置，再按原参数重装服务。macOS 示例为 `rime-sync service install --native-sync-builtin --interval 5`。逐词典命令已移除，Windows 使用下文的小狼毫入口。若版本不匹配，请升级两端，保留待确认提交和冲突记录。

### 配置与升级

默认配置根目录为 `~/.config/rime-sync`。显式文件路径优先于 --config-dir 下的文件，缺失时使用包内公开模板。首次实际运行按需复制默认策略，已有设置保留。下文相对配置路径均以用户配置根目录为准。预览不创建配置。

升级前先记录原服务参数并卸载服务。Git 安装可用 `uv tool upgrade rime-sync`，本地源码更新后在源码目录用 `uv tool install --force .`。随后携带原持续参数执行 `rime-sync service install`。卸载时先执行 `rime-sync service uninstall`，再运行 `uv tool uninstall rime-sync`。用户数据独立保留。

### 首次准备个人配置

先安装输入法，初始化用户目录。个人 dotfiles 仓库使用 `.chezmoitemplates/rime/` 保存通用文件和平台补丁。该仓库独立于本项目，未使用这套 dotfiles 的用户也可自行维护 Rime 配置。

| 平台 | 默认目标及专用补丁 |
| --- | --- |
| macOS | `~/Library/Rime` · `squirrel.custom.yaml` |
| Windows | `~/AppData/Roaming/Rime` · `weasel.custom.yaml` |
| Linux | 下列四个标准目录中已初始化的一个 · `fcitx5.custom.yaml` |

Linux 检查 `.config/fcitx5/rime`、`.local/share/fcitx5/rime`、`.config/ibus/rime` 和 `.config/fcitx/rime`。有多个 `installation.yaml` 时默认跳过，在 chezmoi 配置的 `[data]` 下设置 `rimeTarget = ".config/fcitx5/rime"` 等相对路径。重定向的 APPDATA 或 XDG 根目录需在 dotfiles 中显式适配目标和选择规则。`--target` 只影响本服务。

升级前停止旧服务，私有备份项目配置、实际个人文件和同步状态。核对未完成提交及冲突，将修改迁到 dotfiles。保留短语源、词典及同步基线。迁移不会清除 Git 历史中的旧示例。

### 选择或迁移输入法目录

发现多个目录时，明确选择已有目录：

```bash
rime-sync target discover --target /实际/Rime/目录
```

Windows 示例：`rime-sync target discover --target "D:\输入法\Rime"`。

选择保存在私有 `paths.local.json`。记忆目录失效时客户端会停止，不自动新建或切换。迁移后重新发现：

```bash
rime-sync target rediscover
```

首次发现规则可在 [`paths.json`](paths.json) 调整；`--dry-run` 不保存选择。更改目标后重新安装后台服务以更新路径。

## 2. 修改配置与输入偏好

编辑 chezmoi 源目录下的 `.chezmoitemplates/rime/` 文件。以 macOS 为例，检查目标后执行以下命令。

```bash
chezmoi managed -i files ~/Library/Rime
chezmoi apply --dry-run --verbose ~/Library/Rime
chezmoi apply ~/Library/Rime
chezmoi verify ~/Library/Rime
```

不要整目录添加 Rime。排除短语、安装身份、运行时数据、快照和第三方资源。自动部署只读取 `automation.json` 中 `deployment.watch_files` 列出的实际 YAML 和 Lua 文件。新增补丁时按需添加精确相对路径。

| 文件 | 用途 |
| --- | --- |
| [`sync-manifest.json`](sync-manifest.json) | 短语和自动学习词典的管理范围，两类分别由 `enabled` 开关控制 |
| [`third-party.json`](third-party.json) | 雾凇资源与模型上游、文件列表、刷新周期 |
| [`automation.json`](automation.json) | 部署观察列表、日志和备份保留策略 |
| [`native-sync.json`](native-sync.json) | 原生词典维护周期、空闲门槛和重试策略 |
| `remote.json` | 本机 HTTPS 连接配置，由 [`remote.json.example`](remote.json.example) 复制 |
| `device.local.json`、`paths.local.json` | 本机身份、令牌及目录记忆，自动生成 |

禁用同步或缩小清单只停止管理，保留已有目标数据。启用云同步时删除此前已同步的短语源会传播删除，修改前会备份。不要把移出清单当作同步删除。

本机私有配置不进入 Git、镜像或云同步，不要复制其他设备的身份文件。配置、词典和备份目录应放在自己的用户目录中。

### 修改后立即部署

需要立即检查配置效果时，在停止输入后运行：

```bash
rime-sync deploy --dry-run
rime-sync deploy
```

该命令直接部署当前实际目录，不复制或覆盖短语，可能短暂打断输入。它跳过本次部署的空闲和退避，不联网，不下载词典，也不调用 chezmoi。

## 3. 启用多设备云同步

按[服务端指南](server/README.md)为同一用户的设备生成一个统一注册令牌。每台设备使用本机 Rime 生成的唯一安装 ID。已注册设备保留原身份文件。

```bash
rime-sync init
rime-sync sync
```

初始化时输入 HTTPS 地址（例如 `https://example.com`，也接受完整的 `/rime/v1/state` 地址）和隐藏的统一注册令牌。命令联网注册并启用 remote.json，独立设备密钥保存到 device.local.json。注册令牌只用于本次请求。已有身份再次初始化会验证原绑定，不更换密钥。不会修改 installation.yaml。

自动化可用 `rime-sync init --server-url https://example.com --token-stdin`，由安全的标准输入提供令牌。不要将令牌写入参数。网络中断后使用同一地址和令牌重试，保留待确认文件。设备冲突请先核对安装 ID 和服务端列表，禁止复制其他设备身份。

使用自定义连接文件时初始化、运行和安装服务均带上 `--remote-config /路径/remote.local.json`。默认每 30 天自动轮换设备令牌。

### 自动学习词典

**快照传输成功不代表已导入输入法。** 自动合并、导出需要接入 Rime 原生全量同步入口。

Windows（替换为本机实际安装路径）：

```powershell
rime-sync sync --weasel-deployer 'C:\Program Files\Rime\weasel-0.17.4\WeaselDeployer.exe'
rime-sync service install --weasel-deployer 'C:\Program Files\Rime\weasel-0.17.4\WeaselDeployer.exe'
```

Ubuntu Fcitx5 / macOS 鼠须管：

```bash
rime-sync sync --native-sync-builtin
rime-sync service install --native-sync-builtin
```

其他 Unix 前端可配置 `--native-sync-all-command` 包装器，开发约定见 [原生全量同步](PROJECT.md#原生全量同步)。各原生入口不可混用。

默认原生维护至少间隔 15 分钟，失败也等待 15 分钟，键鼠空闲 30 秒后执行；无变化时每小时仍安排一次导出。`sync` 和服务重启不绕过这些限制。`deferred` 表示等待条件满足，收到的快照会保留，不能视为已导入。KDE Wayland 建议持续后台运行以观察空闲；检测不可用时等待锁屏。

macOS 首次空闲维护可能重启鼠须管，以启用及时输出的完成日志，会短暂中断输入；之后已配置的进程不重复重启。

全量入口会自动补齐本机词典名称，仅增加、不移除；服务端授权不足时停止，需维护者扩展范围。支持的内置入口可首次导入范围内远端独有词典，但不会安装其方案或模型。自定义包装器和仅交换快照模式不自动建库。

如果原生维护失败或中断，即使下次省略原生参数，客户端仍会暂停发布本机快照。请保留原状态目录，继续使用原来的原生入口，待限频结束且维护验证成功后恢复发布。等待期间仍可接收其他设备的快照。

未接入原生入口时：

1. 在输入法菜单执行“同步用户资料”，导出本机学习数据。
2. 运行客户端，交换词典快照。
3. 再执行“同步用户资料”，让 Rime 合并；后续客户端运行会上传新快照。

只启用词典时也会检查目标目录的安装 ID。若身份不匹配，请核对目标与设备绑定，保留原有快照。

默认原生快照目录为实际目录下的 `sync/`；修改过 Rime `sync_dir` 时传入 `--rime-sync-dir /实际同步目录`。也可关闭远端同步，以 `--dictionary-store /私有共享目录 --device-id 本机安装ID` 使用共享目录交换快照。

### 处理短语冲突

上传后网络中断时，请保留状态目录。暂停短语同步期间，单独同步词典会保留短语的待确认记录。重新启用后，客户端会核对上次上传结果，再合并后续修改。

短语双方有不同修改时，检查私有状态目录的 `remote/conflicts.json`，将需要的内容合并到 实际 Rime 目录的 `custom_phrase.txt` 后执行以下命令。

```bash
rime-sync sync --resolve local
```

接受服务端短语可用 `sync --resolve remote`，本地文件会先备份。该选项不处理词典分叉。详见[合并、删除与恢复](PROJECT.md#合并删除与恢复)。

## 4. 第三方资源升级

默认每天检查 [雾凇 main](https://github.com/iDvel/rime-ice) 和[万象简体 LTS](https://github.com/amzxyz/rime-wanxiang-data/releases/tag/LTS)，失败 15 分钟后重试。新机首次正常运行自动下载，空闲后备份、安装并部署。请预留模型、暂存和备份空间。跟踪 main 会自动运行该上游的 Lua，请仅配置可信仓库。关闭 third-party.json 的 enabled 可停止管理，model.enabled 单独控制模型。

旧机先让 chezmoi 停止分发 melt_eng 和 radical_pinyin 两个基础方案，保留个人补丁。确认个人修改已迁入补丁后操作。

```bash
rime-sync resources update --dry-run
rime-sync resources check
# 核对上一步列出的待接管文件后执行
rime-sync resources adopt
```

检查会联网并暂存，不写实际资源。接管只批准本轮版本和文件指纹，未空闲时由下次正常运行继续。升级后遇到本地改动会再次停止。强制检查使用 `rime-sync resources update --force`，仍遵守开关和空闲策略。完整升级要求启用自动部署。若回滚部署失败，保留状态目录 third-party 下的事务和备份，排查后重新运行。

## 5. 后台运行

自动安装当前用户的后台服务，无需手写服务文件或使用 sudo：

```bash
# 预览服务定义，不写文件、不调用系统服务管理器
rime-sync service install --dry-run
# 安装、设置用户登录后自动运行，并立即启动
rime-sync service install
# 查询运行状态
rime-sync service status
# 停止服务、取消自动运行并删除服务定义
rime-sync service uninstall
```

| 平台 | 注册方式 | 前提 |
| --- | --- | --- |
| Windows 原生 | 当前用户计划任务 `rime-config-<用户 SID>` | 原生 Python 含 pythonw.exe，任务计划程序可用 |
| Ubuntu | systemd 用户服务 | 当前用户会话可访问 systemd 用户管理器 |
| macOS | launchd 用户 LaunchAgent | 在已登录的图形用户会话中安装 |

Windows 任务在登录时启动，安装后也会立即启动；采用普通用户权限，无控制台窗口。除失败重试外，每分钟有恢复触发器，已有实例时忽略新启动；允许电池供电运行，不设单次运行时限。需要持续停用时请卸载或在任务计划程序中禁用任务，仅点击“结束”会在下个周期恢复。它不是登录前运行的 Windows SCM 服务。组织策略禁止创建任务时会报错，不自动提权。


安装时复用已记忆的实际配置目录，也可用参数明确指定：

```bash
rime-sync service install --target /实际/Rime/目录 --interval 10
```

配置根目录、uv 工具环境内的 Python 路径、目标目录和自定义参数会保存到服务定义中。支持保留 `--device-config`、`--paths-config`、`--paths-state`、`--sync-config`、`--remote-config`、`--third-party-config`、`--state-dir` 及个人词典参数；令牌仍从私有设备配置读取，不复制到服务文件。原生同步包装程序须使用绝对路径。

重复安装会更新并重启服务。迁移配置根目录、Python 或目标目录，或更换启动参数后，应重新安装；只修改同步范围、远端配置或第三方刷新配置，无需重新安装。每个系统用户使用一个服务实例。若已有同名手写服务，安装器会提示先手动迁移，不直接覆盖。

Windows 日志位于 `%LOCALAPPDATA%\rime-config\logs\service.log`。每次后台进程启动时，超过 10 MiB 的旧日志保留为 `service.log.1`；持续运行期间不轮转。查看日志：

```powershell
Get-Content "$env:LOCALAPPDATA\rime-config\logs\service.log" -Tail 50 -Wait
```

其他平台查看日志：

```bash
# Ubuntu
journalctl --user -u rime-config.service -f
# macOS
tail -f ~/Library/Logs/rime-config/stdout.log ~/Library/Logs/rime-config/stderr.log
```

卸载仅移除后台服务，保留输入法配置、私有身份、词典、备份与日志。目标目录失效时也可查询或卸载服务。

手工持续运行可用 `rime-sync watch`，不要与后台服务同时启动。

## 6. 自动维护、日志与备份

`automation.json` 每轮重新读取，自动部署默认等待空闲 30 秒、失败后 900 秒重试。部署配置与词典合并分别记录，部署成功不等于个人词典已导入。

默认状态目录为 `~/.local/state/rime-config/<目标路径标识>/`，可用 `--state-dir` 指定。应用日志在其 `logs/` 子目录中，默认保留 30 天、每文件约 10 MiB 后新建文件。

已完成的受管理备份默认每天清理一次，保留 30 天且每类至少最近 7 份，由 `automation.json` 的 `backups` 控制。失败、中断或无法确认完成的备份保留；同步基线、冲突、待上传数据及私有身份不会被清理。旧自定义策略须补齐 `backups`，如需关闭清理，请设置 `backups.enabled=false`。

手工恢复前先停止后台同步，并分别将补丁写回 chezmoi、短语写回 实际 Rime 目录的 `custom_phrase.txt`。不要直接覆盖正在使用的词典数据库。服务端备份与人工恢复流程见 [服务端指南](server/README.md#维护与备份)，当前不提供异机备份或恢复向导。

## 7. 常见问题

| 情况 | 处理 |
| --- | --- |
| 找不到目录或候选不唯一 | 用 `target discover --target` 指定已有目录；迁移后重新发现并更新后台服务 |
| 应用后输入行为没变 | 检查是否等待空闲部署、完整方案和模型是否齐全；需要立即检查时运行 `deploy` |
| 同步后看不到学习词条 | 检查原生合并是否成功；`deferred` 需等待空闲和维护周期，手动模式需再次执行“同步用户资料” |
| 云同步返回 401 / 403 | 检查设备令牌、服务端设备配置及两端范围授权 |
| 第三方下载失败或网络中断 | 保留现有数据，恢复网络后重试；持续模式会按配置周期重试 |
| 服务端恢复后报告版本回退 | 停止并按人工恢复流程核对数据与基线，不删除状态目录强行继续 |
| 提示词典快照分叉 | 已确认的中间版本会自动重试。若仍报错，保留本地快照和状态目录，核对设备 ID、待上传内容及原生同步前备份。短语冲突选项不能解决词典分叉 |
| KDE 登录后输入法不可用 | 在系统设置的虚拟键盘中选择 Fcitx5，由 KDE 启动；后台同步不会代为启动前端，服务 active 不代表输入法可用 |
| 想停用 Windows 后台任务 | 执行 `service uninstall` 或禁用任务；仅结束进程会被恢复触发器重新启动 |

查看全部选项：`rime-sync --help`。只读查看结构化计划：`rime-sync plan --json`；它不会联网或执行维护，不保证远端合并后的最终结果。平台验收范围、开发测试和实现限制统一见 [PROJECT.md](PROJECT.md)。
