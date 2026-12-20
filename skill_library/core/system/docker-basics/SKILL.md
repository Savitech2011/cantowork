---
name: docker-basics
description: Run, inspect, debug and clean up Docker containers, images and docker compose stacks.
---

# Docker basics

Check: `docker version` (the Docker Desktop engine must be running) and
`docker compose version`.

## Run things
- One-off: `docker run --rm -it -p 8080:80 nginx:alpine`
- Background: `docker run -d --name web -p 8080:80 -v ${PWD}/site:/usr/share/nginx/html:ro nginx:alpine`
- Compose stack: `docker compose up -d` · `docker compose ps` · `docker compose down`
  (`down -v` also deletes volumes = data — ask first).

## Inspect and debug
| Need | Command |
|---|---|
| What's running | `docker ps` (all: `-a`) |
| Logs | `docker logs --tail 100 -f <name>` (use `background=true`, then `manage_process`) |
| Shell inside | `docker exec -it <name> sh` (non-interactive: `docker exec <name> ls /app`) |
| Why it exited | `docker inspect <name> --format "{{.State.ExitCode}} {{.State.Error}}"` |
| Resource use | `docker stats --no-stream` |
| Port clash | `netstat -ano | findstr :8080` |

Typical failures: port already in use, wrong volume path on Windows (use absolute
paths), missing env vars (check `docker compose config`), container exits because
its main process ended.

## Build
`docker build -t myapp:dev .` — keep images small: slim base, multi-stage builds,
a `.dockerignore` excluding `.git`, `node_modules`, `.venv`.

## Clean up (show the user what will go first)
`docker system df` shows usage. `docker image prune` (dangling),
`docker container prune`, `docker system prune -a` (everything unused — confirm).
