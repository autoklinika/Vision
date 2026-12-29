#!/bin/bash
# Proba z wirtualnym robotem. Kontener bez sieci, bez CAN i bez praw zapisu poza /tmp.
set -eu
T="$(dirname "$(readlink -f "$0")")"; S=/srv/vision-data; E=$S/experiments/ros2-nero-offline-20261116
exec docker run --rm --name nero-ruch-proba --pull=never --network none --read-only --cap-drop ALL --security-opt no-new-privileges \
 --user "$(id -u):$(id -g)" --tmpfs /tmp:exec,size=300m --pids-limit 300 --shm-size=256m --cpus 2 -e SKRYPT="${1:-proba}" -e HOME=/tmp -e ROS_LOG_DIR=/tmp/log -e OPENBLAS_NUM_THREADS=1 \
 -v "$T":/t:ro \
 -v "$S/experiments/c8r5ab-wrpMGPQy/dev-r5/cache/install":/msgs:ro -v "$E/install/agx_arm_description":/desc:ro -v "$E/src/agx_arm_ros/src/agx_arm_description":"$E/src/agx_arm_ros/src/agx_arm_description":ro \
 -v "$E/build/agx_arm_description/ament_cmake_index":"$E/build/agx_arm_description/ament_cmake_index":ro \
 -v "$T/overlay":/hw:ro -v "$E/src/agx_arm_ros/src":/src:ro -v "$S/tools/nero-sdk/.venv/lib/python3.12/site-packages":/sdk:ro \
 -v "$S/baselines/VISION_GUIDED_POSITIONING_V1_20261123/software/isolated_scipy_vendor_deps/usr/lib/python3/dist-packages":/scipy:ro \
 -v /usr:/usr:ro -v /opt/ros:/opt/ros:ro -v /etc/ld.so.cache:/etc/ld.so.cache:ro -w /tmp python:3.12-slim /bin/bash -c '
 export PATH=/usr/bin:/bin; source /opt/ros/jazzy/setup.bash; source /msgs/local_setup.bash
 export PYTHONPATH=/t/sterownik:/sdk:/scipy:$PYTHONPATH AMENT_PREFIX_PATH=/hw:/desc:$AMENT_PREFIX_PATH
 export LD_LIBRARY_PATH=/hw/lib:/usr/lib/aarch64-linux-gnu/blas:/usr/lib/aarch64-linux-gnu/lapack:$LD_LIBRARY_PATH ROS_DOMAIN_ID=181 ROS_LOCALHOST_ONLY=1 PYTHONDONTWRITEBYTECODE=1
 timeout 900 python3 -Bu /t/$SKRYPT.py; k=$?; [ $k = 0 ] || tail -n 25 /tmp/*.log; exit $k'
