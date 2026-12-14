# Rime 同步服务部署指南

在公网 VPS 上部署短语与词典快照同步服务，通过现有公共 Caddy 提供 HTTPS。需要 Docker Compose 和可用的 HTTPS 站点，Caddy 与本服务共享 Docker 网络。第三方词典由客户端直接刷新。

客户端使用见 [用户指南](../README.md)，架构、协议和开发验证见 [PROJECT.md](../PROJECT.md)。

## VPS 部署

在 VPS checkout 中操作。镜像构建需要访问 Python 镜像及 PyPI；不包含个人配置、词典和令牌。

```bash
cd server
test -e settings.json || cp settings.example.json settings.json
test -e .env || cp .env.example .env
```

新部署在 settings.json 的 users 中填写用户 ID 列表。已有部署先核对下方版本要求并备份，再按[数据库升级与回退](#数据库升级与回退)操作。

数据库及清单路径使用示例中的容器路径。客户端和服务端均读取各自的 `sync-manifest.json`；客户端请求的有效范围必须是服务端允许范围的子集。修改静态范围后同步两端清单并重建容器；动态词典扩展见下文。

应用以 UID/GID 10001 运行。Compose 命名卷持久化 `/data`；设置文件只读挂载：

```bash
sudo chown 10001:10001 settings.json
sudo chmod 600 settings.json
# 如果公共入口尚未创建该网络，仅首次创建；已有网络直接复用。
docker network inspect caddy-public >/dev/null 2>&1 || docker network create caddy-public

docker compose config --quiet
docker compose build app
docker compose run --rm --no-deps app python -c 'from server.app import create_app; create_app(); print("Configuration OK")'
docker compose up -d
docker compose ps
docker compose logs --tail=50 app
```

`.env` 的 `CADDY_NETWORK` 默认 `caddy-public`，必须与公共 Caddy 一致。根文件系统只读；仅 `/data` 和 `/tmp` 可写，移除所有 capabilities。健康检查访问内部 `/healthz` 并读取 SQLite；不访问用户词典或上游。


## 公网 Caddy 路由

把本目录 [`rime.caddy`](rime.caddy) 的内容加入公共 Caddy 的**现有 HTTPS 站点块**，或在站点块中 import 该文件，然后通过公共入口项目既有方式校验并重载：

```caddyfile
handle /rime/* {
    request_body {
        max_size 16MB
    }
    reverse_proxy rime-sync:8080
}
```

保留 `/rime/` 前缀，不使用 `handle_path`。不要新增另一个占用 80/443 的代理容器。网络与转发方式参见 [Docker external network 文档](https://docs.docker.com/reference/compose-file/networks/#external) 和 [Caddy reverse_proxy 文档](https://caddyserver.com/docs/caddyfile/directives/reverse_proxy)。现有公共站点应已经配置有效 TLS 证书；客户端强制 HTTPS、验证证书且拒绝重定向，不使用跳过证书校验的方式。

公网地址：`https://<公网域名或已配置证书的IP>/rime/v1/state`。带兼容版本头但未带令牌的 GET 应返回 JSON 401。服务关闭 Gunicorn access log，返回 `Cache-Control: private, no-store`；公共代理不要记录 Authorization 或请求/响应内容，不为该接口启用公共缓存。


## 客户端连接

启动后在可信终端执行下列命令。示例用户为 hx。rotate 首次生成或更换统一注册令牌，明文仅显示一次，请存入密码管理器，避免终端录屏和日志。

```bash
docker compose exec app python -m server devices rotate hx
docker compose exec app python -m server devices list hx
```

新设备按[用户指南](../README.md#3-启用多设备云同步)执行 init。注册令牌泄露时立即 rotate 并检查设备，使用 `docker compose exec app python -m server devices revoke hx DEVICE_ID` 撤销异常设备。撤销保留历史数据和 ID，核对后仅在确需复用该 ID 时运行同一命令将 revoke 改为 release。轮换注册令牌不影响既有设备。删除 users 成员会暂停其访问，永久撤销请先 revoke。

## 设备、令牌与范围维护

运行中服务端范围清单损坏会返回 HTTP 503，请核对挂载清单并按更新流程恢复。

遇到 HTTP 409 时按请求路径排查。`PATCH /rime/v1/state` 表示基线过期，客户端下一轮重新拉取合并。`POST /rime/v1/devices/register` 请核对设备 ID、保留数量和令牌占用情况。`POST /rime/v1/token/refresh` 请核对轮换记录和宽限期，保留客户端待确认令牌。

### 1.2.0 版本要求

运行 `python -m server --version` 查看版本。所有 /rime/ 请求和响应使用 `X-Rime-Sync-Version`，值为完整的三段软件版本。1.x 最低版本为 1.2.0，之后只允许同一大版本。缺失或不兼容的版本在认证前返回 HTTP 400 和 unsupported_version。内部 /healthz 无需版本头。下面的检查不发送令牌。

```bash
curl -i -H 'X-Rime-Sync-Version: 1.2.0' https://example.com/rime/v1/version
```

升级前停止写入并验证完整备份。现有数据库必须已完成设备注册表初始化，仍使用 devices 设置的部署先在 1.1.0 完成设备导入。保留原数据卷及 Caddy 网络，同时重建 app 和 backup。客户端随后按[升级步骤](../README.md#升级到-120)更新。回退时先停服务，核对新提交及轮换记录，禁止直接覆盖有新写入的数据库。

settings.json 除 users、数据库、清单路径和大小限制外，还必须提供以下策略。

```json
{
  "auto_expand_dictionaries": true,
  "max_dictionaries": 128,
  "backups": {
    "enabled": true,
    "interval_seconds": 86400,
    "retention_days": 30,
    "keep_minimum": 7
  }
}
```

启用动态扩展后，认证客户端可通过 `POST /rime/v1/scope/dictionaries` 为自身用户追加词典名；增量保存在 SQLite，不修改挂载清单，也不需要重建容器。客户端须重新拉取并确认完整范围后才执行原生全量同步。禁用词典或关闭扩展会阻止新扩展，已有数据保留。

同步清单仅允许 custom_phrase.txt，额外配置名会导致校验失败。

修改用户、静态清单或策略前先生成完整备份并另存待修改文件；修改后执行：

```bash
docker compose config --quiet
docker compose up -d --force-recreate app backup
docker compose ps
```

单文件 bind mount 可能保留旧 inode，不能仅 restart。修改服务代码时使用 `docker compose up -d --build app backup`。两容器分别检查健康，不以 HTTP 健康代替备份服务健康。

## 数据库升级与回退

首次安装直接创建结构 1。已有 JSON 状态库为结构 0，新版应用遇到它会停止启动。以下命令在 `server/` 中执行。先保存旧版代码和镜像引用，暂停客户端同步，确认备份可用。共用镜像的 `admin` 仅显式运行，无网络，使用同一数据卷和只读配置。

```bash
docker compose build app
docker compose stop app backup
docker compose run --rm --no-deps admin python -m server database status
docker compose run --rm --no-deps admin python -m server database migrate --dry-run
docker compose run --rm --no-deps admin python -m server database migrate
docker compose up -d --force-recreate app backup
docker compose ps
```

逐步检查退出码。status 校验结构、完整性、外键和用户数据并报告各表数量。预览检查源库及可用空间，不转换或生成归档。执行转换前要求可用空间至少为数据库页总大小的四倍。结构未知、校验失败或锁冲突时保持停服，核对配置、空间、数据卷和归档后再试。命令可在末尾加 `--settings 路径`，默认读取 `RIME_SETTINGS` 或 `/config/settings.json`。

实际转换与自动备份共用文件锁，即使关闭周期备份也会在数据库旁的 `migration-archives/` 发布转换前的完整套件。这里默认位于 `/data/migration-archives/`，不参与自动清理。重复执行已达到目标版本的命令只检查。事务中断后先运行 status 确认实际版本和完整性。

如需恢复旧版服务，仍使用新版 admin 执行以下命令。

```bash
docker compose stop app backup
docker compose run --rm --no-deps admin python -m server database rollback --dry-run
docker compose run --rm --no-deps admin python -m server database rollback
docker compose run --rm --no-deps admin python -m server database status
```

确认版本 0、完整性正常后再切换到原来的镜像和 Compose 定义并重建 app、backup。回退从当前数据重建旧表，保留升级后的提交和凭据变化。直接覆盖升级前副本会丢失后续写入。

静态词典名与用户动态授权完全同名时去重。新申请大小写冲突或合并超限返回 400。已有授权因配置变化冲突或超限时，该用户的状态读写和扩展返回 503。核对清单大小写和 `max_dictionaries`，修正后重建容器。无需删除授权或快照。

## 维护与备份

Compose 使用 `python -m server backup watch` 调度，单次检查用 `python -m server backup run`。watch 和 health 支持 --poll-seconds，默认 60 秒。所有运维子命令均可在末尾指定 --settings。升级时同时重建 app 和 backup，旧模块命令已移除。

`backup` 容器独立运行、无网络，与应用共用 `/data` 卷，每 60 秒检查策略；启用时默认每天备份。HTTP 请求和应用健康检查不触发备份。停用时设置 `backups.enabled=false` 并重建两容器，已有备份保留。

```bash
# 手动生成额外完整备份，仍遵守并发锁和保留策略
docker compose exec backup python -m server backup run --force
# 检查备份进程心跳；退出码 0 表示健康
docker compose exec backup python -m server backup health
docker compose logs --tail=20 backup
```

备份位于 `/data/backups/`。每套由 `auto-<编号>.sqlite3`、`.settings.json`、`.scope.json`、最后发布的 `.manifest.json` 组成。SQLite backup API 保证数据库副本一致性，完整性检查通过后发布；完成清单记录成员 SHA-256。旧版设置含初始令牌，数据库含个人数据及轮换凭据哈希，文件权限均为 0600，不能公开或提交 Git。

只清理完成且成员哈希正确的套件，默认超过 30 天且不在最新 7 套内才删除。手工/升级备份、旧单文件备份及不完整或损坏套件保留。`/data/backup-worker.json` 记录检查及成功时间；中断租约最多 10 分钟后到期重试。备份失败不删除旧套件，不代表 HTTP 服务必然故障。

副本已清除运行租约，可在恢复后立即执行强制备份。历史清理失败记入 `cleanup_error`，已验证的套件仍算成功。心跳有效期为 `max(180, 3 × poll_seconds)` 秒。启用备份时，最近成功时间还须在 `interval_seconds + 600 + poll_seconds` 秒内，持续 busy 超期也会告警。禁用时仅接受新鲜的 disabled 心跳。HTTP 健康检查只验证应用和数据库，不清理日志。

复制备份到宿主私有目录时，按同一完成清单复制整套文件并复核哈希，不只复制数据库。SQLite 中身份、动态范围、版本和状态必须整体恢复，不能仅恢复短语或词典表。当前不提供异机备份或恢复向导。

### 人工恢复

1. 在隔离目录先验证整套成员哈希、SQLite 完整性，以及对应设置、范围和轮换凭据能否恢复预期用户状态。
2. 停止客户端同步和服务端 app/backup，归档原数据卷及设置。按实际 `settings.json` 的数据库路径恢复，处理旧 WAL/SHM，保持容器 UID/GID 10001 所需权限；同时核对对应设置和范围。
3. 用 admin 运行 database status。旧版备份若为结构 0，先按上文迁移，再重建 app/backup，分别检查健康，再核对用户版本、配置、词典及认证。客户端发现服务端版本回退时应停止；先核对保留的数据，再归档旧基线并使用新状态目录恢复同步，不直接清空状态绕过保护。

不要在数据库写入时直接复制单独的主文件。`docker compose down` 保留数据卷；`down -v` 会删除个人数据，不用于常规维护。隔离副本恢复通过不能描述为生产灾难切换已经验证。

## 日志与运行检查

Gunicorn 应用日志位于 `/data/logs/rime-日期-编号.log`，每文件约 10 MiB，默认 30 天过期；Docker 外层启动日志限 3×10 MiB。查看最近运行记录：

```bash
docker compose ps
docker compose logs --tail=50 app backup
docker compose exec app sh -c 'tail -n 80 /data/logs/rime-*.log'
```

Gunicorn 使用绝对配置路径 `/app/server/gunicorn.conf.py`，避免工作目录切换前解析失败。自定义代码归档须允许 UID 10001 读取源码，不能把私有设置的 0600 权限规则套用到全部程序文件。运行位置以实际 checkout、Compose 项目及公共 Caddy 配置为准，不沿用历史机器的地址或容器状态。

## 部署验证

- 确认 app/backup 分别健康，公共站点原有路由可用，带兼容版本头的未认证接口返回 JSON 401 和 `private, no-store`。客户端使用正常 TLS 证书验证，不跳过校验。
- 通过 HTTPS 验证只返回授权短语及词典，核对短语和本机快照字节。分别确认原生导入及部署。
- 冲突、过期 CAS、响应丢失重试、离线恢复、删除传播、重复请求及用户隔离使用独立测试用户和合成数据验证；结束后撤销测试身份并验证 401，清理前备份，不改正式用户数据。
- 生成完整备份，在隔离副本检查恢复后版本、身份与动态词典范围。重建容器后确认数据持久化；不要为验证而删除生产卷。

实现约束及分层验证见 [PROJECT.md](../PROJECT.md#开发与验证)，各平台已有覆盖和未验证边界见 [能力与验证边界](../PROJECT.md#能力与验证边界)。运维结果存入私有记录，不把一次健康状态或历史测试计数写成所有部署的保证。
