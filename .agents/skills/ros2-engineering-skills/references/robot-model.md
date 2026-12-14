# Robot model, transforms and scene evidence

Modified and condensed from upstream 1.11.0 tf2-urdf, manipulation and perception guidance for Vision (2026-12-14). See [provenance](../UPSTREAM.md).

Use the existing AgileX robot description, MoveIt configuration and project-approved calibration. Identify the active URDF/Xacro and SRDF, joint definitions, collision geometry, planning group, joint limits and tool frames. Confirm the installed description and real source of joint states rather than trusting an inactive model copy.

TF2 represents transforms over time. Establish the direction, frame IDs, timestamps and authority of each transform needed for the task. Confirm that the actual joint feedback and robot_state_publisher produce the expected robot geometry. Do not treat a complete-looking TF tree as evidence of correct calibration or current data; check freshness and conflicting broadcasters. See [ROS 2 Jazzy TF2 concept](https://github.com/ros2/ros2_documentation/blob/3aa85f3f1d9b26b024f4bb90ff1825acdaf31c08/source/Concepts/Intermediate/About-Tf2.rst).

For RGB-D and inspection geometry, inspect the existing camera calibration, optical frame, depth units, timestamps and the approved camera-to-robot transform. Reuse supported sensor and MoveIt interfaces. Validate model/scene agreement offline against approved fixture geometry before making any readiness claim. Keep private calibration and inspection data outside the repository.

When a scene or self-collision check stops Servo, record the actual status and affected geometry. Investigate coordinate transforms, joint state, collision geometry and approved scene configuration. Do not disable collision checking, erase collision pairs, shrink buffers or loosen constraints merely to obtain motion. Any geometry correction requires evidence and separate applicable review.

No sensor-driver migration, calibration overwrite, motion, or new perception algorithm is implied by this reference.
