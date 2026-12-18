# Containerizing the monolith

- Sessions: move in-memory sessions to ElastiCache or signed cookies before the first traffic shift.
- Files: replace local temp/state paths with S3 (artifacts) or EFS (shared scratch).
- Config: read from environment/Secrets Manager; no hardcoded paths or hostnames.
- Health: `/health` must not call slow dependencies (it gates both ALB and the shift controller).
- Shutdown: handle SIGTERM and drain within the target group deregistration delay.
