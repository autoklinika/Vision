# SK.1 — upstream provenance and adaptation

This is a deliberately reduced documentation-only adaptation, not a complete upstream installation or an upstream release.

- Upstream: [dbwls99706/ros2-engineering-skills](https://github.com/dbwls99706/ros2-engineering-skills/blob/fb4a6c1bb86aa218d42920e1fdc38e2582b956aa/SKILL.md), version 1.11.0, commit fb4a6c1bb86aa218d42920e1fdc38e2582b956aa (2026-12-10).
- Vision variant: 1.11.0-vision.1, prepared 2026-12-14; original author attribution retained.
- License: Apache-2.0. The original LICENSE file is copied unchanged, including copyright notice (upstream blob 82518a2f2de00cebe25f7799584a8bdb9949fc36). Modified guidance is marked in each file.
- No upstream installers, executables, hooks, scripts, dependencies, agents configuration, test harness, CI configuration, release tooling or example code is redistributed. No new runtime functionality is introduced.
- Repository-scoped discovery follows [OpenAI's skill documentation](https://developers.openai.com/codex/skills/). Use the existing root AGENTS.md; no new Codex configuration is needed. An independently installed skill with the same name can also appear in the selector; check the selected path and do not assume the two copies merge.

## Source and correction register

| Adapted file | Upstream material | Primary-source check |
| --- | --- | --- |
| SKILL.md | [Operating contract](https://github.com/dbwls99706/ros2-engineering-skills/blob/fb4a6c1bb86aa218d42920e1fdc38e2582b956aa/SKILL.md) | Vision AGENTS.md and development rules; OpenAI skill format |
| references/motion-control.md | [manipulation](https://github.com/dbwls99706/ros2-engineering-skills/blob/fb4a6c1bb86aa218d42920e1fdc38e2582b956aa/references/manipulation.md), [hardware interface](https://github.com/dbwls99706/ros2-engineering-skills/blob/fb4a6c1bb86aa218d42920e1fdc38e2582b956aa/references/hardware-interface.md) | [MoveIt 2.12.4 parameter schema](https://github.com/moveit/moveit2/blob/1ade0e9dcf50dbbbc3a984b995c786cf12736235/moveit_ros/moveit_servo/config/servo_parameters.yaml), [ServoNode](https://github.com/moveit/moveit2/blob/1ade0e9dcf50dbbbc3a984b995c786cf12736235/moveit_ros/moveit_servo/src/servo_node.cpp), [Jazzy JTC](https://control.ros.org/jazzy/doc/ros2_controllers/joint_trajectory_controller/doc/userdoc.html) |
| references/runtime-diagnostics.md | [communication](https://github.com/dbwls99706/ros2-engineering-skills/blob/fb4a6c1bb86aa218d42920e1fdc38e2582b956aa/references/communication.md), [runtime provenance](https://github.com/dbwls99706/ros2-engineering-skills/blob/fb4a6c1bb86aa218d42920e1fdc38e2582b956aa/references/runtime-provenance.md), [bringup](https://github.com/dbwls99706/ros2-engineering-skills/blob/fb4a6c1bb86aa218d42920e1fdc38e2582b956aa/references/system-bringup.md), [executors](https://github.com/dbwls99706/ros2-engineering-skills/blob/fb4a6c1bb86aa218d42920e1fdc38e2582b956aa/references/nodes-executors.md), [workspace](https://github.com/dbwls99706/ros2-engineering-skills/blob/fb4a6c1bb86aa218d42920e1fdc38e2582b956aa/references/workspace-build.md) | [ROS 2 Jazzy QoS](https://github.com/ros2/ros2_documentation/blob/3aa85f3f1d9b26b024f4bb90ff1825acdaf31c08/source/Concepts/Intermediate/About-Quality-of-Service-Settings.rst), [executors](https://github.com/ros2/ros2_documentation/blob/3aa85f3f1d9b26b024f4bb90ff1825acdaf31c08/source/Concepts/Intermediate/About-Executors.rst); local package/host details require runtime evidence |
| references/robot-model.md | [tf2 and URDF](https://github.com/dbwls99706/ros2-engineering-skills/blob/fb4a6c1bb86aa218d42920e1fdc38e2582b956aa/references/tf2-urdf.md), [manipulation](https://github.com/dbwls99706/ros2-engineering-skills/blob/fb4a6c1bb86aa218d42920e1fdc38e2582b956aa/references/manipulation.md), [perception](https://github.com/dbwls99706/ros2-engineering-skills/blob/fb4a6c1bb86aa218d42920e1fdc38e2582b956aa/references/perception.md) | [ROS 2 Jazzy TF2](https://github.com/ros2/ros2_documentation/blob/3aa85f3f1d9b26b024f4bb90ff1825acdaf31c08/source/Concepts/Intermediate/About-Tf2.rst); actual geometry and calibration require station evidence |
| references/verification.md | [testing](https://github.com/dbwls99706/ros2-engineering-skills/blob/fb4a6c1bb86aa218d42920e1fdc38e2582b956aa/references/testing.md), [evidence progression](https://github.com/dbwls99706/ros2-engineering-skills/blob/fb4a6c1bb86aa218d42920e1fdc38e2582b956aa/references/evidence-progression.md) | Existing Vision development process and host boundaries |

Source pin: MoveIt tag 2.12.4 resolves to 1ade0e9dcf50dbbbc3a984b995c786cf12736235; ROS 2 documentation Jazzy source reviewed at 3aa85f3f1d9b26b024f4bb90ff1825acdaf31c08. The JTC online reference is distro-specific, not an installed-package version assertion.

### Material changes

1. Corrected the upstream manipulation section 6 assertions about publish_period and command_in_type using the 2.12.4 schema and implementation. Removed the old Humble YAML, including the singular joint_limit_margin, and documented the verified plural array. Did not transplant tuning values or command examples.
2. Kept only project-relevant concepts, with source checks and vendor-first boundaries. Removed unrelated navigation, fleet, micro-ROS, ROS 1 migration and generic controller/driver generation recipes. Unselected upstream content has not been exhaustively audited.
3. Replaced upstream helper-tool and hook directions with existing Vision review/test procedures. Preserved the distinction between static evidence, simulation and approved hardware acceptance.
4. Made all activation and version claims conditional on the actual Codex client and installed packages. No client invocation, ARM64 runtime, actuator behavior, production deployment or field-safety validation is claimed by this package.

## Acceptance

SK.1 preparation is a documentation review at L0. Before a later client acceptance, inspect the repository-scoped skill in Codex (the CLI/IDE can list skills with /skills and select with $ros2-engineering-skills), verify the selected path/version, and use an explicitly read-only task checking the two Servo corrections, native component ownership and no new motion layer. Record observed invocation and response; do not claim a model benchmark from file presence alone. Do not change global skills or production as part of this package.

Rollback before merge: leave the proposed PR unmerged or close it. After an approved merge, normal reviewed Git revert of the documentation-only change is sufficient; this package has no runtime services or migrations to roll back.
