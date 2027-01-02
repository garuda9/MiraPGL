# Security Policy

## Current Status
Only the latest release receives security fixes. Versions before `1.2.2` let a program read the environment variables of the process that runs it. Upgrade before running code you did not write.

MiraPGL has **not** completed an independent third-party security audit.

## Deployment Guidance
- Do **not** expose unauthenticated `/api/native`, `/api/aot`, or `/api/simulate` endpoints on shared production servers containing sensitive data.
- Run untrusted `.mj` code inside isolated containers or separate OS users with strict CPU, memory, and disk limits.
- Always run `mirapgl check` and `mirapgl dry-check` before promoting code through `mirapgl transport`.

## Reporting a Vulnerability
Email `bugs@mirapgl.com`, or open a private security advisory on GitHub. Do not post exploit payloads publicly before a fix is released.
