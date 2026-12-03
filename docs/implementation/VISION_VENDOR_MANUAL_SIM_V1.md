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

The UI and API are **simulation only**. The production constructors and CLI do not enable this fixture. A loopback-only simulation listener must explicitly opt in, and an isolated Core without a runtime or session root must explicitly receive a fixture publisher. The reader role, anonymous requests, non-loopback callers, foreign Core instances, expired/future inputs, unknown keys and out-of-range speeds are rejected. No physical hardware connection or production ROS publisher is included. Stage 2 adds only the existing vendor services in an isolated VirtualBus composition, described below.

Simulation input is limited to 1–5 mm/s and 1–2 degrees/s. This is a conservative lab test range, not a physical robot limit. Only the focused keyboard surface accepts one key at a time; it does not queue movement. Releasing the key or losing focus clears the input, with Servo's configured 150 ms input timeout remaining responsible for expired/missing inputs. Neither the fixture report nor an HTTP success response proves real robot motion or safety.

The production GUI remains unchanged without this capability. PR #81 is a separate, unmerged diagnostics change; integration with its NERO diagnostics panel will need coordinated review. Do not copy the retired MANUAL path.

## Reproducing the isolated acceptance

Use the approved Vision VENTUNO Q development host and an isolated NVMe directory. Build the station GUI with its pinned dependencies (VITE_VISION_DEPLOYMENT=station npm run build).

Run tools/lab/vendor_manual_sim.py with the installed ROS 2 Jazzy and AgileX vendor workspace sourced, a compatible Firefox/Playwright cache, a private short NVMe temp root in VISION_SIM_TMP, and STOCK_SERVO_PREFIX referring to the reviewed vendor Servo build. Set ROS_DOMAIN_ID=229 and ROS_LOCALHOST_ONLY=1. The harness refuses an occupied discovery domain, checks that ros2_control is using only active mock hardware, and never connects the AgileX driver to physical CAN. Stage 1 used the vendor demo with follow:=false; stage 2 uses follow:=true, the original vendor ROS node on a process-local VirtualBus, and the same standard planning scene Get/Apply services; it requires the reviewed Servo build with the upstream initialization fix (MoveIt PR #3529). No system installation is performed.

The current validation used AgileX source revision 505111406c9b9f8e8bce377d9d50c04fc8590b02, MoveIt Servo 2.12.4 with the upstream initialization backport, and the unchanged stock trajectory controller. It exercised the real authenticated browser, station WSGI, Core IPC, and ROS mock in one test. Logs, generated URDF, accounts and local receipts remain private on NVMe, outside Git.

## First acceptance (2026-12-03)

- All twelve key mappings and zero velocity: tested.
- Real browser PageUp hold/release: 25 inputs, one zero, max joint displacement 0.023437 rad, settled drift 0.0 rad.
- Interrupted HTTP input: 20 inputs, no zero, max displacement 0.024133 rad, settled drift 0.0 rad.
- 133 standard trajectory messages; 691 Servo status observations with code 0.
- Physical CAN TX unchanged (132 to 132). Simulated processes and temporary account closed.

The first harness attempt rejected a too-long Unix socket path. Only the private fixture path was corrected, not Core's path validation.

## Remaining work

Physical commissioning is out of scope. Stage 2 has now integrated the manufacturer services and vendor ROS telemetry from an idealized VirtualBus. Remaining gates include preventing unrequested re-enable on feedback recovery, the complete calibrated station scene, and independently supervised hardware acceptance. This test has no real tool/payload, no OctoMap collision validation, no physical CAN and only one direction of real simulated movement (all twelve key mappings were unit tested). It is not a safety-rated stop or authorization to energize NERO.

## Stage 2 — vendor drive services (2026-12-03)

The existing simulation-only Core/API adds a single bounded drive-command route.
The isolated fixture delegates ENABLE/DISABLE to AgileX enable_agx_arm (SetBool),
opens/closes the manufacturer's control_enable gate (SetBool), and sends
emergency_stop (Empty) for HOLD only after closing the gate. There is no custom
drive controller, safety-rated stop, trajectory relay, SDK reimplementation or
additional production service.

All seven drive states are read from the manufacturer's feedback/motor_status
DiagnosticArray. Unknown/stale/faulted diagnostics cannot admit nonzero input.
The GUI shows the last acknowledged gate command separately from the reported
drive states; it never equates an Empty service reply to proof of stopped motion.
The laboratory requires confirmed OFF/closed at ENABLE and synchronized simulated
joint feedback and JTC. After HOLD, this lab requires DISABLE before the next
ENABLE. No automatic retry of an uncertain command. The laboratory uses a 500 ms
receipt freshness bound for diagnostic messages; this is not a calibrated
physical freshness limit.

The existing vendor VirtualBus plant test fixture is reused (now in tools/lab),
with an AF_CAN-blocking Python audit hook, explicit localhost domain 229, and
the exact verified vendor source SHA-256
52d9101bf8519bf4a71f9b491d259dc4501e72aeb35eba361d1f25f7ef0ca2c3.
Only the SDK's transport configuration is substituted. Neither vendor source
nor system packages are changed. This idealized plant accepts vendor-encoded
targets and emits synthetic CAN feedback; the actual vendor ROS node decodes
and publishes it. No actual dynamics, load, brake force or safety stop is proven.

First two lab attempts stopped before ENABLE: ROS Jazzy DiagnosticStatus.level
was delivered as a single byte (b'\\x00'), whereas the initial test expected the
integer zero. Corrected the fixture decoder to recognize the same OK value in
both representations; did not relax fault checks or modify the vendor driver.

Full Firefox/Core/IPC/API/ROS/Servo/JTC/SDK/VirtualBus acceptance:
- Start: all seven OFF, gate closed.
- ENABLE: all seven ON, gate open.
- Release and transport loss: actual virtual feedback moved; settled drift 0 rad.
- HOLD in rest: all seven ON, gate closed; settled drift 0 rad.
- DISABLE: all seven OFF, gate closed.
- 134 trajectories, 842 Servo code-0 status observations, 1336 full SDK move_j
  targets, 1 enable, 1 disable, 0 unexpected plant frames.
- Final virtual feedback vs JTC max error about 8.15 microradians.
- Physical CAN TX unchanged (132 to 132). No operational service restart.

### Physical acceptance blockers

The manufacturer source _publish_thread attempts _enable_arm(True) after
feedback recovery when its retained enable_flag is true, even when auto_enable
is false. The gate acknowledgement does not prevent this power re-enable.
This is a source-level finding, not a physical or recovery fault-injection
acceptance. The vendor emergency_stop service is Empty: it may return without
sending a command when feedback is unavailable; its normal path commands the
observed joint position. It is not a certified hardware emergency stop.
The current HOLD experiment was performed after simulated motion had settled;
no stop distance or braking under motion has been validated. Physical DISABLE
requires separate consideration of gravity/support. Do not enable a real arm
with this fixture or treat the test result as authorization for physical motion.
