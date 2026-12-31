# Security Policy

## Current Status
MiraPGL is at `v1.0.0`. It has **not** completed an independent third-party security audit.

## Deployment Guidance
- Do **not** expose unauthenticated `/api/native`, `/api/aot`, or `/api/simulate` endpoints on shared production servers containing sensitive data.
- Run untrusted `.mj` code inside isolated containers or separate OS users with strict CPU, memory, and disk limits.
- Always run `myrapgl check` and `myrapgl dry-check` before promoting code through `myrapgl transport`.

## Reporting a Vulnerability
Open a private security advisory in the repository host or contact the repository maintainer directly. Do not post exploit payloads publicly before a fix is released.
