#!/bin/bash
# Procesy producentow z profilem stanowiska. Zadna z tych uslug nie wlacza napedow ani nie wysyla ruchu.
set -eo pipefail
source "$(dirname "$(readlink -f "$0")")/srodowisko.sh"
P="$T/profil"
case "$1" in
  agilex)
    source "$S/experiments/ros2-nero-offline-20261116/install/local_setup.bash"
    export PYTHONPATH="$T/sterownik:$S/tools/nero-sdk/.venv/lib/python3.12/site-packages:$S/baselines/VISION_GUIDED_POSITIONING_V1_20261123/software/isolated_scipy_vendor_deps/usr/lib/python3/dist-packages:$PYTHONPATH"
    for _ in $(seq 60); do ip -details link show can0 2>/dev/null | grep -q 'state ERROR-ACTIVE' && break; sleep 1; done
    ip -details link show can0 | grep -q 'state ERROR-ACTIVE'
    exec /usr/bin/python3 -B -c 'from agx_arm_ctrl.agx_arm_ctrl_single_node import main; main()' --ros-args -r __ns:=/nero_guarded \
      --params-file "$P/agilex.yaml" -p arm_type:=nero -p can_port:=can0 -p fw_version:=v122 -p effector_type:=none \
      -p auto_enable:=false -p control_enabled:=false -p speed_percent:=0 -p fast_mode:=false ;;
  jtc) exec /opt/ros/jazzy/bin/ros2 launch "$T/regulator.launch.py" ;;
  moveit) exec /opt/ros/jazzy/lib/moveit_ros_move_group/move_group --ros-args -r __ns:=/vision_motion_dev \
      --params-file "$P/move_group.yaml" -r joint_states:=/nero_guarded/feedback/joint_states ;;
  *) echo "uslugi.sh agilex|jtc|moveit"; exit 2 ;;
esac
