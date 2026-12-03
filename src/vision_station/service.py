"""Run the independent Vision station/Core host without an active inspection."""
import argparse
import signal

from .host import CoreHost
from .server import CoreServer
from .inspection import systemd_diagnostics
from .luxonis_ir import IRController
from .nero_clear_coordinator import RosClearTransport
from .client import RemoteStationOwner


def main(argv=None, *, composition=None, catalog_dir=None, diagnostics=None, review_authority=None, composition_factory=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--socket", required=True)
    parser.add_argument("--library-root", required=True)
    parser.add_argument("--session-root", help="Existing private 0700 directory; no runtime composition is enabled by this option alone.")
    parser.add_argument("--diagnostics-disabled", action="store_true", help="Explicitly disable service probes in isolated fixtures.")
    parser.add_argument("--readiness-report", help="Explicit private local ROS observer metadata file (diagnostic only).")
    parser.add_argument("--nero-directory", help="Private volatile read-only NERO observer directory.")
    parser.add_argument("--nero-clear-overlay", help="Explicit generated ROS interface overlay on NVMe; no default.")
    parser.add_argument("--nero-clear-ros-directory", help="Existing private NVMe ROS log directory.")
    parser.add_argument("--nero-clear-idle-socket", help="Independent production idle interlock socket.")
    parser.add_argument("--nero-history-directory", help="Explicit existing private NVMe directory for NERO fault history.")
    parser.add_argument("--luxonis-directory", help="Private volatile read-only Luxonis observer directory.")
    parser.add_argument("--luxonis-ir-control", action="store_true", help="Explicitly enable standalone camera IR control.")
    parser.add_argument("--luxonis-ir-idle-socket", help="Optional separate Core read-only idle interlock (required in DEV).")
    parser.add_argument("--manual-dev-servo", action="store_true",
                        help="Disconnected local physical DEV TwistStamped input only.")
    args = parser.parse_args(argv)
    if args.manual_dev_servo and (not args.nero_directory or args.session_root or composition is not None
                                  or composition_factory is not None or review_authority is not None
                                  or args.nero_clear_overlay or args.diagnostics_disabled):
        parser.error("MANUAL DEV requires read-only NERO diagnostics without inspection or drive controls")
    if args.luxonis_ir_control and (not args.luxonis_directory or args.diagnostics_disabled):
        parser.error("IR control requires the configured Luxonis observer")
    if args.luxonis_ir_idle_socket and not args.luxonis_ir_control:
        parser.error("IR idle interlock requires explicit IR control")
    clear_options=(args.nero_clear_overlay,args.nero_clear_ros_directory,args.nero_clear_idle_socket)
    if any(clear_options) and (not all(clear_options) or not args.nero_history_directory):
        parser.error("NERO clear requires all explicit overlay, ROS directory, idle socket and history options")
    if args.nero_history_directory and not args.nero_directory:
        parser.error("NERO history requires the observer")
    if args.nero_directory and args.diagnostics_disabled:
        parser.error("NERO monitor requires explicit non-fixture diagnostics configuration")
    if args.luxonis_directory and args.diagnostics_disabled:
        parser.error("Luxonis monitor requires an explicit non-fixture diagnostics configuration")
    if args.readiness_report and (args.diagnostics_disabled or diagnostics is not None):
        parser.error("readiness report requires the default diagnostic provider")
    if args.readiness_report:
        diagnostics = lambda: systemd_diagnostics(args.readiness_report)
    def stop(_signal, _frame):
        raise KeyboardInterrupt()
    signal.signal(signal.SIGTERM, stop)
    manual_dev_twist = None
    if args.manual_dev_servo:
        from .servo_input import DevServoPublisher
        manual_dev_twist = DevServoPublisher()
    try:
        server = CoreServer(args.socket, host_factory=lambda: CoreHost(
            args.library_root, session_root=args.session_root, composition=composition,
            catalog_dir=catalog_dir, review_authority=review_authority, composition_factory=composition_factory, nero_directory=args.nero_directory, nero_history_directory=args.nero_history_directory, nero_clear_transport=RosClearTransport(args.nero_clear_overlay,args.nero_clear_ros_directory) if args.nero_clear_overlay else None, nero_clear_interlock=RemoteStationOwner(args.nero_clear_idle_socket).station_report if args.nero_clear_idle_socket else None, luxonis_directory=args.luxonis_directory, luxonis_ir=IRController() if args.luxonis_ir_control else None, luxonis_ir_interlock=RemoteStationOwner(args.luxonis_ir_idle_socket).station_report if args.luxonis_ir_idle_socket else None, diagnostics=(lambda: ()) if args.diagnostics_disabled else diagnostics, manual_dev_twist=manual_dev_twist))
    except Exception:
        if manual_dev_twist is not None:
            manual_dev_twist.close()
        parser.exit(1, "Core station configuration rejected; check private paths and ownership.\n")
    try:
        print("VISION_CORE_SERVICE_STARTED state=NO_ACTIVE_SESSION readiness=UNKNOWN", flush=True)
        server.serve_forever(poll_interval=0.2)
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        if manual_dev_twist is not None:
            manual_dev_twist.close()


if __name__ == "__main__":
    main()
