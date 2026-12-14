# 项目技术说明

本文定义实现约束、协议、平台差异与验证要求。日常安装和操作见 [README](README.md)，服务端部署维护见 [服务端指南](server/README.md)，协作规则见 [AGENTS.md](AGENTS.md)。验收记录中的稳定结论归入对应约束；时间、PID、服务端版本、测试计数和临时证据路径不作为长期规范，历史过程可查 Git 历史及各设备私有记录。

阅读入口：[配置与数据边界](#代码与数据边界)、[合并与恢复](#合并删除与恢复)、[原生同步](#原生全量同步)、[平台约束](#原生维护与桌面会话约束)、[输入行为](#配置资源与输入行为约束)、[验证要求](#开发与验证)。

## 能力与验证边界

支持 Windows 原生、macOS 和原生 Linux；不支持 WSL，不实现异机备份或恢复向导。已实现短语三方合并、HTTPS 短语及快照交换、内置原生维护、第三方词典刷新和用户后台服务。实现存在不等于任意前端或设备都已通过验证。

| 平台或组件 | 已有验证覆盖 | 不得据此推导的结论 |
| --- | --- | --- |
| Windows 小狼毫 | 当前用户任务、新入口、HTTPS、原生 `/sync`、自动部署与 IPC 恢复；用户确认 PiliPlus 短按和长按切换正常 | 新入口重新登录触发来源及图标视觉结果尚未单独完成验证；DLL 引擎测试不代替应用 UI |
| macOS 鼠须管 | HTTPS、内置全量合并、自动部署、失败输出隔离与恢复、新入口；用户确认 UI 和登录启动 | 自定义包装器或其他鼠须管版本需独立验证 |
| Ubuntu Fcitx5 | 配置、原生全量维护、HTTPS、systemd 生命周期及真实登录触发；用户确认 UI | 不推广到 IBus 或其他 Linux 前端 |
| Fedora KDE Fcitx5 | 配置、原生全量维护及 HTTPS；启动竞争修复后用户确认中文输入恢复 | 修复后的整机重启、注销再登录与事件式空闲监听恢复尚未验证 |
| 公网服务端 | TLS/鉴权、CAS、隔离客户端合并、响应丢失重试、完整备份与隔离恢复 | 隔离双客户端不等于两台真实设备；隔离恢复不等于生产灾难切换 |

以上边界汇总已有记录，不表示当前机器实时健康，也不表示本次文档整理重新运行了这些验证。新版本更改相关路径时，按[开发与验证](#开发与验证)重新取得对应层次的证据，不沿用旧运行状态。

## 安装、入口和版本管理

客户端通过 Hatchling 打包，uv tool 安装 rime-sync。开发使用 uv sync、uv run rime-sync、uv build。wheel 只收录 client（含 Windows PowerShell 脚本）和公开策略，源码发行包显式限定路径。用户配置根目录为 ~/.config/rime-sync，直接同步实际 Rime 目录的 custom_phrase.txt。状态根目录仍为 ~/.local/state/rime-config。包内模板只读，运行时不依赖源码目录。

软件版本唯一来源为 client/version.py，Hatch、CLI 和服务端共用。1.2.0 首次清理兼容分支，1.x 接受 [1.2.0, 2.0.0)，以后 N.x 接受 [N.0.0, (N+1).0.0)。仅大版本变更时提高最低版本并清理历史入口。清单、工作流、数据修订号独立。公网双向验证 X-Rime-Sync-Version，严格三段十进制。GET /rime/v1/version 无需凭据，写操作先探测，业务请求仍须鉴权。版本不符在认证前返回 400 unsupported_version，附 version 和 minimum。客户端按失败间隔重试，保留同步状态。

运维统一使用 python -m server devices 和 python -m server backup。客户端、备份进程和 HTTP 服务分别启动。

## 代码与数据边界

| 位置 | 职责 |
| --- | --- |
| `rime-sync`、`client/cli.py` | 入口与参数解析；执行交给 application 层 |
| `client/application/runtime.py`、`workflow.py` | 初始化、周期循环与工作流编排 |
| `client/application/context.py`、`planning.py` | 每轮读取配置并组装依赖，预览与执行共用计划生成逻辑 |
| `client/application/stages.py`、`execution.py` | 业务结果映射、阶段分派、依赖处理及结果发布 |
|  `client/core/plans.py` | 版本化计划契约 |
| `client/config/paths.py` | 跨平台目录发现与私有路径记忆 |
| `client/services/service.py` | 兼容入口，`definition.py` 构建持续参数和定义，`unix_service.py` 管理 systemd / launchd |
| `client/platforms/windows/windows_service.py`、`client/platforms/windows/windows_service.ps1` | Windows 当前用户计划任务的注册、查询、卸载与恢复 |
| `client/platforms/windows/windows_runner.py` | pythonw 后台入口与 UTF-8 日志 |
| `client/storage/file_lock.py`、`client/storage/windows_security.py` | 跨进程文件锁及 Windows 私有文件 ACL |
| `client/config/identity.py` | 安装 ID 和私有设备身份读取 |
| `client/core/manifest.py`、`client/config/manifest.py` | 纯范围校验与清单读取，`core/scope.py` 保留服务端导入接口 |
| `client/sync/cloud.py`、`transaction.py`、`commit.py` | 调度与加锁、单轮同步事务、增量提交与确认 |
| `client/sync/phrase.py`、`journal.py` | 短语三方合并和回滚、待提交证明及基线 |
| `client/sync/registration.py`、`token_refresh.py`、`authorization.py` | 设备注册、令牌轮换及授权范围核对 |
| `client/core/merge.py`、`client/transport/` | 纯三方比较、HTTPS 传输和协议编解码 |
| `client/sync/exchange.py`、`snapshots.py` | 原生个人词典快照交换与应用钩子 |
| `client/native/`、`client/platforms/windows/weasel_sync.py` | 跨平台全量范围补齐、完成凭据、Windows 原生 /sync 与恢复检查 |
| `client/resources/` | 策略、上游、暂存、差异接管、更新调度和发布事务 |
| `client/deployment/manager.py` | 自动、手动和资源事务共用的观察清单、指纹、重试与凭据 |
| `client/platforms/` | 通过 `platform_execution.py` 分派平台操作，含隔离建库、前端维护和后台服务 |
| `server/app.py`、`server/api/`、`identity/`、`sync/`、`storage/` | WSGI 接口、设备鉴权、SQLite 持久化与授权范围 |
| `server/backup/`、`server/management/` | 完整备份套件、保留策略及独立调度 |
| `tests/` | 临时目录、模拟上游及客户端/服务端集成测试 |

普通配置由外部工具直接管理实际目录，服务仅读取部署观察列表里的文件指纹。实际目录的短语与基线、HTTPS 服务端三方比较并直接同步。个人词典通过原生快照交换。

仓库不存放 Rime 资源。个人范围以 `sync-manifest.json` 为准，第三方刷新范围以 `third-party.json` 为准。

### 模块依赖约束

`tests/test_package_graph.py` 检查包含局部导入的包级依赖图。旧导入入口仅供兼容，业务模块不得引用。Windows 后台启动器可调用 CLI。文件 ACL 属于 storage，Wayland 空闲观察器由 maintenance 管理。平台执行器共享生命周期与外部命令调用，各自分派原生同步和服务操作。

个人数据交换在读取快照前核对本机安装身份，即使只启用词典也必须匹配。原生调度由 manager 管理，session 负责执行前复核范围、保存快照备份、核验回执和导出。成功回执的 names 必须是无重复字符串列表且与本轮执行范围相同。资源事务未恢复时，即使关闭第三方更新也会记录阻塞。

## 实际配置目录的发现与记忆

首次搜索规则位于 [`paths.json`](paths.json)，本机选择保存在私有 `paths.local.json`（Unix 0600、Windows 受保护 ACL；Git 忽略，不进入镜像或同步）。不需要先配置设备令牌：

```bash
# 发现并记住实际 Rime 目录；不联网、不应用文件、不要求令牌
rime-sync target discover
# 只预览，不写记忆文件
rime-sync target discover --dry-run
# 明确选择并记住一个现有目录
rime-sync target discover --target /实际/Rime/目录
# 忽略旧记忆及 device.local.json 内旧路径，重新按项目候选路径搜索
rime-sync target rediscover
```

目录选择优先级为：`--target` → 当前平台的路径记忆 → `device.local.json` 的 `target` → `paths.json` 候选路径。正常运行和成功初始化也会记住选择，`--dry-run` 始终不写记忆。此后直接运行 `watch` 即可复用。显式 `--target` 会成为后续默认目标；使用临时目录验证时可同时指定临时 `--paths-state`。

`paths.json` 按 `windows`、`macos`、`linux` 配置候选目录列表。所有候选都必须是展开后的绝对路径，不递归扫描。模板支持 `{home}`、`{xdg_config_home}`、`{xdg_data_home}` 和 `{windows_appdata}`，也支持 `~`；Windows 直接读取 APPDATA。例如：

```json
{
  "version": 1,
  "required_files": ["installation.yaml"],
  "candidates": {
    "windows": ["{windows_appdata}/Rime"],
    "macos": ["{home}/Library/Rime"],
    "linux": ["{xdg_config_home}/fcitx5/rime", "{xdg_config_home}/ibus/rime"]
  }
}
```

自动发现要求目录存在，并包含 `required_files` 中的所有文件；可调整标记清单，空列表表示只检查目录。WSL 环境明确拒绝运行。多个有效候选不会按顺序盲选，必须用 `--target` 消除歧义；完全没找到时提示修改候选配置。

已记住的目录或身份配置目录失效时直接报错，不悄悄切换到其他输入法，也不自动创建原路径。持续模式每轮重新检查目标目录是否仍存在，但不会运行中切换目标；修改路径后重启服务。显式指定的目标也必须已存在，且所有路径拒绝符号链接。

`--paths-config FILE` 选择另一份发现规则；`--paths-state FILE` 选择另一份私有记忆文件，默认是设备配置同目录的 `paths.local.json`。记忆按平台分别保存，不含令牌，不应放入实际 Rime 目录。多份设备身份需要独立路径记忆时显式指定不同 `--paths-state`。

## 初始化本机配置

首次使用运行：

```bash
# macOS 通常可直接自动检测
rime-sync init
# Ubuntu 按实际输入法选择目标目录
rime-sync init --target ~/.config/fcitx5/rime
```

init 读取真实 installation_id，验证 HTTPS 地址，通过统一注册令牌注册。发送前将随机候选凭据和地址、目标、设备绑定写入私有 *.pending.local.json，失败后使用同一候选重试。确认后原子写入 device.local.json 和 remote.json，再清理候选。仅留存独立设备令牌，Unix 0600 或 Windows 受保护 DACL。重复初始化使用原设备身份验证。离线发现目录仍用 target discover。

## 短语与词典的范围配置

同步清单 v1 只允许 custom_phrase.txt，配置开关和文件列表共同控制短语同步。

`dictionaries.enabled/names` 单独授权自动学习词典。第三方文件由各客户端独立维护。缩小或禁用范围均保留已有数据。

## 文件、备份与失败处理

持远端锁直接读写实际目录的 custom_phrase.txt，检查安装身份与路径，提交前及写入前复核内容。先备份再原子替换，遇到并发编辑保留修改。关闭远端同步时仅观察部署指纹。原生同步目录可位于实际目录下，状态、凭据和备份必须独立。

## 合并、删除与恢复

比较基线、本地和服务端短语。首次两端内容不同或双方分别修改且结果不同时保存冲突副本。检查并手工合并后用 `sync --resolve local` 提交，或用 `sync --resolve remote` 备份后接受远端。用 JSON null 传播删除，不能由远端字段缺失推断删除。服务端按用户版本执行 CAS，竞争或响应丢失后重新拉取。客户端逐项核对 PATCH 响应中的短语与本设备词典，短语删除必须显式确认 null。确认缺失或不一致时保留 pending 与旧基线。

升级前私有备份旧源文件和同步状态。旧的普通配置待提交记录会阻止同步，须人工核对后单独归档旧配置部分。保留设备绑定、短语、词典和版本记录。冲突选边只作用于短语。


每个设备只能更新自己名下的快照。重复提交相同内容不增加版本，不累加词频。发生同设备 ID 的词典分叉时停止并保留双方，不能将两台机器配置为同一个 ID。服务端有本机快照但本地快照缺失时会恢复到本机同步目录，若待上传内容与远端不同则先停止核对。数据库导入仍须原生合并。

GET 返回的本设备快照必须与本地、成功基线、待提交快照或先前确认的中间版本一致。原生导出前，将基线之外已核对的快照按词典名记录到私有 `remote/pending.json` 的 `confirmed_dictionaries`，保存原始字节的 SHA-256 和服务端版本。连续 PATCH 失败或 CAS 冲突时保留这些依据，仅向服务端发送协议字段。新基线落盘后清理已发布词典的记录，范围外或禁止发布的词典继续保留。不得以 tick 大小推断版本先后或自动放行未知分叉。

`remote/baseline.json` 记录服务端成功版本、短语合并基线和词典处理模式（`snapshots-only` 或全量 `native-all`）；它不代表 Rime 配置已重新部署。其中 phrase_sync、snapshot_transfer、dictionary_application 分别记录短语同步、快照传输和词典应用状态。网络中断、版本冲突或上传响应丢失都可重试；本地尚未上传的修改不丢弃。数据库恢复导致服务端版本回退时客户端停止，先核对数据再归档客户端旧基线、使用新状态目录重新同步，不自动重置版本。

## API

`client/core/protocol.py` 定义 v1 路径、文本编解码、状态响应构造和结构校验。服务端仅通过 `server.shared` 引入。客户端由 `client/config/remote.py` 校验连接配置，`client/transport/api.py` 的 RemoteClient 封装六个操作，HTTPS 层负责写前探测、版本头、响应上限和错误分类。同步业务不拼接 URL。离线测试 `tests/test_interaction.py` 将 urllib 请求转交给 WSGI 和临时 SQLite，不覆盖公网 TLS。

扩权后重新拉取的用户与设备必须匹配首次 GET，修订号不能低于首次 GET，即使还没有本地基线。暂停短语同步期间，词典提交与基线更新均须保留待确认的短语，包括 null。恢复短语同步后再核对并清理。

除注册外的业务请求使用 `Authorization: Bearer <device-token>`。用户和设备身份由服务端令牌配置决定，不接受请求体伪造身份。

- `POST /rime/v1/devices/register` 使用用户注册 Bearer，正文仅 device 和随机 token。成功返回 status=registered、user、device。相同候选幂等，冲突或用户超过 128 个保留 ID 返回 409，全局每分钟超过 60 次返回 429。SQLite enrollment、credentials 和 reserved_tokens 分别保存注册摘要、设备轮换记录和禁用复用的历史摘要。注册维护见[服务端说明](server/README.md#设备令牌与范围维护)。
- `GET /rime/v1/state`：返回 `revision`、`user`、`device`、服务端 `scope`、`configuration` 和 `dictionaries`。
- `PATCH /rime/v1/state`：提交 `base_revision`、`configuration` 增量、`dictionaries` 本设备增量。所有更改在一个 SQLite 事务中校验并写入。
- `configuration` 为空对象或仅含 `custom_phrase.txt`，值为 Base64 编码的 UTF-8 文本或 JSON null。
- PATCH 词典为 `{"词典名": "Base64 原生快照"}`；GET 词典外层再按设备 ID 分组。服务端校验快照词典名称和 `/user_id`，拒绝超范围文件。
- 默认请求上限 16 MiB、每用户总状态上限 64 MiB。需要调整时同时修改服务端设置及 Caddy 请求限制；客户端响应上限为 80 MiB。
- 401：令牌无效；403：超出范围；409：状态提交版本冲突、注册冲突或轮换冲突；413：超限；503：存储不可用。错误响应不返回词典内容或凭据。

## 连接、状态与服务端运行模型

仓库模板为 `remote.json.example`，保持禁用和占位地址；首次复制为 Git 忽略的本机 `remote.json`。客户端默认路径和已有服务参数仍指向 `remote.json`。Docker 构建上下文只允许模板，测试镜像将模板复制为 `/app/remote.json`，不打包本机连接设置。不得将本机 remote.json 打包为公开模板。

`remote.json` 配置 HTTPS 地址、同步间隔、失败重试及请求超时，每轮重新读取。凭据来自私有设备身份。客户端验证证书、拒绝重定向；身份来自 Bearer 令牌，不从请求体接受用户或设备身份。

默认状态目录为 `~/.local/state/rime-config/<目标路径标识>/`，可由 `--state-dir` 指定。同一目标必须保持同一状态目录，避免绕过文件锁和管理历史。状态与备份包含个人数据，不应提交 Git。

| 相对状态目录的路径 | 内容 |
| --- | --- |
| `remote/backups/` | 实际短语备份 |
| `remote/baseline.json` | 成功同步的版本、配置及词典基线 |
| `remote/pending.json` | 上传结果不确定时的待确认提交，用于响应丢失恢复 |
| `remote/conflicts.json` | 短语冲突的 base/local/remote 内容 |
| `dictionaries/backups/` | 被替换的原生词典快照 |
| `third-party/receipt.json`、`schedule.json`、`backups/` | 上游版本、调度与刷新备份 |

启用远端与 `--dictionary-store` 互斥。远端失败或冲突时保留本地短语，第三方刷新按独立周期继续处理。`sync` 和显式冲突选边仅作用于首轮。`--dry-run` 不联网、不执行原生命令、不写状态。

服务端由 Gunicorn 托管标准库 WSGI 应用，SQLite WAL 保存每用户版本、短语与各设备快照，以事务检查提交版本。同用户共享短语，每台设备仅能写自己的快照；重复提交相同内容不增加版本。服务端不自行累加词频。

Compose 使用外部 Caddy 网络，容器别名 `rime-sync`、内部端口 8080，无宿主机端口映射。应用以 UID/GID 10001 运行，根文件系统只读，移除 capabilities，启用 no-new-privileges；仅数据卷和临时目录可写。设置和范围清单只读挂载。内部 `/healthz` 检查数据库可读性。业务响应禁止公共缓存，Gunicorn 不记录 access log。

镜像只包含客户端/服务端代码及运行依赖，不包含个人配置、词典或私有身份。测试阶段额外复制测试和项目规则文件；构建范围由 `.dockerignore` 限制。

## 第三方资源升级

third-party.json 仅支持 v2， 使用明确文件清单，按平台选择前端 YAML。雾凇 Git tree 限 256 MiB，锁定提交并核对 Git blob、词典头、方案和关联依赖。模型按 GitHub LTS Release 资产 ID 流式下载，限 1 GiB，要求 SHA-256。摘要证明内容与上游元数据一致，不能保证 Lua 安全。具体操作见[用户指南](README.md#4-第三方资源升级)。

工作流 v7 在第三方阶段检查、暂存并处理接管。review 和 approved 绑定版本、目标、策略及文件前后指纹。cold_word_drop 的 *_words.lua 仅缺失时初始化。上游变更需维护本地清单。观察文件、个人补丁、短语、运行数据始终排除，清单缩小不删除文件。

在 third-party 状态目录保存 cache、schedule.json、backups 和 transaction.json。恢复和发布统一按资源写锁、前端维护锁、部署锁的顺序进入，争用时不阻塞等待。空闲并持有维护锁后复核资源，逐文件备份替换，部署成功且指纹一致才写 receipt.json。失败恢复原文件并重新部署，未完成事务优先恢复，遇到并发修改停止。部署阶段复用成功指纹。更新未启用或尚未到期时保留原资源。

## 自动学习个人词典

本工具从 Rime 原生生成的 `<sync_dir>/<installation_id>/*.userdb.txt` 中仅交换项目清单内词典，保留词条、词频和元数据。每台设备只发布自己的快照，接收其他设备的快照；不传播文件删除，不直接操作正在使用的 `*.userdb` 数据库。词典合并由 Rime 完成，参见 [Rime 同步说明](https://github.com/rime/home/wiki/UserGuide#同步用戶資料) 和 [原生快照恢复/合并实现](https://github.com/rime/librime/blob/master/src/rime/lever/user_dict_manager.cc)。

启用方法：

1. 查看本机 `installation.yaml` 中的 `installation_id`。每台设备必须唯一，不能克隆同一 ID。本工具不改写该文件。
2. 在 Rime 菜单中执行“同步用户资料”，等待完成，以生成本机快照。
3. 指定私有交换目录和本机 ID，运行服务：

```bash
rime-sync watch --interval 10 \
  --target /实际/Rime/目录 \
  --device-id 本机安装ID \
  --dictionary-store /path/to/private-rime-dictionaries
```

以上为可选的共享目录模式：各端使用同一个共享目录，或由独立云盘同步其内容。公网 VPS 模式请启用 `remote.json`，不要同时传入 `--dictionary-store`。只允许同步快照文件，不同步原生 `sync/` 目录中附带备份的配置或第三方文件。可在仓库内用 `private/dictionaries/` 作为本地暂存目录，`private/` 已被 Git 忽略；不同设备的本地暂存目录不会自动联网互通。

默认原生同步目录为目标下的 `sync/`；若 `installation.yaml` 设置了 `sync_dir`，须用 `--rime-sync-dir` 指向实际目录。`--device-id` 须与本机快照中的 `/user_id` 一致，程序会检查收到的快照设备标识及词典名。

接收远端快照后，再执行 Rime 的“同步用户资料”，由 Rime 合并到本机数据库并导出最新快照；服务下一轮发布它。日常新学习的数据也需先由 Rime 导出，服务不会扫描活动数据库。既未启用远端同步也未提供 `--dictionary-store` 时仅应用配置；未生成快照时会提示，不会声称词典已导入。

原生维护使用下节的全量入口。

词典快照在覆盖前备份至状态目录下 `dictionaries/backups/`，写入采用原子替换。交换不作整批回滚，失败可重试，已完成文件保持有效；不会删除快照或清空词条。服务锁仅协调本程序，不能锁住 Rime 或云盘；应等待原生同步完成后交换。修改中的快照会报错，请重试。所有快照和备份均含个人数据，使用私有存储。

按 [用户指南](README.md#5-后台运行) 执行 `service install` 时传入同样的原生参数，即可启用后台合并与交换。内置入口与自定义包装器的验证范围必须分别记录，不能把独立 dict-manager 验收脚本当作生产同步包装器。

## 原生全量同步

Windows 与 Unix 使用平台原生全量同步语义。新部署可用 `--native-sync-builtin`；显式 Windows 入口为 `--weasel-deployer /绝对路径/WeaselDeployer.exe`，Unix 自定义入口为 `--native-sync-all-command`；全量入口互斥，服务安装器会保留入口及 `--native-sync-config` 参数。全量调用仅在独立维护调度到期后执行一次，不为每个词典或每轮云轮询重复执行 `/sync`。

### 独立维护调度

原生维护不得绑定每轮云同步。由根目录 `native-sync.json` 控制，默认最小维护间隔 900 秒、失败重试间隔 900 秒、空闲阈值 30 秒、兜底导出间隔 3600 秒，每轮重新读取。

- `native-all/schedule.json` 在原生调用前持久化尝试时间和输出隔离标记，成功后保存完成时间及变化指纹。进程重启、云同步失败重试和 `sync` 都不清除限频。缺少调度状态且存在历史执行结果时停止。
- 指纹包含活跃数据库文件的路径、大小、修改时间以及各设备快照的内容哈希；不读取或复制活动数据库。没变化则跳过。输入法可能尚有内存中的学习数据，因此一小时到期后仍安排导出，但不会绕过最小间隔或空闲门槛。
- Windows 使用 `GetLastInputInfo` 检查当前会话键鼠空闲时间。30 秒是输入活动门槛，不是对应用未提交预编辑内容的检测。Unix 内置入口使用平台 IdleProvider，自定义包装器按传入阈值判断会话空闲；不假定跨桌面通用 API。
- 接收的新快照保存在原生同步目录，变化指纹一直保留待处理信号，直到成功原生处理后更新。等待期间短语同步及既有安全快照传输继续。原生调用失败当轮停止提交；随后限频等待的云轮次可处理短语，但不发布失败/中断留下的词典输出。HTTPS 和共享目录都在 native.lock 下复核发布许可并读取同一批快照字节。同一状态目录中切换到纯快照模式仍遵守 unsafe 隔离，缺少调度文件且已有执行记录时也暂停发布。
- `native-all/application.json` 及远端基线中的 `dictionary_application` 记录 `status`（success/deferred/unchanged/failed）、原因和 `last_success_at`。`latest.json` 保留实际原生调用结果；模式为 `native-all` 本身不能证明本轮已导入。

### 范围与失败处理

- `native/scope.py` 通过 `storage/inventory.py` 每轮扫描实际目录中的用户数据库名称和原生 `sync/` 下所有设备的 `*.userdb.txt`。校验元数据及路径，拒绝重解析路径、大小写冲突和残留 `.temp.userdb` 等异常数据库。
- 把发现的词典名追加到 `sync-manifest.json`，先备份旧清单；不删除已有名称，不强制开启被禁用的词典同步，dry-run 仅显示计划。清单在扫描期间变化时停止，避免覆盖并发编辑。
- HTTPS 请求先确认服务端允许完整范围，再接收快照和执行原生命令；服务端缺项时报告具体名称并停止，需维护者对齐服务端清单后重建容器。若服务端明确启用按用户动态词典扩展，客户端可按下文 API 申请追加并重新 GET 核对；不能自行扩大静态配置范围。
- 调用前后再次检查范围；运行期间出现新词典时补齐清单并停止本轮上传。内置全量同步须先安全初始化清单内远端独有词典，再执行前端全量同步；自定义包装器未处理的新名称仍报告尚未导入，不把复制成功计为合并成功。
- 调用前保留已有本机快照；Windows 另备份原生会覆盖的同步目录 YAML/TXT 副本。不会复制活动 LevelDB 文件，也不把快照备份描述为全部活动数据库的精确回滚镜像。部分原生合并后失败时保留数据，由原生合并语义支持重试，不手动覆盖数据库。
- 原生命令失败、超时、完成凭据缺失或范围变化时不上传本轮快照，不推进原生成功记录。原生结果单独写入状态目录 `native-all/runs/<本轮ID>/result.json` 和 `native-all/latest.json`；HTTPS 成功版本仍由 `remote/baseline.json` 记录，短语结果也记入该基线。
- `/sync` 附带备份的配置文件留在原生同步目录，不扩大 `configuration.files`，不上传第三方资源。每轮原生快照备份和结果保留在私有状态目录，历史备份仅按下文的完成凭据及保留策略清理。

### Windows 入口与完成判定

`weasel_sync.py` 验证传入目标与小狼毫注册用户目录、安装 ID、原生 `sync_dir` 一致。使用已安装 librime 的只读 YAML 接口读取 `sync_dir`，不改写安装身份。已存在 `WeaselDeployerMutex` 时延后执行，避免与部署程序争用。

运行 `WeaselDeployer.exe /sync`，最多等待 180 秒；小狼毫负责进入维护模式、执行安装检查/配置备份/全量用户词典合并与导出、退出维护。进程退出后必须同时满足：

1. 退出码为 0；本次 PID、时间对应的 INFO 日志唯一。
2. 日志包含 `3 tasks ran: 3 success, 0 failure`，处理词典集合与预检查完全一致，且无 ERROR 行。
3. 所有本机词典快照均已更新且元数据有效。
4. 经 IPC 创建空输入会话、Echo 校验并立即释放成功，确认输入服务可用；不输入文字、不操控 UI。

小狼毫构建可能不记录维护恢复的 INFO 行，恢复必须由独立 IPC 探测确认。失败/超时后先确保本次子进程结束，再尝试有界的恢复维护请求；其他部署程序持有互斥体时不抢占。恢复未确认会记录失败，保留数据重试。已有实机覆盖小狼毫 0.17.4 / librime 1.13.1；其他构建若改变任务或日志格式，会停止并要求适配，不降低成功判据。

### Unix 全量包装器约定

公共同步流程对 Unix 采用相同的范围补齐、先拉取、全量合并导出、再回传规则。平台包装器须通过输入法自身的原生接口处理并发，等待真实完成，不应直接打开输入法正在使用的数据库。不能把仅发出 D-Bus/进程通知的异步命令当作成功包装器；也不假定每个平台都有名为 `/sync` 的相同命令行选项。

执行时通过环境变量提供 `RIME_USER_DIR`、`RIME_SYNC_DIR`、`RIME_INSTALLATION_ID`、`RIME_SYNC_DICTIONARIES`（本机数据库名 JSON 数组）、`RIME_SYNC_IDLE_SECONDS`（空闲阈值）和本轮唯一的 `RIME_SYNC_RECEIPT` 路径。包装器须先检查会话空闲；不满足时不得触发原生命令，写入 `{"status":"deferred"}` 并以 0 退出。完成全部任务后写入 UTF-8 JSON：

```json
{"status": "success", "names": ["luna_pinyin", "rime_ice"]}
```

`names` 必须与本轮全部本机数据库一致；成功凭据应依据原生完成事件或任务结果产生，不能只根据旧快照存在就写成功。包装器非零退出、超过 240 秒或缺少本轮凭据都会停止上传。自定义包装器须独立验证；Fcitx5 与鼠须管内置入口遵守[原生维护与桌面会话约束](#原生维护与桌面会话约束)中的平台完成判据。

## 远端独有词典首次落地

`dictionary_bootstrap.ensure` 仅在内置全量维护已通过空闲判断后执行；Windows 在既有原生调度准许后执行。名称必须来自已验证、已授权且在本轮范围内的快照，已存在数据库不进入初始化。实际目录下创建 `.rime-bootstrap-*` 私有隔离目录，仅写入本机 installation_id 与经过校验的快照副本，不复制活动数据库。Unix 调用原生 rime_dict_manager restore/backup；Windows 在独立 Python 子进程通过已安装 librime 的版本化 levers API 完成相同步骤。先验证导出元数据、关闭原生进程并同步文件，再原子移入不存在的目标路径；Linux renameat2(RENAME_NOREPLACE)、macOS renamex_np(RENAME_EXCL)、Windows 不覆盖的 rename，绝不降级为先检查再覆盖。macOS 标志依据官方 [sys/stdio.h](https://github.com/apple-oss-distributions/xnu/blob/main/bsd/sys/stdio.h)。

初始化凭据只记录名称、输入 SHA-256、已发布名称和状态，不记录词条。失败或中断后，原有 native unsafe/重试机制禁止发布未经确认的快照；已完成的库不重新初始化，下一轮由 Rime 原生合并补齐其余快照。未知或不支持的文件系统原子移动失败时保留源快照，不覆盖目标。硬中断留下的隔离目录不自动删除，避免误删未知恢复材料。

FullNativeSync 对内置入口及 Weasel 将远端独有名称纳入本轮完成范围；初始化后仍须真实前端全量同步成功、范围重新校验及全部本机导出存在才记录 success。仅交换快照模式及自定义原生包装器不自动初始化。范围清单仍是授权边界，服务端有其他名称并不代表客户端自动导入；同名基础方案或资源也不会随此功能安装。

## 令牌轮换与动态词典范围

- `POST /rime/v1/token/refresh` 接收客户端生成的随机令牌；SQLite `credentials` 保存注册初始令牌哈希、当前/前一令牌哈希和 24 小时宽限截止时间。本地 revoke 撤销当前和前一令牌。旧令牌过期后不能读写数据，只能携带相同新令牌重试已完成的轮换；旧令牌不能再派生另一令牌。宽限期间拒绝再次轮换，避免丢失响应的客户端被连续轮换锁死。
- 客户端 `token/rotation.json` 在请求前保存候选令牌，以文件锁串行化，服务确认后原子更新私有身份，再清除候选并记录完成时间。响应丢失、身份写入中断均可恢复；候选文件同样按私有凭据保护，不入 Git 或日志。首次启用会轮换一次，随后默认每 30 天。
- `POST /rime/v1/scope/dictionaries` 仅允许认证设备为自身用户追加个人词典名称，验证路径、大小写碰撞及数量上限。服务端 `auto_expand_dictionaries` 为必填项，示例开启，部署值以私有设置为准；`max_dictionaries` 默认 128。增量存入 `dictionary_scopes`，GET 返回静态范围与本用户增量的并集；禁用词典时拒绝扩展。客户端扩展成功后重新 GET 校验，再执行原生处理和上传。不会扩展配置文件清单或第三方资源权限。

## 备份与日志保留

受管理专用日志按日及大小分段，默认 30 天过期、10 MiB 换文件，只清理自身命名范围。服务端应用日志位于 `/data/logs/`，Docker 外层日志限制 3×10 MiB。旧版外层文件、系统 journal 和其他应用日志不由此清理；状态、冲突、待确认提交及快照不能按日志策略删除。服务包装器自身 stdout/stderr 的处理见下文，不能与专用日志轮转混同。

客户端 `backup_retention.py` 只处理明确列出的状态子目录，以写入方成功发布的 `.completed/<备份名>.json` 为主要完成凭据，第三方使用 applied 日志，原生使用 success 结果。短语、远端、快照交换、第三方、原生运行与清单备份分组保留，默认 30 天、每组至少 7 份、每天一次。清理取得对应写入锁后重新观察；busy、路径异常、符号链接/重解析路径及无法确认完成的备份均不删除。远端 pending/error 状态保护相关备份，原生 unsafe/failed/running 状态保护原生组；最新原生运行单独保护。根状态、基线、冲突、凭据及实际/交换目录不在删除范围。状态目录只保存清理报告与下次执行时间；预览不写入。策略必须显式配置 backups，可通过 enabled 关闭。

服务端 `python -m server backup watch` 由独立 Compose `backup` 容器运行（无网络、只读根目录、去除 capabilities）。每 60 秒检查调度；HTTP 状态接口及健康检查不再执行备份。应用与备份容器共享数据卷，注册配置及范围清单只读挂载；修改 bind mount 设置需同时重建两容器。数据库文件锁防止并发备份，SQLite 维护表保存成功时间和 10 分钟中断租约；原生备份过程最长 300 秒。首次切换到完整备份格式会立即生成一套，不被旧数据库单文件备份的间隔阻挡。

每套 `auto-<编号>` 包含 `.sqlite3`、`.settings.json`、`.scope.json` 及最后发布的 `.manifest.json`。数据库通过 SQLite backup API 复制，随后 integrity_check；配置读取前后校验未变，所有成员权限 0600，SHA-256 写入完成清单。只有完成且成员哈希匹配的套件才参与保留计数和删除；默认 30 天且至少最近 7 套。旧单文件自动备份、手工备份、升级归档及不完整/损坏套件保留，不以它们凑足最低可用备份数。备份失败保留旧套件、释放租约并记录独立失败心跳，不影响 HTTP 健康。进程中断后文件锁自动释放，租约到期后恢复。心跳在 `/data/backup-worker.json`，不包含凭据或词条。

隔离测试覆盖年龄＋最低份数、只读预览、写入锁冲突、待确认远端保护、最新/失败原生保护、符号链接拒绝、格式迁移、备份失败重试、并发/中断租约和套件清理。恢复验证只在隔离目录打开副本并通过应用接口核对轮换令牌、用户版本和动态词典范围，不覆盖生产数据库，不构成恢复向导或生产灾难切换演练。

## 自动系统服务注册

入口为 `rime-sync service install|uninstall|status`，平台分派由 `client/platforms/platform_execution.py` 负责，持续参数和服务定义位于 `client/services/definition.py`。操作用户级服务，不申请系统管理员权限。Windows 原生走当前用户计划任务分支；Ubuntu 走 Linux systemd 分支；macOS 走 launchd 分支。

- Windows：`client/platforms/windows/windows_service.py` 将 JSON 载荷编码后交给 `windows_service.ps1`，通过 ScheduledTasks 注册 `rime-config-<当前用户 SID>`。Interactive 登录类型、Limited 权限、该用户登录触发，无需密码或令牌进入任务定义。采用 IgnoreNew、无执行时限、电池供电继续运行、失败每分钟重试（最多 999 次），并增加每分钟重复触发器，补偿实机中 RestartOnFailure 未触发的情况；运行中忽略新触发。原生 `pythonw.exe` 直接运行 `windows_runner.py`，在同一任务进程运行客户端并捕获 UTF-8 日志，停止任务即停止客户端。安装先离线预检查，更新前导出旧 XML；失败恢复旧定义与原运行状态，新安装失败删除新任务；无管理标记的任务拒绝覆盖及卸载。查询和卸载不依赖项目同步配置。预览不访问任务计划程序。
- Windows 日志为 `%LOCALAPPDATA%\rime-config\logs\service.log`；启动时若超过 10 MiB 保留一个 `.1` 文件，运行中不轮转。计划任务是登录会话内的自动运行机制，不是 SCM 系统服务，用户未登录时不运行。安装成功不等于同步已成功。
- Windows 使用 %APPDATA%/Rime。配置、路径记忆和清单按当前格式严格校验。
- 跨进程锁集中在 `file_lock.py`：Unix 使用 `flock`，Windows 使用 `msvcrt.locking` 非阻塞锁定第 0 字节，文件句柄关闭即释放。四条写入流程均使用此锁。不允许多个不共享锁机制的进程同时管理同一实际目录或状态目录。
- 原子替换的临时文件在写入数据前设置 Windows 受保护 DACL（所有者、SYSTEM、管理员），失败停止写入；Unix 保持 mkstemp 的 0600。Windows `chmod(0600)` 本身不提供等价 ACL 安全性。备份目录等应存放在用户私有目录，未对已有文件做全目录 ACL 迁移。
- systemd：服务名 `rime-config.service`，写入 `$XDG_CONFIG_HOME/systemd/user/`（默认 `~/.config/systemd/user/`）。执行 daemon-reload、enable 和 restart。采用 `Restart=on-failure`、10 秒重试及 `UMask=0077`，禁用启动次数限制以支持长时间离线恢复。
- launchd：标签 `local.rime-config`，写入 `~/Library/LaunchAgents/local.rime-config.plist`。在 `gui/<uid>` 域执行 enable/bootstrap，更新时先 bootout。采用 RunAtLoad、非零退出重启、10 秒节流及私有 umask。日志位于 `~/Library/Logs/rime-config/`，不自动轮转。
- 使用工具环境内解释器绝对路径和 `-I -u -m client watch`，工作目录固定为用户配置目录，目标目录固定为安装时解析出的实际目录。只转存明确允许的持续运行参数；初始化、强制刷新及冲突选边等一次性动作不能与服务安装混用。
- 启动参数中的文件路径在安装时转为绝对路径。systemd 参数处理引号、反斜杠、`%` 和 `$` 的转义并拒绝控制字符；launchd 使用 `plistlib` 编码参数数组，不经过 shell。
- 安装先检测用户服务管理器，再用相同启动参数执行客户端 `run --dry-run` 做离线预检查。预览注册本身不访问管理器、不执行预检查子进程、不写文件。
- 服务定义带安装器标记；Unix 服务文件以 0600 原子写入并拒绝符号链接，Windows 通过任务计划程序注册。无标记的同名定义拒绝覆盖。重复安装替换本用户的同名服务。卸载、状态查询无需加载设备身份或发现目标目录，因此失效配置不会阻碍卸载。
- 注册失败会尝试恢复原服务文件及启用、运行状态；管理器持续不可用时仍尝试恢复文件，并明确报告未完成的恢复。安装成功仅代表管理器接受启动，不证明远端同步或原生词典导入成功。
- 服务不复制当前 shell 的令牌或代理环境变量。使用私有 `device.local.json`；如依赖代理，需在用户服务管理器中另行配置环境。服务固定目标后，修改路径记忆不会改变已安装服务，需重新安装。

系统接口参考：[Microsoft ScheduledTasks](https://learn.microsoft.com/en-us/powershell/module/scheduledtasks/)、[systemd.service](https://freedesktop.org/software/systemd/man/latest/systemd.service.html)、[systemd 参数语法](https://www.freedesktop.org/software/systemd/man/256/systemd.syntax.html)、[Apple LaunchAgent 指南](https://developer.apple.com/library/archive/documentation/MacOSX/Conceptual/BPSystemStartup/Chapters/CreatingLaunchdJobs.html)。

## 跨平台计划与执行

- `client/core/plans.py` 只生成、校验纯数据计划；禁止文件、网络和平台副作用。纯合并、HTTP 传输模块不得依赖前端，服务端不得依赖客户端编排，底层模块不得反向导入 CLI。
- 根入口 `rime-sync` 经 `client/cli.py`、`application/runtime.py` 和 `workflow.py` 编排；平台副作用由 `platforms/platform_execution.py` 分派。服务迁移须保留设备私有身份、原持续参数、备份和同步基线，不继续引用已移除的 `client/sync.py`。
- `tests/test_architecture.py` 通过 AST 检查模块依赖，包含函数内导入。业务模块不能回引应用编排或平台实现，纯规则不访问文件和网络。Windows 后台入口可加载 CLI。
- 计划顶层固定为 `kind/version/platform/steps`，步骤固定为 `id/action/reason/requires/details`。依赖只引用前置步骤；未知版本、动作、平台或非法依赖必须在执行前拒绝。

| 计划 | 版本与动作 | 约束 |
| --- | --- | --- |
| native-plan | v1；execute/defer/skip/observe | 包含 last_success_at；observe 表示待运行时空闲探测 |
| workflow-plan | v7，evaluate/skip | 固定六个阶段，拒绝旧工作流 |

v7 依次处理 HTTPS（含短语）、共享目录快照、第三方词典、部署、日志和备份清理。普通网络失败不阻止已落地外部配置的部署。第三方刷新失败时暂缓部署。

`plan --json` 只观察当前本地状态，不联网、不启动前端、不写路径记忆/状态或扩充清单；不包含令牌或词典正文。保存的计划不能作为执行输入。实际执行重新观察文件，并在备份、写入前复核实际短语指纹；保留锁、备份、CAS 和原生凭据检查。

`workflow-plan.json` 与 `workflow-result.json` 保存本轮计划和结果，结果版本与计划一致；在恢复资源事务前记录 pending，随后记录 success/skipped/deferred/blocked/failed，异常时标出失败及未执行阶段。原生计划保存在 `native-all/plan.json`。禁止沿用上一轮成功记录掩盖本轮中断。

## 原生维护与桌面会话约束

### 通用完成判据

短语同步、快照传输、原生词典合并、前端部署和 UI 可用性必须分别记账。异步命令退出码 0、旧快照存在、服务 active 或基线模式为 native-all，都不能单独证明本轮原生操作完成。

部署与同步共用目标维护锁；运行期间必须匹配本轮进程、开始事件、操作类型、范围与成功结果，拒绝旧日志、截断、并发维护和前端重启。Unix librime 通过版本化 C API 访问时按 `data_size` 校验函数指针；Windows DLL 和鼠须管运行库不可假定导出相同符号。不得打开或复制活动数据库用于验证。

### Linux Fcitx5 与 KDE Wayland

- Fcitx5 的部署/同步经 `/controller` 的 Rime 子配置入口触发。保存调用前 journal 游标及 PID，要求本轮正确操作的 start 后出现 success；失败、重叠维护、超时或 PID 改变均不得发布成功凭据。只留维护事件，不复制按键或词条正文；临时日志级别须在 finally 恢复。
- 桌面会话拥有输入法启动权。原生维护先查询现有唯一 D-Bus owner，再向唯一名称发送请求。前端不存在或查询后退出时失败重试，禁止回退向公共名称发送可激活请求。否则未连上 Wayland 的后台实例可能抢占名称，阻止 KDE 实例启动。
- KDE Wayland 在虚拟键盘设置中选择 Fcitx5，由 KWin 启动；更改入口前备份，重读配置须发送相应配置变更通知。恢复后检查唯一实例由 KWin 管理、Wayland 原生协议与 XWayland 连接、Rime 加载，再由用户确认输入。不能仅凭进程存在判定恢复。
- 自动维护经 `IdleProvider` 取得 Observation，包含 idle/active/unknown、来源、单调时钟和原因；unknown 不允许维护，外部包装器单独标为 delegated。退出时关闭连接，不落盘复用空闲结果。
- Wayland 绑定 `ext_idle_notifier_v1` v2 的输入空闲通知；全部 seat 均 idled 才允许维护，resumed 清除状态。查询通过 `wl_display.sync` 屏障处理排队事件，单次往返最多 1 秒。断连、接口移除、新增 seat、会话 socket 或阈值变化时重新观察；首次连接必须重新等待阈值。
- 无事件接口或连接失败时可使用锁屏兜底；非 Wayland 保留桌面 D-Bus 空闲查询。准备词典与日志游标后、触发前再次检查空闲。键鼠空闲不保证没有预编辑内容，最后检查与再次输入间仍有竞态窗口；单次进程通常不足以等待阈值，持续服务需要正确的会话环境。

### macOS 鼠须管

鼠须管 `--sync`/`--reload` 是异步请求，必须读取当前 PID、本轮新增 INFO 日志，要求 task start、单组全成功统计、操作及词典范围匹配。仅等待 glog 缓冲期限不能保证空闲进程刷新；不能把之后刷出的旧摘要当作新任务成功。

内置维护在空闲并持有维护锁时检查鼠须管进程环境。需要时正常退出唯一实例，以应用专属 `GLOG_logbufsecs=0` 启动，再绑定新 PID 和新日志偏移；不修改全局环境或应用包。已配置实例不重复重启，未确认旧进程退出时不得启动第二实例。超时后 unsafe 标记、上次尝试时间和退避必须跨服务重启、卸载重装保留，重新取得成功凭据前禁止上传失败输出。

### Windows 小狼毫

同步完成遵守前述 `/sync` 判据。部署与同步日志格式不得混用：`/deploy` 须有唯一且有序的 workspace 开始和方案编译全成功汇总、无 ERROR、进程结束，再独立执行 IPC 空会话探测。构建不输出 `Resuming service` 时不得仅因缺行判失败；若有该行则检查顺序。IPC 失败不得发布成功凭据。

Windows 文件同步使用支持 `fsync` 的可写句柄；测试显式关闭 SQLite 连接，避免目录占用。路径与权限测试须包含真实 junction 防护、受保护 ACL 和锁释放，不能把缺少符号链接创建权限导致的跳过算作通过。

## 自动部署与单次测试接口

部署依据配置及第三方词典实际字节指纹判断，并持久化成功指纹；原生成功后再核对资源未变。失败或中断保留待部署状态及重试期限，不能因源已应用就丢掉任务。只有未完成/失败任务受旧 retry_at 限制；成功后的新资源仍检查空闲，但不沿用旧失败等待。该规则不改变原生词典的独立限频。

`automation.json` 的 `deployment.commands` 使用按平台配置的绝对路径参数数组，优先于内置适配器。包装器读取 `RIME_USER_DIR`、`RIME_DEPLOY_IDLE_SECONDS`，等待真实原生完成后在 `RIME_DEPLOY_RECEIPT` 写入 `{"status":"success"}`；未开始可写 deferred。240 秒超时或缺凭据视为失败。远端主题不得携带本机执行命令。

`deploy` 仅用于直接部署实际目录，不复制短语。保留范围、锁、执行前指纹复核及完成凭据，只跳过部署的 unchanged/retry_at，并给予本次手动空闲许可；不修改共享 IdleProvider 或持久化策略。外部包装器收到零空闲阈值仍须返回完成凭据，deferred/失败返回非零。

该入口不进入云同步、词典交换、第三方下载或词典限频；记录独立 `deployment-test-result.json`，不覆盖完整工作流结果。CLI 拒绝与持续服务、初始化、发现及同步动作混用，服务参数白名单不得保存此开关。dry-run 不创建状态、路径记忆或平台执行器。验证时比较执行前后原生词典调度状态，确保手动部署未绕过词典冷却。

## 配置资源与输入行为约束

个人配置由独立的 chezmoi 仓库分发。通用模板与前端专用补丁按平台组合，初始化标记和目标选择规则见 [用户指南](README.md#首次准备个人配置)。不能将整个 Rime 目录纳入托管。使用 `fcitx5.custom.yaml`，不要恢复历史删除项 `fcitx5.yaml`。Linux 主题和前端偏好保持原状。

部署观察 deployment.watch_files 中明确列出的实际 YAML、Lua，以及已启用的短语和资源。观察列表不授予写入或上传权限。后台服务不调用 chezmoi。

输入行为验收可用 `RIME_TEST_PREFERENCES` 指向外部 hx_preferences.lua。图标及运行库插件需单独准备。

## 同步配置与 Git 边界

短语保存在实际用户目录。旧配置副本及示例不再维护，历史记录未重写。保留无关第三方资源。
Docker 使用白名单，只打包代码、公开策略和运行依赖；测试阶段按需加入测试文件，不能带入私有连接、身份、个人配置或词典。需要完整配置源的验收在独立工作副本初始化，不在活动配置上补造测试数据。

## 开发与验证

### 分层验证与成功声明

| 层次 | 必须检查 | 不能替代 |
| --- | --- | --- |
| 自动回归 | 临时目录、模拟故障、WSGI/SQLite、平台决策及安全边界 | 真实网络、操作系统服务或 UI |
| 隔离原生运行库 | 两设备合成快照、范围限制、多轮合并词频及 c/d/t 稳定、首次建库不覆盖已有目标 | 活动前端原生完成、真实双设备 |
| 隔离输入引擎 | 中文与英文候选、候选数、拼写规则、按下/重复/释放、平台发行标识 | 应用拦截、系统输入源切换、视觉效果 |
| 活动前端 | 本轮完成事件、进程身份、范围、导出元数据、恢复探测与部署后指纹 | 云端传输成功或用户实际键入 |
| 真实 HTTPS | TLS、身份、CAS、短语与快照完整字节核对、失败重试 | 原生词频合并；故障注入不等于真实断网 |
| 后台与桌面 | 安装更新卸载、失败恢复、单实例、真实重新登录启动、用户 UI 确认 | 服务 running 不等于输入法可用；不能推断启动来源 |

报告记录平台、运行库/前端版本、测试范围、通过/失败/跳过及未验证事项；不把旧计数、历史服务状态或其他平台成功写成当前默认结论。验收证据置于私有目录，日志不展开词条、配置正文和凭据。诊断按键问题时只记录必要事件与模式、限制时长和大小，结束后移除临时诊断及启用标记。

### 必须保留的回归场景

- 短语：首次冲突、双方保留、持久 null 删除、缩小范围保留数据、执行中源变化停止、目标漂移修复、原子替换失败回滚、只读预览无副作用。
- 网络与身份：过期 CAS、服务端成功后响应丢失、离线未上传内容恢复、重复请求不推进版本、设备快照分叉、用户隔离、令牌轮换重试/宽限/撤销、动态范围上限及禁用。
- 原生：全量范围补齐、调用前服务端范围不足、运行中新词典、空闲 unknown、间隔/退避跨重启保留、无变化兜底导出、失败输出隔离、旧日志/截断/错误 PID 拒绝、重复合并不累加词频。
- 首次建库：合法远端独有快照、已有库不重复初始化、并发创建或空目标目录均不覆盖、错误元数据/清单外名称不执行、发布前关闭并同步文件、原子移动失败保留材料。
- 前端与会话：隔离 D-Bus 注册带激活标记的服务，确认原生维护不激活缺席前端；owner 消失不回退公共名称。Wayland 多 seat、排队 resumed、断连、会话/阈值变化及锁屏兜底单独验证。
- 第三方与备份：锁定同一提交、坏哈希/中断保留旧文件和成功凭据、恢复重试、个人短语保留；清理只删除完成且不受恢复保护的备份，锁冲突与不完整套件不得删除。
- 服务：从无关工作目录启动仍找到根入口；查询卸载不依赖失效配置；更新失败恢复旧定义与运行状态；凭据及一次性动作不进入服务定义；异常重启和重新登录分别验证。

### 公网部署与恢复约束

复用现有 Caddy 外部网络和入口，不发布应用宿主机端口。变更注册/范围前备份，bind mount 文件修改后重建 app/backup，两者分别检查健康。服务端维护细节见 [服务端指南](server/README.md)。

真实 HTTPS 验证使用独立测试用户/设备与合成数据，覆盖未认证 401、范围越界、伪造快照拒绝、CAS 409、冲突保留、删除传播、响应丢失及重复提交、不同用户隔离和容器重建持久化。完成后撤销测试令牌并验证 401，清理测试数据前备份，不改变正式账号数据。设备迁移确认旧身份后撤销注册，保留历史快照和其他设备，不复用安装 ID。

上线检查 GET 只返回授权短语和词典，比较本地与远端字节。原生合并幂等性用隔离数据判断。

完整备份恢复只在隔离副本检查 SQLite 完整性、套件哈希、轮换凭据认证、用户版本和动态词典范围，不覆盖生产数据库。生产恢复后若版本回退，客户端必须停止并由维护者核对后重建基线；不得自动清空旧状态规避保护。

### 验证入口与依赖

从仓库根目录执行；Windows 使用 `python`，其他平台使用对应原生解释器：

```bash
uv run python -m unittest discover -s tests -v
docker build -f server/Dockerfile --target test -t rime-config-test:local .
docker run --rm --network none --read-only --tmpfs /tmp rime-config-test:local
```

原生专项入口为 `tests/windows_native_acceptance.py`、`tests/macos_native_acceptance.py`、`tests/linux_native_acceptance.py`；输入引擎与配置专项见 `tests/windows_engine_acceptance.py`。参数用各脚本 `--help` 查询，运行库路径按本机安装传入，不硬编码其他设备路径。

验收脚本仅在新建隔离目录使用合成词条，复制方案及构建资源时排除活动数据库；要求隔离标记的 worker 不能用作生产包装器。macOS 测试选择无符号链接的真实临时路径（如 `/private/tmp`），不得放宽路径保护；Lua 测试按已安装鼠须管运行库加载依赖。平台、权限或运行库缺失导致的跳过必须明确列出。

## 服务端存储与隔离验收

在线同步和离线检查共用 `server/storage/repository.py`。结构转换由 storage.conversion 实现，锁、归档、转换与提交后复核由 management.migration 协调。

Gunicorn 从 `server.app:create_app()` 加载应用。API 层解析请求和版本，在事务提交后编码响应。GET 在同一 BEGIN 中认证和读取。写请求在读取正文前认证，在 BEGIN IMMEDIATE 内重新验证凭据。注册限频单独提交，每分钟全局 60 次。共享依赖只由 `server/shared.py` 导入，架构测试检查白名单、循环和业务模块反向依赖。

SQLite WAL 的 user_version 独立于软件版本和同步 revision。结构 0 的 states.payload 在结构 1 中拆为 user_states、phrases、dictionary_owners、dictionary_snapshots 和 legacy_configuration。无短语行、SQL NULL 和空字符串分别表示缺失、删除和空文件。空设备映射有独立行。撤销和释放只改变凭据。历史配置仅用于配额、迁移和回退。授权变化不删除历史记录。

PATCH 先比较用户 revision，验证短语和本设备快照，再按旧版排序 JSON（默认 ASCII 转义）计算全部状态配额。只写变化的记录，混合提交只推进一次版本。快照保存原始 Base64，服务端不合并词频。动态范围的冲突检查按用户执行。离线转换在写锁内用独立只读连接创建完整归档，逐用户重读比较，核对非业务状态表摘要、数量及完整性，提交后再检查。操作见[数据库升级与回退](server/README.md#数据库升级与回退)。

### 隔离对照

使用重构前提交 `417d8b8` 和新版服务在 macOS 临时目录验证。旧版生成多用户、多设备、历史配置、空映射、缺失/删除/空短语、轮换和已撤销凭据及动态授权。升级后混合提交，生成套件并恢复到另一目录，回退副本后由旧版重新读取，核对状态、凭据和 revision。另用故障注入验证删表后提交前中断可回滚。

相同合成快照下分别连续执行 7 次只改短语的 PATCH，每次之前截断 WAL。写事务从 BEGIN IMMEDIATE 到提交完成，WSGI 计入完整响应生成，不含网络。表中耗时为中位数，WAL 取最大值，箭头左侧为旧版。

| 快照 Base64 约占 | 写事务 ms | WSGI ms | WAL KiB |
|---|---:|---:|---:|
| 无快照 | 0.23 → 0.27 | 0.46 → 0.45 | 4 → 8 |
| 1.33 MiB | 8.69 → 2.91 | 14.30 → 7.02 | 1384 → 8 |
| 8 MiB | 51.89 → 16.26 | 80.58 → 38.84 | 8268 → 8 |

小状态需写版本和短语两张表。大状态避免改写无关快照，但仍要读取完整状态、计算配额和编码授权响应。这些本机数据不预测生产延迟。Docker 验收使用独立卷、示例设置和无网络测试项目，验证非 root、双健康检查、admin 转换及重建持久化。公共 Caddy 仅检查 Compose 定义。
