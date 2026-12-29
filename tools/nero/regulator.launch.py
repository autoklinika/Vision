"""Model robota i regulator JTC. Regulator startuje nieaktywny."""
from pathlib import Path
from launch import LaunchDescription
from launch.actions import Shutdown
from launch_ros.actions import Node


def generate_launch_description():
    p, ns = Path(__file__).resolve().parent / 'profil', '/vision_motion_dev'
    return LaunchDescription([
        Node(package='robot_state_publisher', executable='robot_state_publisher', namespace=ns, on_exit=Shutdown(),
             parameters=[str(p / 'rsp.yaml')], remappings=[('joint_states', '/nero_guarded/feedback/joint_states')]),
        Node(package='controller_manager', executable='ros2_control_node', namespace=ns, on_exit=Shutdown(),
             parameters=[str(p / 'controllers.yaml')],
             remappings=[(t, ns + '/unconnected/joint_states') for t in ('joint_states', '/joint_states')]),
        Node(package='controller_manager', executable='spawner', namespace=ns,
             arguments=['arm_controller', '--inactive', '-c', ns + '/controller_manager', '-p', str(p / 'controllers.yaml')])])
