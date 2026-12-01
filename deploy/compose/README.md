# Compose variants

根目录只保留默认入口 `docker-compose.yml`；其它部署/测试形态放在这里，避免根目录出现多份“看起来都像主 compose”的文件。

所有命令都从仓库根目录执行，并显式带 `--project-directory .`，让 `build: .`、`.env`、`deploy/nginx/`、`SlimTrack.html` 仍按仓库根解析。

| 文件 | 用途 | 命令 |
|---|---|---|
| `docker-compose.test.yml` | 隔离测试栈，端口 91 尾号 | `docker compose --project-directory . -f deploy/compose/docker-compose.test.yml up -d --build` |
| `docker-compose.shared.yml` | 接 P2 共享 PostgreSQL / Redis | `docker compose --project-directory . --env-file .env.shared -f deploy/compose/docker-compose.shared.yml up -d` |
| `docker-compose.prod.yml` | 生产 overlay，加 Nginx gateway，只暴露 11101/11151 | `docker compose --project-directory . -f docker-compose.yml -f deploy/compose/docker-compose.prod.yml up -d --build` |

默认业务栈仍然是：

```bash
docker compose up -d --build
```

日常启动前后端直接用根目录 `start_all.bat`，不需要记这些变体命令。
