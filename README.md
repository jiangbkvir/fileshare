# fileshare · 局域网共享

[![CI](https://github.com/jiangbkvir/fileshare/actions/workflows/ci.yml/badge.svg)](https://github.com/jiangbkvir/fileshare/actions/workflows/ci.yml)
[![Docker](https://github.com/jiangbkvir/fileshare/actions/workflows/docker.yml/badge.svg)](https://github.com/jiangbkvir/fileshare/actions/workflows/docker.yml)
[![Release](https://img.shields.io/github/v/release/jiangbkvir/fileshare)](https://github.com/jiangbkvir/fileshare/releases)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

> 免登录的局域网文本与文件共享单页应用：传字符串、传文件、建文件夹、在线预览，一个页面全搞定。
>
> Self-hosted LAN text & file sharing in a single page. No account, no database, just Docker and a browser.

## 界面预览

| 卡片视图 | 列表视图 |
| --- | --- |
| ![卡片视图](docs/screenshot-desktop.png) | ![列表视图](docs/screenshot-list.png) |

| 图片在线预览 | 删除二次确认 |
| --- | --- |
| ![在线预览](docs/screenshot-preview.png) | ![删除二次确认](docs/screenshot-delete.png) |

<img src="docs/screenshot-mobile.png" width="300" alt="手机端布局">

## 功能

- **文本传递**：粘贴即保存，所有页面 3 秒内同步；支持备注、复制、展开、下载为 `.txt`、气泡二次确认删除；
- **文件共享**：拖拽上传（支持多选、最大 8GB）、图片缩略图、卡片 / 列表视图切换并记忆；
- **文件夹**：新建、进入、拖拽移动文件、拖文件到文件夹直接上传，可连同内容整体删除；
- **在线预览**：图片、文本、PDF、音视频在弹窗内查看，不跳转新页面；
- **零依赖**：服务端只用 Python 标准库，前端单文件，无数据库；
- **单页双栏**：电脑左右分栏、手机上下堆叠，文本再多也不会把文件区顶下去；
- **多架构镜像**：`linux/amd64` 与 `linux/arm64`（NAS、树莓派可用）。

## 快速开始

### Docker Compose（推荐）

```bash
mkdir fileshare && cd fileshare
curl -O https://raw.githubusercontent.com/jiangbkvir/fileshare/main/docker-compose.yml
docker compose up -d
```

打开 `http://<服务器IP>:8090/`（`/files/` 是同一个页面）。

共享内容保存在当前目录的 `data/`，删除容器不会丢数据。

### docker run

```bash
docker run -d \
  --name fileshare \
  --restart unless-stopped \
  -p 8090:8000 \
  -v "$PWD/data:/data" \
  -e TZ=Asia/Shanghai \
  ghcr.io/jiangbkvir/fileshare:latest
```

### 本地运行（不用 Docker）

需要 Python 3.9+：

```bash
DATA_DIR=./data PORT=8000 python3 app/server.py
```

## 配置

| 环境变量 | 默认值 | 说明 |
| --- | --- | --- |
| `DATA_DIR` | `/data` | 数据根目录，内含 `files/` 与 `texts/` |
| `PORT` | `8000` | 容器内监听端口 |
| `MAX_UPLOAD` | `8589934592`（8GB） | 单文件上传上限（字节） |
| `TZ` | `Asia/Shanghai` | 容器时区 |

## 数据目录

```
data/
├── files/   # 共享文件与文件夹
└── texts/   # 文本记录，每条一个 .txt
```

直接复制 `data/` 就是完整备份；文本也可以用任意编辑器打开。

## 开发与测试

```bash
# 端到端冒烟测试：启动真实服务，覆盖上传、移动、删除、文本与路径穿越
python3 scripts/smoke_test.py

# 本地构建镜像
docker build -t fileshare:dev .

# 开发模式（源码挂载，端口 8091）
docker compose -f docker-compose.dev.yml up --build
```

## CI / CD

仓库自带两条 GitHub Actions 工作流：

| 工作流 | 触发条件 | 行为 |
| --- | --- | --- |
| `CI` | push `main`、Pull Request | Python 语法检查 + 端到端冒烟测试 |
| `Docker` | push `main` | 构建 `amd64`/`arm64` 镜像并推送 `ghcr.io/jiangbkvir/fileshare:latest` |
| `Docker` | Pull Request | 仅构建 `amd64` 验证，不推送 |
| `Docker` | 推送 `v*` 标签 | 推送语义化版本镜像（`1.2.3`、`1.2`、`1`）并自动创建 GitHub Release，附带对应版本的 compose 文件 |

发版只需打标签：

```bash
git tag v1.1.0
git push origin v1.1.0
```

## 安全说明

本项目面向**可信局域网**，没有账号体系：任何能访问端口的人都可以查看、上传、删除内容，
删除为永久删除、不进回收站。

请不要直接暴露到公网；确需外网访问时，请在前方加 HTTPS 反向代理与访问控制（如 Authelia、
Cloudflare Access、VPN）。

## License

[MIT](LICENSE)
