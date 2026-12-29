# Wspolne srodowisko uslug NERO. Wczytywane przez uslugi.sh i start.sh.
source /opt/ros/jazzy/setup.bash
T="$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")"
S=/srv/vision-data
export AMENT_PREFIX_PATH="$T/overlay:$S/experiments/ros2-nero-offline-20261116/install/agx_arm_description:$AMENT_PREFIX_PATH"
export LD_LIBRARY_PATH="$T/overlay/lib:/usr/lib/aarch64-linux-gnu/blas:/usr/lib/aarch64-linux-gnu/lapack:$LD_LIBRARY_PATH"
export ROS_DOMAIN_ID=181 ROS_LOCALHOST_ONLY=1 PYTHONNOUSERSITE=1 PYTHONDONTWRITEBYTECODE=1 OPENBLAS_NUM_THREADS=1
export ROS_LOG_DIR="${ROS_LOG_DIR:-$S/tmp/vision-nero-log}"
