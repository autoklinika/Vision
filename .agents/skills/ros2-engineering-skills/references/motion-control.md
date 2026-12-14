# MoveIt Servo and ros2_control in Vision

Modified and condensed from upstream 1.11.0 manipulation and hardware-interface guidance for Vision (2026-12-14). See [provenance](../UPSTREAM.md).

## Native ownership and interface review

Use the approved architecture and existing vendor stack. Inspect the AgileX controller's actual driver/plugin, claimed command and state interfaces, joint names/order, units, controller state, and publisher/subscriber relationships before planning an integration. A valid ROS graph does not prove that the hardware interface accepts or executes a command. Do not replace the manufacturer-provided path with direct CAN writes, a parallel driver or a custom trajectory forwarding process.

MoveIt Servo handles jogging and its motion constraints; the native Joint Trajectory Controller (JTC) executes joint trajectories through its configured hardware interfaces. Vision Core coordinates the existing components; it does not duplicate their motion control. For physical hardware, separate authorization and acceptance remain mandatory.

## Verified Servo parameter correction: MoveIt 2.12.4

The [generated parameter schema](https://github.com/moveit/moveit2/blob/1ade0e9dcf50dbbbc3a984b995c786cf12736235/moveit_ros/moveit_servo/config/servo_parameters.yaml) and [ServoNode implementation](https://github.com/moveit/moveit2/blob/1ade0e9dcf50dbbbc3a984b995c786cf12736235/moveit_ros/moveit_servo/src/servo_node.cpp) are the primary sources, pinned to the commit resolving tag 2.12.4.

| Name | Verified meaning in 2.12.4 |
| --- | --- |
| `publish_period` | Positive period in seconds; the loop derives its nominal rate from the inverse. The schema marks it read-only. |
| `command_in_type` | Incoming command units, either `unitless` (normalized) or `speed_units` (m/s and rad/s). |
| `cartesian_command_in_topic` | Configured TwistStamped input topic; resolve names/remaps rather than assuming a namespace. |
| `joint_command_in_topic`, `pose_command_in_topic` | Configured joint-jog and pose input topics. |
| `command_out_topic`, `command_out_type` | Configured output topic and message type; this release supports JointTrajectory and Float64MultiArray. |
| `joint_limit_margins` | Nonnegative array in each joint variable's own units; a single entry applies to all or one per active group DOF. |
| `check_collisions` | Native collision checking with the planning scene monitor; preserve the configured safety policy. |
| `incoming_command_timeout` | Command age threshold in seconds. This is not proof of a physical stop or the drive's independent timeout. |

Do not import the upstream Humble YAML example. Its claims that Jazzy renamed publish_period to publish_frequency and removed command_in_type are false for 2.12.4. The example's singular joint_limit_margin is not the plural array in this schema. Other Humble-only fields and default topic names must not be carried over by assumption. Do not copy upstream example rates, gains, velocities, limits or timeouts into Vision. Verify the actual installed schema if it differs from this reference version.

ServoNode exposes native switch_command_type and pause_servo services. The active command category and command_in_type units are distinct concepts. Inspect the actual service types and installed source; a pause acknowledgment does not demonstrate a physical stop. This skill contains no motion commands or example service invocations.

## JTC handoff

The [Jazzy JTC user documentation](https://control.ros.org/jazzy/doc/ros2_controllers/joint_trajectory_controller/doc/userdoc.html) distinguishes the JointTrajectory topic interface and the FollowJointTrajectory action interface. Both use a trajectory message; the action adds execution feedback and result handling. The topic interface has no per-command action result. Check the existing path and applicable controller version instead of introducing a new abstraction.

For the approved Servo-to-JTC path, verify the existing output type, resolved topic, complete joint set, ordering, state/command interface claims, active controller, current feedback and fault/stop behavior. The native driver/hardware interface remains the sole owner of the actuator path. A topic match or successful software test is not a hardware acceptance result.

Preserve the accepted MANUAL stop and recovery requirements. A collision-related halt is a reason to check geometry, transforms, state and collision objects, not to switch off collision checking. See [verification](verification.md).
