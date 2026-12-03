# NERO MANUAL — vendor-first simulation foundation

Owner direction: 2026-12-03. Base: main after PR #82, with no legacy MANUAL implementation imported.

## Component ownership

- The existing NERO module in WebGUI captures focused keyboard input and sends bounded, timestamped operator intent. It does not calculate joint positions or command drives.
- The existing authenticated station API and Core socket remain the only Vision communication path. Core converts one key and the declared speeds to an SI Cartesian velocity vector. It does not retain or replay motion.
- The simulation fixture publishes the standard ROS 2 geometry_msgs/TwistStamped on the existing MoveIt Servo Cartesian input, preserving the original timestamp and base_link frame.
- Vendor MoveIt Servo handles inverse kinematics, motion limits, collision checking, and its own input timeout. Standard JointTrajectoryController receives its trajectories.
- The unchanged AgileX agx_arm_moveit/demo.launch.py provides the simulated NERO model and mock_components/GenericSystem. It is not the physical AgileX driver.

No second CAN owner, custom IK, trajectory relay, standalone production service, or Vision motion watchdog is introduced.

## Restricted scope

The initial UI and API are **simulation only**. The production constructors and CLI do not enable this fixture. A loopback-only simulation listener must explicitly opt in, and an isolated Core without a runtime or session root must explicitly receive a fixture publisher. The reader role, anonymous requests, non-loopback callers, foreign Core instances, expired/future inputs, unknown keys and out-of-range speeds are rejected. No hardware connection, production ROS publisher, drive enable, physical HOLD or DISABLE command is included.

Simulation input is limited to 1–5 mm/s and 1–2 degrees/s. This is a conservative lab test range, not a physical robot limit. Only the focused keyboard surface accepts one key at a time; it does not queue movement. Releasing the key or losing focus clears the input, with Servo's configured 150 ms input timeout remaining responsible for expired/missing inputs. Neither the fixture report nor an HTTP success response proves real robot motion or safety.

The production GUI remains unchanged without this capability. PR #81 is a separate, unmerged diagnostics change; integration with its NERO diagnostics panel will need coordinated review. Do not copy the retired MANUAL path.

## Reproducing the isolated acceptance

Use the approved Vision VENTUNO Q development host and an isolated NVMe directory. Build the station GUI with its pinned dependencies (VITE_VISION_DEPLOYMENT=station npm run build).

Run tools/lab/vendor_manual_sim.py with the installed ROS 2 Jazzy and AgileX vendor workspace sourced, a compatible Firefox/Playwright cache, a private short NVMe temp root in VISION_SIM_TMP, and STOCK_SERVO_PREFIX referring to the reviewed vendor Servo build. Set ROS_DOMAIN_ID=229 and ROS_LOCALHOST_ONLY=1. The harness refuses an occupied discovery domain, checks that ros2_control is using only active mock hardware, and never starts the physical AgileX driver. The harness uses the vendor demo with follow:=false and the standard planning scene Get/Apply services; it requires the reviewed Servo build with the upstream initialization fix (MoveIt PR #3529). No system installation is performed.

The current validation used AgileX source revision 505111406c9b9f8e8bce377d9d50c04fc8590b02, MoveIt Servo 2.12.4 with the upstream initialization backport, and the unchanged stock trajectory controller. It exercised the real authenticated browser, station WSGI, Core IPC, and ROS mock in one test. Logs, generated URDF, accounts and local receipts remain private on NVMe, outside Git.

## First acceptance (2026-12-03)

- All twelve key mappings and zero velocity: tested.
- Real browser PageUp hold/release: 25 inputs, one zero, max joint displacement 0.023437 rad, settled drift 0.0 rad.
- Interrupted HTTP input: 20 inputs, no zero, max displacement 0.024133 rad, settled drift 0.0 rad.
- 133 standard trajectory messages; 691 Servo status observations with code 0.
- Physical CAN TX unchanged (132 to 132). Simulated processes and temporary account closed.

The first harness attempt rejected a too-long Unix socket path. Only the private fixture path was corrected, not Core's path validation.

## Remaining work

Physical commissioning is out of scope. The next development step is the reviewed manufacturer drive services and actual joint telemetry in isolated simulation/VirtualBus, then the complete calibrated station scene and an independently supervised hardware acceptance. This test has no real tool/payload, no OctoMap collision validation, no physical CAN and only one direction of real simulated movement (all twelve key mappings were unit tested). It is not a safety-rated stop or authorization to energize NERO.
