# Vision — instructions for coding agents

## Mandatory vendor-first integration rule

Owner decision, 2026-12-02 — applies to the **entire Vision project**, not only NERO or MANUAL:

Before any proposed architecture change or feature implementation, answer this question: **Does an existing manufacturer-provided component or framework already implement this function?**

1. Check the existing vendor functionality and the capabilities of the framework we use.
2. If the function already exists, reuse it and determine how to integrate it into Vision. Do not implement it again.
3. If the function is only partially provided, implement only the missing part.
4. If no suitable existing solution is available, only then consider a custom implementation.
5. Every additional layer, module or mechanism requires a concrete justification and explicit owner approval before implementation.

Vision integrates existing technologies into one functioning system; it does not recreate technologies that already exist. Preserve the agreed component responsibilities: AgileX owns robot control, CAN, drives and telemetry; MoveIt handles kinematics, planning and collision checking; ROS 2 provides communication; Vision Core coordinates the system; WebGUI is the operator interface. Use the existing safety functions and preserve required safety constraints; this rule does not authorize bypassing them.

## Mandatory project and host boundaries

Owner decision, 2026-11-24:

- Work on Vision locally **only on the Vision VENTUNO Q host**, using an isolated development worktree on its NVMe. Verify the selected device and storage before local coding, cloning, dependency installation, builds, or tests.
- GitHub is the canonical code repository; GitHub/Codex cloud development, pull requests, and CI remain permitted.
- **Never use AI Platform as a Vision development, build, or test host.** Do not clone this repository or launch a Vision Codex session there. It is a separate AI project. If VENTUNO is unavailable, report the blocker; do not silently fall back to AI Platform.
- Do not modify or restart operational services or access actuators for ordinary development. Respect separate hardware acceptance procedures.
- Keep work isolated and start new feature branches from current `origin/main`. Never push directly to main; merge only after the approved review/test process.
- **WebGUI is only a client of the entire Vision system.** Do not duplicate Core, Workflow, hardware access, or readiness decisions in the frontend.
- Never publish private calibration, real inspection data, logs, credentials, or unapproved branding assets. Keep project files and development caches on the intended NVMe, not eMMC.

See [development rules](docs/process/DEVELOPMENT.md), [repository hygiene](docs/process/REPOSITORY_HYGIENE_V1.md), and [ADR-VISION-WEBGUI-001](docs/decisions/ADR_VISION_WEBGUI_CLIENT_ONLY_2026-11-24.md).
