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

Physical commissioning is out of scope. Stage 2 has now integrated the manufacturer services and vendor ROS telemetry from an idealized VirtualBus. Remaining gates include preventing unrequested re-enable on feedback recovery, the complete calibrated station scene, and independently supervised hardware acceptance. The first acceptance had only one direction of observed simulated movement (all twelve key mappings were unit tested); Stage 5 below supersedes that coverage. The laboratory still has no real tool/payload, approved OctoMap collision validation, or physical CAN connection. It is not a safety-rated stop or authorization to energize NERO.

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

## Stage 3 — manufacturer acceptance experiments (2026-12-03)

Scope: isolated verification only, no production implementation changes.
Physical acceptance remains BLOCKED. The tests below exercise the original
AgileX ROS node/SDK and stock MoveIt, without changing vendor source or
adding another production motion/drive owner.

### HOLD under continuing joint targets

Run the existing vendor_manual_sim.py harness with VISION_SIM_ACCEPTANCE=1
in a fresh private lab directory, localhost domain 229. The fixture starts
with aligned virtual joint feedback and the standard GenericSystem JTC,
drives OFF and vendor gate closed. This mode exercises the existing
FollowJointTrajectory action with the unchanged vendor ROS driver on
process-local VirtualBus. It does not depend on browser release/blur or
Servo input timeout.

After observing nonzero joint movement, the test closes control_enable
and invokes emergency_stop. The JTC goal continues to its completion; the
vendor gate prevents further targets reaching the virtual plant. Results:
pre-request motion 0.000453786 rad, motion between sampled HOLD request
and settled observation 0.000087267 rad, controller continuation after
HOLD 0.01810008 rad, virtual settled drift 0 rad, all seven drives ON.
No explicit zero Twist was sent. The Empty service result is not proof
of a safety-rated stop. The idealized plant does not model braking,
inertia or gravity. Earlier browser HOLD trials failed to establish
continued motion in the last observation interval; a direct Twist trial
also encountered Servo initialization timing. The independent stock JTC
experiment establishes the downstream vendor behavior, not a physical
keyboard-to-braking-distance acceptance.

### Feedback loss/recovery

The acceptance-only VirtualBus fixture suppresses feedback and simulates
loss of drive power while leaving the vendor driver's retained state
unchanged. No real device, physical CAN, SDK health check modification
or injected vendor enable call during recovery is involved.

- With prior ENABLE and closed vendor gate, loss was recognized and
  telemetry became unknown. On restore the original driver emitted an
  additional enable frame and all seven virtual drives became ON.
- After an explicit DISABLE, the second loss/restore cycle left all
  seven drives OFF, with no additional enable frame.
- Vendor source and frame receipt agree: auto_enable=false is not a
  prohibition of automatic re-enable after feedback recovery. Closing
  control_enable does not prevent this drive power transition.
- The laboratory ended with virtual drives OFF, 2 enable frames
  (1 explicit, 1 automatic), 1 explicit disable, no unexpected frames,
  and physical CAN TX 132 -> 132.

The successful experiment reproduces a physical commissioning blocker;
it is NOT a successful no-auto-reenable safety test. A supported vendor
configuration or reviewed vendor correction is required before physical
ENABLE can be considered. Do not mask the problem in WebGUI, and do not
substitute automatic physical DISABLE for HOLD on a gravity-loaded arm.

### Archived station geometry and collision monitor

Use tools/lab/vendor_station_scene_check.py in a fresh private lab
directory, ROS_DOMAIN_ID=230, ROS_LOCALHOST_ONLY=1, with the reviewed
STOCK_SERVO_PREFIX and the standard vendor ROS workspace sourced.
VISION_SIM_STATION_ARCHIVE, VISION_SIM_ECU_ARCHIVE and
VISION_SIM_PARK_PROFILE select local private historical inputs; no
calibration, recorded joint states or scene binaries are committed.
The script verifies manifest hashes and all nine vendor collision mesh
hashes, loads the exact archived URDF/SRDF with standard MoveGroup and
Servo, publishes fixed simulated joint feedback, and uses the standard
ApplyPlanningScene/GetPlanningScene/GetStateValidity interfaces.
Trajectory execution is explicitly disabled and the Servo output topic
has no actuator consumer. No AgileX driver or controller is launched.

The current vendor effector_type=none configuration omits flange_link
collision geometry (8 collision links, versus 9 in the archived model).
The complete archived model is tested independently rather than silently
attaching its scene to an incompatible URDF.

The two candidate scenes are deliberately tested separately: their table
elevations and tool touch-link policies differ.
No saved ACM is copied over the selected model's semantic configuration,
no touch-link allowances are expanded, and saved robot state is not
loaded as current feedback.

- Bare archived model: 3/3 checked joint states valid.
- Recent candidate table + attached Sony mock: 3/3 states valid.
- Older candidate table + ETC3 + attached Sony mock: 0/3 states valid;
  all three report contact between flange_link and the attached tool.
- A deliberate synthetic overlapping obstacle in the recent candidate
  scene made the state invalid. Standard Servo reported 104
  HALT_FOR_COLLISION (code 5) observations with collision checks enabled.
- Both archived candidates have empty OctoMap. Calibration approval
  remains NOT_APPROVED. This does not establish a complete, current,
  physically approved station scene, tool transform, or clearance.
- Physical CAN TX unchanged (132 -> 132). All lab processes stopped.

Remaining: resolve the vendor re-enable behavior, synchronize the
actual flange/tool model with the selected vendor configuration,
validate the station profile/ECU geometry and RGB-D/OctoMap, and perform
separately approved supervised commissioning. The production branch,
services and vendor source remain unchanged.

Post-change regression: default browser/Core/Servo/JTC/vendor VirtualBus
E2E PASS (134 trajectories, 839 Servo status-code-0 observations,
1339 complete SDK targets, release/loss settled drift 0 rad, 7/7 drives
OFF at exit). Seven targeted API/Core tests PASS. Changes are confined to
test fixtures and documentation; no runtime source was modified.

## Stage 4 — upstream recovery review (2026-12-03)

Official public refs verified on the review date:
- agx_arm_ros ros2: 747d0722074d4cebc095d8d44f3ef68d2023ba6f,
  committed 2026-11-19; previous installed source revision 5051114.
- pyAgxArm master: d90e234ba8e408cfa964b38aa9120b3131fc9f85,
  committed 2026-10-15; already the revision used locally.
- The ROS repository had one public branch, no tags/releases, and no open
  pull request addressing recovery re-enable. The related pyAgxArm issue
  #70 asks about this behavior, but no supported resolution was found.

Official commit 747d072 clears enable_flag at the start of a requested
DISABLE, even when confirmation is uncertain. It does not remove automatic
ENABLE after loss/recovery when the driver remembers a prior ENABLE.
The official README describes recovery re-enable, while auto_enable only
controls startup and control_enabled gates motion commands.

Reproduced the stage 3 fault experiment in a private NVMe review using
the exact latest official ROS node and SDK source. Verified imported
driver source SHA-256 c6ccd237a2cbe3cb736d8128cce630ddd93ce78ea569c3cd74cd7a1cb9390d9e.
Existing mock MoveIt/JTC composition remained unchanged; only the
test fixture's expected vendor source hash and module import paths were
adapted to select the clean upstream checkout. No system package update.

Results:
- Independent HOLD with continuing mock JTC targets passed; settled
  virtual feedback drift 0 rad, all seven drives remained ON.
- After prior ENABLE, simulated feedback and drive power loss, the stock
  driver emitted one additional ENABLE frame after recovery without a
  new operator command, despite auto_enable=false and the closed gate.
  All seven virtual drives became ON.
- After an explicit confirmed DISABLE, repeating loss/recovery left all
  seven virtual drives OFF and emitted no additional ENABLE frame.
- Virtual frame receipt: two ENABLE frames (one explicit, one automatic),
  one DISABLE, fifteen complete move_j targets, zero unexpected frames.
  Final virtual drives OFF, physical CAN TX 132 -> 132.
- The lab test PASS means the defect was reproduced, NOT that the
  no-unrequested-enable requirement passed.

No official parameter disabling recovery re-enable was found in the
reviewed source and documented parameters. An experimental vendor source
change was not made or tested. Both private upstream source checkouts
remained clean. No operational services, physical CAN or drive states
were changed. Physical commissioning remains BLOCKED.

Upstream references:
https://github.com/agilexrobotics/agx_arm_ros/commit/747d0722074d4cebc095d8d44f3ef68d2023ba6f
https://github.com/agilexrobotics/agx_arm_ros/blob/747d0722074d4cebc095d8d44f3ef68d2023ba6f/README_EN.md
https://github.com/agilexrobotics/pyAgxArm/issues/70

Next gate: obtain an official supported recovery policy/correction from
AgileX for fresh operator authorization after communication/power loss,
with independent safety review and verified feedback. Do not mask the
behavior in WebGUI, infer safety from the motion gate, or automatically
disable a gravity-loaded physical arm. Keep the existing vendor-first
architecture and the current physical acceptance prohibition.


## Owner decision — deferred vendor recovery issue (2026-12-03)

Open issue NERO-RECOVERY-01: automatic ENABLE after feedback/power recovery
was reproduced with both the installed vendor driver and official upstream
747d072. Owner decided to defer this issue and continue MANUAL development.

The defect remains open, not accepted as safe or resolved. Physical
commissioning remains BLOCKED until recovery behavior and the station
geometry are separately accepted. No vendor patch, workaround, automatic
DISABLE, or operational change is authorized by this deferral. Continue
only the isolated simulation and operator-interface development.


## Stage 5 — complete operator keyboard and speed matrix (2026-12-03)

Scope remains simulated MANUAL only. The existing NERO panel now displays the
base_link reference frame, six signed Cartesian axes, live held-key indication
(distinct from observed movement), keyboard focus, and explicit speed validation.
Linear and angular inputs are locked while a key is held or a drive request is
in progress. No new Core motion code, production adapter, controller, trajectory
relay, or vendor driver modification is introduced.

| Axis | Negative | Positive |
| --- | --- | --- |
| X | Down | Up |
| Y | Left | Right |
| Z | PageDown | PageUp |
| RX | Q | E |
| RY | R | F |
| RZ | T | G |

Set `VISION_SIM_AXES=1` for the existing isolated E2E fixture. The real browser
rejects a zero speed, declares 3 mm/s and 1.5 degrees/s, verifies the held-key UI
and locked speed controls, then exercises each of the twelve directions. The
fixture checks the actual published SI vector, at least one zero on release,
the sign of TCP movement using the standard MoveIt `/compute_fk` service, and
settled joint drift below 0.001 rad. It then repeats release/loss and manufacturer
drive service tests. No separate kinematic implementation is introduced.

First complete matrix acceptance: 12/12 directions, 501 standard trajectories,
2056 Servo status samples with code 0, 0.0 rad settled joint drift for each axis,
release, lost input, and HOLD in the settled state. All seven virtual drives
returned OFF; physical CAN TX remained 132 -> 132. This is idealized VirtualBus
feedback, not evidence of physical TCP accuracy or physical stopping distance.

Resume regression on VENTUNO Q: API 191/191, Core 631/631, GUI 73/73,
TypeScript, ESLint, station build and git diff check passed. The initial API
run rejected an overlong temporary socket path (9 errors); the rerun used a
short private NVMe temporary root and passed without modifying Core validation.

Fresh build E2E repeat: 12/12 directions, 494 standard trajectories, 2072
Servo status samples with code 0, release/loss/settled HOLD drift 0.0 rad,
all seven virtual drives OFF at exit and physical CAN TX 132 -> 132. An initial
launcher attempt used the unpatched Servo prefix and stopped before virtual
ENABLE (zero virtual ENABLE frames); corrected the host-local prefix to the
previously reviewed official #3529 backport. No readiness check was relaxed.

The local isolated DEV worktree and private repeatable E2E launcher use the
existing fixture, pinned browser cache, reviewed Servo, vendor workspace and
process-local VirtualBus. The launcher is a host-local test entry point, not a
new installed service or a persistent operator UI. Private host paths and logs
are not shipped in the repository. No operational restart or actuator access.

Legacy retirement: PR #81 includes 97989d1 (retire legacy MANUAL) and remains
separate. A source scan of this branch and the cleaned PR #81 worktree found
no retired MANUAL control module/route or relay. The existing station DEV
preview remains read-only NERO diagnostics using the previous guarded
manufacturer-facing diagnostics process; replacing that physical CAN owner
requires separate supervised acceptance. Do not revive the deleted MANUAL path.
Physical commissioning remains BLOCKED by NERO-RECOVERY-01 and the calibrated
station scene; the deferred issue is not resolved by the keyboard tests.

## Stage 6 — physical integration preparation, read-only pose review (2026-12-03)

The installed manufacturer already supplies `start_single_agx_arm_moveit.launch.py`.
It composes the stock driver and MoveIt demo with standard JTC, vendor
`feedback/joint_states`, `feedback/motor_status`, `feedback/arm_status`,
`control/joint_states` and `enable_agx_arm`, `control_enable`, `emergency_stop`
services. No custom physical driver or additional control layer is required.
The combined launcher is NOT a safe commissioning default: `auto_enable`
defaults true, and `auto_control_gate=false` selects an initially open gate.
The optional automatic gate follows the trajectory action execution status;
it must not be assumed to provide admission for the Servo topic stream.
The recovery re-enable defect remains unresolved. The physical stock driver
was not launched or connected to CAN and the existing diagnostics owner
was not restarted or replaced.

Added optional `VISION_SIM_OBSERVATION` to the existing planning-only lab.
It reads a fresh complete stationary seven-joint observation from the
existing diagnostics snapshot, requires all seven drive states OFF and the
reported control gate closed, and rejects stale observations. It waits at
most three seconds for a sample whose component timestamps are each under
one second old. It copies only the measured pose to the isolated ROS domain;
no live-domain ROS subscriptions, Servo command publisher, trajectory
controller or physical driver are started in this mode. This is a geometry
review, not an actuator admission mechanism. The physical observation and
scene binaries remain private on the NVMe host.

Result: live pose captured with 64.4 ms joint-observation age; 9/9 vendor
collision meshes verified, standard MoveIt FK to tcp_link PASS, bare model
valid and both selected historical scene candidates valid at the captured
pose (no reported contacts). The older candidate for this run is the
archived ETC3 74 mm scene, not an assertion that the earlier flange/tool
contact finding has been resolved. Both candidates have empty OctoMap;
calibration, current tool geometry, TCP and clearances remain unapproved.
The original negative-control code is unchanged; this observation-only
mode intentionally does not send even simulated Servo commands.
The first attempt rejected an older parameter sample; the bounded fresh
snapshot wait fixed the lab acquisition without relaxing the age threshold.
Physical CAN TX 132 -> 132, all seven drives remained OFF at the final
observation, control gate closed, all lab processes stopped. Syntax and
Git diff checks PASS. No physical commands, installation or deployment.

Next gate: independently confirm as-built table, flange/tool/TCP geometry,
resolve supported vendor recovery policy and verify physical HOLD before
commissioning. Stage 6 prepares the model/interface boundary, not a physical
motion adapter. Physical execution remains BLOCKED.

## DEV integration — 2026-12-03

The owner directed an end to further VirtualBus experiments and transition
 to physical DEV using existing manufacturer programs. PR #81 (cleaned
 diagnostics) and PR #83 were combined only on the separate integration
 branch. The existing NERO module displays the actual observer data and a
 MANUAL tab with the shared keyboard legend. Physical ENABLE/HOLD/DISABLE
 are explicitly unavailable. No actuator backend or additional driver is
 introduced. Simulation remains isolated and is rejected if the Core is
 configured with physical station observers or transports. No simulation
 endpoint is enabled by the existing DEV application.

Regression: API 256/256 plus one targeted physical/simulation isolation
 test, Core 631/631, GUI 90/90, TypeScript, lint and station build PASS.
 Stock manufacturer launch arguments inspected without launching the driver.
 The installed diagnostic owner still uses its previous guarded read-only
 process; physical ownership transfer and independent hardware safety
 acceptance are outstanding. Do not equate the read-only MANUAL tab with
 working physical motion. No further VirtualBus experiments in this stage.

## Physical DEV — factory CAN diagnostics handover (2026-12-03)

Owner confirmed an independent hardware protection against unintended motion.
Its actual activation was not measured remotely. Handover was limited to a
stationary, drives-OFF diagnostic connection, not permission to move.
The previous guarded owner was stopped, its process exited and the CAN receive
list became empty. Started the existing vendor `start_single_agx_arm.launch.py`
with explicit auto-enable OFF and external control OFF, no MoveIt/Servo/JTC
execution consumer. The original local ROS namespace was retained so the
existing observer could be reused; the actual executable is stock
`agx_arm_ctrl_single`. Installed vendor source hash matched the reviewed
fixture, and all 230 SDK Python source files matched the reviewed SDK.
Firmware readback 1.22, vendor profile v121, one CAN receiver, 7/7 drives OFF.
CAN TX 132 -> 133 during vendor initialization/firmware identification, then
unchanged during diagnostics and DEV update. No ENABLE, HOLD, DISABLE or motion
request was issued. The vendor recovery re-enable defect remains unresolved.

The existing read-only observer requested a legacy parameter not declared by
stock AgileX. It now queries only `control_enabled` and `auto_enable`, both
confirmed false by live readback and the DEV Core API. Removed the obsolete
HOLD configuration row and corrected the disabled MANUAL message. No changes
 to vendor code, no additional hardware transport or motion layer. Targeted
observer test 1/1, NERO API 3/3, TypeScript, lint and station build PASS;
DEV HTTP and live Core telemetry PASS. No full regression rerun for these
limited changes. Existing production processes remained unchanged.

The physical handover uses a session-only systemd runtime override of the
existing service, with automatic restart disabled. The older service name
and ROS namespace are retained for compatibility; the previous permanent
boot configuration has not been replaced, so reboot requires renewed review.
The old software HOLD endpoint is no longer provided by the stock node;
physical stopping and motion acceptance are not established by this test.
Physical WebGUI motion controls remain disabled. No further VirtualBus
experiments performed. The next step is supervised integration of the stock
MoveIt/Servo/JTC path, after establishing the local protective conditions.

## Physical DEV — stock MoveIt and Servo startup with disconnected execution (2026-12-03)

Started the existing AgileX MoveIt demo launcher on VENTUNO Q, following
actual factory joint feedback in local ROS domain 181. The factory CAN
owner was not restarted. The standard MoveGroup, robot state publisher,
ros2_control GenericSystem and JTC are running. No VirtualBus is used.
MoveGroup trajectory execution is disabled. The joint state broadcaster
output is explicitly disconnected from the physical driver; the physical
command input has zero publishers. The new processes are transient DEV
units without automatic restart, not new control programs or a persistent
production installation. Model settings are private host configuration.

Read-only graph and service inspection confirmed active JTC and joint
state broadcaster, stock GenericSystem, and exact agreement of the
MoveGroup joint state with the sampled physical feedback (0 rad maximum
error). The first graph query was too early in DDS discovery; bounded
waiting for the actual nodes resolved this without changing DDS settings.
The reviewed Servo 2.12.4 with official upstream #3529 backport was started
using the existing parameters and exact URDF/SRDF read from MoveGroup.
The initially rejected textual model comparison differed only in numeric
formatting of zero TCP offsets; normalized geometry matched.

Verified Servo trajectory output connected to the stock JTC subscriber,
no publisher on the Servo Cartesian input, no publisher on the physical
joint command input, and no subscriber on the broadcaster output. Standard
scene synchronization and selection of TWIST mode succeeded. 74 idle Servo
status samples code 0. Collision checking and OctoMap checking parameters
are enabled, but the live scene has zero world objects, zero attached
objects and zero OctoMap bytes. This is not collision acceptance. The JTC
internal mock joint state was not aligned to the physical pose and must not
be treated as a physical state source. No trajectory, Cartesian motion,
ENABLE or HOLD command was sent. Physical CAN TX remained 133 -> 133;
all seven drives remained OFF and the existing station DEV was preserved.

Remaining: current as-built tool/table scene, synchronized controller
startup, the existing independent protective conditions/local supervised
acceptance, and the minimal existing Core-to-Servo physical input binding.
The NERO-RECOVERY-01 issue remains open; physical motion is not authorized.
The WebGUI physical MANUAL still has no active execution route. No new
motion transport, custom kinematics or vendor source changes were made.

## Physical DEV — synchronized stock JTC and local Core input (2026-12-03)

**Vendor-first decision.** AgileX's stock Xacro already implements
`initial_positions_file` and ros2_control's GenericSystem already supports
`initial_value`. The current stock demo launcher does not expose the file
argument. The one-shot `tools/ros2/prepare_nero_dev_initial_positions.py`
therefore prepares a private configuration-only ament prefix on the VENTUNO
NVMe: a copy of the stock MoveIt package share with only the seven initial
values changed from fresh, stationary, drive-OFF factory feedback. It neither
publishes ROS commands nor invokes CAN or drive services. Prepend the new
prefix to AMENT_PREFIX_PATH for the existing DEV MoveIt/Servo launch only;
the installed vendor package remains unchanged. Keep follow=true, actual
feedback, the disconnected broadcaster output, auto_control_gate=false and
allow_trajectory_execution=false. Generate a fresh private prefix before a
subsequent startup if the physical pose may have changed; never commit the
captured positions. Servo receives the same model, with the existing collision
parameters and the standard TWIST selection. This is initial alignment of the
disconnected GenericSystem, not a continuous hardware-state interface.

**Input binding.** The existing keyboard panel and its six-axis mapping,
SI conversion, single-key cadence, original timestamp, release/blur zero
and Servo's 150 ms input timeout are reused. The separate opt-in
`--manual-dev-servo` Core flag and `manual_dev_servo=True` station API
option enable only `/api/v1/devices/nero/manual` in the local operator DEV
origin (127.0.0.1:18493). Core has one direct standard TwistStamped
publisher to /vision_motion_dev/servo_node/delta_twist_cmds, frame base_link.
It publishes once per accepted input, not a trajectory or hardware command.
Fresh existing NERO observation must show seven drives OFF, auto_enable=false
and control_enabled=false; the expected ROS graph must show disconnected
physical execution. No physical enable, HOLD, DISABLE or trajectory service
is exposed. No new daemon, CAN owner, motion loop, kinematics or bridge.
Normal production configuration remains disabled. The private DEV launcher
sources ROS Jazzy and passes domain 181 and localhost-only discovery to Core,
with ROS log directories on NVMe. The station frontend build must use
`VITE_VISION_DEPLOYMENT=station npm run build`.

**Measured DEV acceptance (disconnected execution only).**
- Actual seven-joint feedback versus GenericSystem/JTC feedback/reference:
  max error 0 rad after standard initial-value startup.
- 11/11 MANUAL API/Core tests, including all 12 directions, timestamp,
  operator and origin rejection, disabled physical drive route; TypeScript
  and station build PASS. The ordinary Vite build was initially rejected by
  the station marker validation; the required station build resolved it.
- DEV HTTP 200; anonymous MANUAL HTTP 401; actual Core capability available.
- On actual VENTUNO Core socket and live Servo/JTC, a one-off in-process API
  test using an isolated temporary operator identity accepted 12/12
  directions and 48/48 requests, including zero releases. Median/max API
  call 19.9/41.7 ms. 262 Servo status samples, all code 0; 1043 JTC samples.
  JTC reference responded (max delta about 0.003834 rad on the disconnected
  GenericSystem). Actual NERO position change 0 rad; CAN TX 133 -> 133.
  This was not an operator browser keypress or physical-motion test.
- After the input trial, confirmed unchanged live physical feedback and
  reinitialized the standard controller from the private initial values.
  Final JTC feedback/reference errors 0 rad, TWIST mode selected, Core
  capability available, all seven drives OFF and CAN TX 133. The initial
  read-only graph check counted its own verification subscriber; a separate
  check without that subscriber confirmed zero subscribers on the disconnected
  output and zero publishers on all eight vendor motion topics.

**Not accepted for physical execution:** the live planning scene still has
zero world objects, zero attached objects and zero OctoMap bytes. Collision
checking remains enabled; the as-built tool/table scene and local independent
protective conditions require confirmation. NERO-RECOVERY-01 remains open.
Physical execution stays disconnected and no local physical movement or drive
activation was requested. Operator kiosk keypress acceptance is still pending.
No production service changes or merge to main.

## Physical DEV — reuse archived minimal static MANUAL scene (2026-12-03)

The owner selected the minimal static MANUAL scope: NERO, factory flange,
table and the existing mounted Sony collision geometry. No ECU object,
camera calibration, optical TCP, or new OctoMap integration is needed for
this disconnected input stage. Collision checking remains enabled.

Vendor-first: use the existing factory
`nero_with_flange_description.xacro`, standard MoveIt configuration and
`ApplyPlanningScene`. The chosen coherent source is the private recent
`station-geometry-review` archive. The older frozen baseline has different
table elevation, padding and touch-link policy; do not combine them.
The 2026-11-23 mounting record states the adapter is enclosed inside J7.
The archive contains three Sony collision primitives and no separate
external adapter volume. The selected mechanical TCP is the archived
flange mounting-face center, not the optical center. It is not a new
calibration or approval of the as-built installation.

One-time setup (not a runtime bridge): source the existing ROS Jazzy and
AgileX overlay, set local domain 181, and run
`tools/ros2/prepare_nero_dev_initial_positions.py` to create a fresh private
NVMe prefix from stationary physical feedback. Prepend the private prefix
to AMENT_PREFIX_PATH. With the verified archive and previous stock Servo
parameter file, run:

    python3 tools/ros2/nero_dev_static_scene.py prepare --archive "$ARCHIVE" --prefix "$PREFIX" --servo-template "$SERVO_TEMPLATE"

Keep the stock demo launcher arguments and disconnected execution settings
unchanged, with the prepared prefix and the existing `tcp_offset`
argument read from the generated `tcp-offset.json`. Use the prepared
`stock-servo.yaml` for the standard Servo node. With the read-only NERO
observer running and the WebGUI input stopped, run:

    python3 tools/ros2/nero_dev_static_scene.py apply --archive "$ARCHIVE" --prefix "$PREFIX" --observation "$OBSERVATION"

The helper verifies archive and vendor mesh hashes, matches the generated
URDF geometry and the live MoveGroup/Servo URDF and SRDF to the archive,
checks fresh drive-OFF feedback and the disconnected graph, and applies
only the one table and one attached Sony object via the standard service.
It does not load historical joint state or an archived allowed collision
matrix, add any collision exemptions beyond the reviewed model, or
publish a motion/drive command. Select standard TWIST mode and restore
WebGUI DEV only after checking the scene and controller. Reapply the
private archive after a future MoveGroup restart; no new persistent scene
service is introduced. Refresh the initial controller positions if the
physical pose changes.

Acceptance on VENTUNO Q: archived hashes and generated geometry match;
one world object, one attached object on link7, existing flange-only
touch-link policy; readback primitive dimensions and poses agree with
the archive. Standard GetStateValidity at the actual measured pose
returned valid=true, contacts=[]; 20 idle Servo status samples code 0,
TWIST selected, Servo secondary planning scene monitor subscribed.
JTC feedback and reference both match real feedback with max error 0 rad.
WebGUI DEV HTTP 200 and local MANUAL capability available. Physical
motion topic publishers 0/8, disconnected output subscribers 0,
CAN TX unchanged 133, seven drives OFF. The stock CAN owner and
production services were not restarted. No trajectory/motion command
was sent.

During reload, the old disconnected Servo did not exit after SIGTERM
and was terminated individually. The first preflight rejected missing
observer feedback because stopping the DEV preview also stopped its
PartOf observer; starting that read-only observer separately restored
feedback. DDS discovery was incomplete at the first new-node query; a
bounded repeat of the same preflight resolved it without relaxing the
checks. The final diagnostic initially looked for the public Servo node
rather than the private planning scene monitor; the graph check confirmed
the actual private Servo subscriber.

The current scene remains a diagnostic candidate, not an accepted
physical safety model. Both collision-check flags remain enabled;
OctoMap is empty. The physical independent protective conditions,
as-built geometry/clearances, unresolved NERO-RECOVERY-01 and supervised
hardware acceptance still gate actual motion. Physical execution remains
disconnected. No merge to main or production deployment.

## Physical DEV — local keyboard trial and stock drive-interface review (2026-12-03)

The local operator confirmed the updated DEV MANUAL panel and performed
a keyboard trial with execution disconnected. Passive JTC/Servo monitoring
recorded a reference change and Servo status 4 (collision deceleration).
The maximum reference change was 0.00013962634 rad. Direct factory
feedback also changed by the same small amount; its cause was not
established and the operator chose not to treat the magnitude as a
separate diagnostic issue. This confirms observed controller/Servo
response during the operator trial, not independent proof of commanded
physical motion or of the exact keyboard-to-Twist event count.
State validity remained true, zero contacts, CAN TX 133, seven drives
OFF, physical command publishers absent and execution output unconnected.
The initial kiosk ambiguity was resolved by restarting only the DEV
browser and confirming the operator saw the updated panel.

Read-only discovery on ROS domain 181 confirmed the existing manufacturer
`enable_agx_arm` (SetBool), `control_enable` (SetBool), and
`emergency_stop` (Empty) services. Reuse those interfaces; no new
actuator process or alternate CAN owner is required. The installed
running node's source resolved to SHA-256
52d9101bf8519bf4a71f9b491d259dc4501e72aeb35eba361d1f25f7ef0ca2c3.
Source inspection confirmed that the control gate service changes an
internal field, not the declared startup ROS parameter. Thus a subsequent
parameter read alone is not evidence that a gate service request took
effect. The Empty emergency_stop response is not proof of stopping.
Neither limitation authorizes substituting automatic DISABLE for HOLD.

NERO-RECOVERY-01 remains an actual physical ENABLE blocker: the same
installed source retains enable_flag and re-enables after feedback
recovery irrespective of the startup auto_enable setting. The owner
deferral did not authorize physical activation. The independent
protective system's prevention of unintended restart after communication
loss and its local acceptance have not been established. No drive service
was called, no drive route was opened, and no new control layer was added.
Current physical DEV remains disconnected; CAN TX unchanged at 133.

## Owner clarification — laboratory protective arrangements (2026-12-03)

The owner clarified that the current laboratory arrangement retains the
Stream Deck Plus software STOP/HOLD, with direct local operator
supervision. No additional independent hardware safety circuit is
installed or planned for this stage. This supersedes the earlier
assumption of an independent hardware safeguard. Software HOLD is not
a safety-rated E-STOP or proof of a restart interlock.

NERO-RECOVERY-01 remains unresolved. The decision to defer hardware
expansion does not validate automatic recovery or authorize physical
drive activation. Continue disconnected MANUAL integration and
read-only checks; leave the physical execution route disconnected and
do not initiate a powered CAN-loss/recovery trial. No runtime, driver,
production deployment, or actuator configuration change is made by
this documentation update.

## Shared stock drive-service requests (2026-12-03)

Extracted the existing ENABLE/HOLD/DISABLE service request construction
and sequencing into the existing servo_input module. It uses standard
ROS 2 SetBool and Empty request types, supplied service invocation and
feedback confirmation callbacks, and introduces no ROS node or transport.
The prior isolated fixture now reuses these functions. The shared ENABLE
operation does not open the motion gate; the existing fixture explicitly
opens it only in its isolated test environment. HOLD closes the gate
before requesting the vendor stop, and does not infer a confirmed
physical hold from the Empty response. Explicit DISABLE closes the gate
and requires the caller's independent drive-state confirmation. A rejected
or uncertain request does not trigger automatic retries. This preserves
the existing fixture sequencing, including stopping the sequence on
unconfirmed gate closure; that behavior is not a validated physical
emergency-stop strategy.

Unit tests using the installed ROS Jazzy service message classes and mock
invocations: 10/10 PASS. Existing targeted MANUAL API/Core tests:
11/11 PASS, including explicit rejection of all three drive intents on
physical DEV drive paths. No VirtualBus run, motion publication,
physical drive-service call, new physical drive endpoint, runtime
configuration change, or production restart was performed. The physical
MANUAL capability still reports drive=null. This is code-level preparation,
not an integrated physical drive-control route or hardware acceptance.
NERO-RECOVERY-01 remains a commissioning blocker.

## MANUAL button contract and stock output route — 2026-12-03

The owner chose to preserve the manufacturer's existing recovery behavior
rather than modify the vendor driver or add a restart-interlock software
layer. NERO-RECOVERY-01 remains a documented commissioning hazard; this
decision does not constitute a physical safety acceptance.

The shared MANUAL component now has one set of functional drive-button
handlers and a local authenticated MANUAL drive API/IPC contract. The
existing inspection-free isolated Core fixture supplies test drive
capabilities and exercises ENABLE/HOLD/DISABLE through that contract.
The live physical DEV Core still has no drive-service client or callback:
it reports drive=null, refuses drive commands, and its keyboard path
remains disconnected. No real vendor drive call was made. This is
interface-level integration, not physical actuation or proof of stopping.

The vendor MoveIt launch already supplies the required Joint State
Broadcaster remapping; no bridge or second CAN owner is needed. The
reviewed route plan (not deployed to the physical graph) is:

| Item | Current disconnected DEV | Intended physical composition |
| --- | --- | --- |
| Joint feedback source | Existing factory feedback | Same single factory feedback |
| JTC output | Stock Joint State Broadcaster | Same stock Joint State Broadcaster |
| control_topic | Disconnected topic | Existing factory control/joint_states input |
| follow | true | true |
| auto_control_gate | false | false pending physical acceptance |
| allow_trajectory_execution | false | false for MANUAL-only development |

The intended connection is a standard manufacturer launch argument,
not a new trajectory relay. Fresh alignment, verified gate semantics,
physical STOP/HOLD performance, model/clearance acceptance, protection
against unintended movement and the retained vendor recovery behavior
must be evaluated before activation. In particular the broadcaster
publishes continuously; a disconnected test is not a physical stop test.

The one-shot check_vendor_manual_route.py test launched only the vendor
mock controller composition in a separate localhost ROS domain and
remapped its broadcaster to a dedicated fixture sink, not the physical
topic. The expected seven-axis JointState arrived directly from the
stock broadcaster, with zero JTC position discrepancy, both controllers
active, and mock GenericSystem as the only hardware. It issued no motion
or drive request. Physical CAN TX remained 133 -> 133. The isolated
process group was removed at the end of the test.

Targeted MANUAL API/Core tests 12/12 and WebGUI transport/telemetry
tests 5/5 PASS; TypeScript PASS. Physical DEV was rechecked:
drive=null, 7/7 drives OFF, physical control/joint_states publishers=0,
disconnected output subscribers=0, CAN TX=133. No change of live launch
arguments, vendor source, production configuration or CAN ownership.

WebGUI lint and isolated station build PASS; the build output was
not installed in the running DEV or production service.
