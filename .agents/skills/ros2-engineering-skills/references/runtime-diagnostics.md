# ROS 2 runtime diagnostics

Modified and condensed from upstream 1.11.0 communication, executors, runtime-provenance, workspace-build and system-bringup guidance for Vision (2026-12-14). See [provenance](../UPSTREAM.md).

## Identify the effective environment

Use the active shell and the actual running process as separate evidence. Determine the ROS distribution, installed package version, overlay order, package prefix, launch source, arguments, remappings and effective parameters. A source YAML file may differ from the installed copy and from the parameters loaded by the process. Do not source a different distribution or update packages to resolve a version mismatch without approval.

On an authorized non-actuating diagnostic session, native ROS introspection such as ros2 node info, ros2 topic info --verbose, ros2 param get and ros2 control list_controllers can help establish owners, interfaces and effective configuration. Check the installed CLI's help first. These are inspection options, not a command sequence to execute. The graph or daemon cache can be stale; corroborate with the process and timestamps. Do not activate controllers, publish commands, modify the CAN network or restart services as part of a read-only review.

## QoS and scheduling

ROS 2 matches offered and requested QoS. A BEST_EFFORT publisher cannot satisfy a RELIABLE subscriber; a RELIABLE publisher can satisfy a BEST_EFFORT subscriber when the remaining policies are compatible. Check reliability, durability, history, depth and other applicable policies on both endpoints. A matching policy pair does not prove fresh or correct data. See [ROS 2 Jazzy QoS source](https://github.com/ros2/ros2_documentation/blob/3aa85f3f1d9b26b024f4bb90ff1825acdaf31c08/source/Concepts/Intermediate/About-Quality-of-Service-Settings.rst).

Executors schedule callbacks; callback groups constrain which may overlap. Adding threads does not guarantee progress if callbacks in the same mutually exclusive group block one another. Prefer existing async APIs where appropriate and inspect the actual rclcpp/rclpy API. Measure end-to-end delay, sample age, jitter, rate and CPU load separately before tuning the system. See [ROS 2 Jazzy executor source](https://github.com/ros2/ros2_documentation/blob/3aa85f3f1d9b26b024f4bb90ff1825acdaf31c08/source/Concepts/Intermediate/About-Executors.rst).

## Bringup and build

Inspect the existing launch and systemd service dependencies, device naming and permissions, working directory, logs and process state. Ordering alone is not proof that a dependency is ready. Use the existing vendor launch and controller manager rather than creating duplicate startup services. Check whether a service recovery can replay stale input or re-enable motion; do not change its behavior without the accepted design and test procedure.

Build or test only in the project-approved isolated environment. Reuse existing colcon/ament, test and CI procedures; do not add packages, scripts, installers, services, hooks or dependency changes merely because a skill suggests a generic pattern. No host configuration changes are authorized by this reference.
