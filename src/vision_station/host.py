"""Backend ownership outside the WebGUI/API process, including the idle state."""
import threading
import time

from vision_api.access import ReportUnavailable, MotionSupersededByHold
from vision_api.station_owner import StationOwner
from vision_modules.ecu_library_backend import ECULibraryService
from vision_runtime import VisionRuntimeCoordinator
from .inspection import InspectionOwner, InspectionRejected
from .draft_editor import DraftEditor, DraftConflict, EDITOR_LOCK_TIMEOUT
from .servo_input import (
    velocity, valid_drive, valid_drive_intent, drive_result_matches, MANUAL_DEV_SCHEMA,
    disconnected_feedback, manual_feedback, vendor_drive_action, vendor_gate_request,
)
from .luxonis import LuxonisMonitor
from .nero import NeroMonitor
from .nero_diagnostics import projection
from .nero_history import FaultHistory, HistorySampler
from .nero_clear import result as clear_result, validate_result as validate_clear_result
from .nero_clear_coordinator import eligible as nero_eligible, envelope as nero_clear_envelope, valid_actor, valid_intent
from .luxonis_ir import IRRejected, controllable, validate_request


class CoreHost:
    """Own station data and retain an optional actual inspection coordinator.

    An idle station is a real backend state, not a synthetic inspection. No
    Workflow, Journal, profile approval, evidence or hardware operation is
    created at startup. A trusted backend composition can attach an already
    constructed coordinator once its real declaration and inputs exist.
    Neither attachment nor cleanup is exposed by the private read protocol.
    """

    def __init__(self, library_root, *, composition=None, session_root=None, diagnostics=None, catalog_dir=None, review_authority=None, composition_factory=None, luxonis_directory=None, luxonis_ir=None, luxonis_ir_interlock=None, nero_directory=None, nero_history_directory=None, nero_clear_transport=None, nero_clear_interlock=None, simulation_twist=None, simulation_drive=None, manual_dev_twist=None, manual_dev_drive=False, manual_dev_motion=False):
        if simulation_twist is not None and (not callable(simulation_twist) or any(v is not None for v in (composition, session_root, composition_factory, review_authority, luxonis_directory, luxonis_ir, luxonis_ir_interlock, nero_directory, nero_history_directory, nero_clear_transport, nero_clear_interlock))):
            raise ValueError("simulation input requires an isolated, inspection-free fixture")
        if simulation_drive is not None and (simulation_twist is None or not callable(simulation_drive)):
            raise ValueError("drive services require the isolated simulation fixture")
        if manual_dev_twist is not None and (nero_directory is None or any(
                v is not None for v in (simulation_twist, simulation_drive, composition,
                                       session_root, composition_factory, review_authority,
                                       nero_clear_transport, nero_clear_interlock))):
            raise ValueError("MANUAL DEV requires disconnected physical diagnostics and no inspection")
        if type(manual_dev_drive) is not bool or (manual_dev_drive and manual_dev_twist is None):
            raise ValueError("drive commissioning requires MANUAL DEV")
        if type(manual_dev_motion) is not bool or (manual_dev_motion and not manual_dev_drive):
            raise ValueError("connected MANUAL requires an explicit drive configuration")
        self._manual_dev_motion = manual_dev_motion
        self._manual_motion_snapshot = None
        self._manual_dev_drive = manual_dev_drive
        self._manual_gate_ack = None
        self._manual_drive_uncertain = False
        self._manual_dev_twist = manual_dev_twist
        self._simulation_twist = simulation_twist
        self._simulation_drive = simulation_drive
        self.library = ECULibraryService(library_root, catalog_dir=catalog_dir)
        if review_authority is not None:
            from .reference_review import ReviewAuthority
            if not isinstance(review_authority,ReviewAuthority):
                raise ValueError("explicit review authority required")
        self._review_authority = review_authority
        if composition_factory is not None:
            if composition is not None or not callable(composition_factory):
                raise ValueError("one explicit composition source required")
            composition=composition_factory(self.library)
        self._reader = StationOwner(self.library)
        self.library_reader = self._reader.library_reader
        self._lifecycle_lock = threading.RLock()
        self._simulation_hold = threading.Lock()
        self._dev_hold = threading.Lock()
        self._dev_hold_completed_ms = -1
        # The isolated drive fixture cannot attach a runtime or own an inspection.
        # Keep inspection calls serialized without competing with simulated ENABLE.
        self._inspection_lock = (threading.RLock() if simulation_drive is not None
                                 else self._lifecycle_lock)
        self._runtime = None
        self._view_id = None
        self._draft_editor = DraftEditor(self)
        self._luxonis = LuxonisMonitor(luxonis_directory)
        self._nero = NeroMonitor(nero_directory)
        self._luxonis_ir = luxonis_ir
        self._luxonis_ir_interlock = luxonis_ir_interlock
        self._inspection = InspectionOwner(self, composition=composition, session_root=session_root, diagnostics=diagnostics)
        self._nero_history = None
        self._nero_clear_transport = nero_clear_transport
        self._nero_clear_interlock = nero_clear_interlock
        if nero_clear_transport is not None and (nero_history_directory is None or nero_clear_interlock is None):
            raise ValueError("NERO clear requires durable history and separate idle interlock")
        if nero_history_directory is not None:
            if nero_directory is None:
                raise ValueError("NERO history requires its observer")
            self._nero_history = HistorySampler(FaultHistory(nero_history_directory),
                self._nero, lambda: self.station_report()["instanceId"])

    def close_nero_history(self):
        if self._nero_history is not None:
            sampler, self._nero_history = self._nero_history, None
            sampler.close()

    def nero_diagnostics_report(self):
        r=self.nero_report()
        history=self._nero_history is not None and self._nero_history.available
        return projection(r,history_available=history,
            clear_available=bool(history and self._nero_clear_transport is not None
                                 and self.station_report()["state"]=="NO_ACTIVE_SESSION" and nero_eligible(r)))

    def nero_history_report(self, source="ALL", status="ALL", before=0):
        if self._nero_history is None:
            raise ReportUnavailable()
        return self._nero_history.history.page(self.station_report()["instanceId"],source,status,before)


    def nero_clear_history_report(self, source="ALL", before=0):
        if self._nero_history is None:
            raise ReportUnavailable()
        return self._nero_history.history.attempts(self.station_report()["instanceId"],source,before)

    def clear_nero(self, *, operator, **intent):
        import time
        if not valid_intent(intent) or not valid_actor(operator):
            raise ValueError("invalid NERO clear request")
        instance,operation,scope=(intent[k] for k in ("instanceId","operationId","scope"))
        def reply(status,reason,**kwargs):
            return nero_clear_envelope(instance,clear_result(operation,scope,status,reason,**kwargs))
        if not self._lifecycle_lock.acquire(timeout=EDITOR_LOCK_TIMEOUT):
            return reply("REJECTED","BUSY")
        try:
            if self.station_report()["instanceId"]!=instance:
                return reply("REJECTED","INTERLOCK")
            if self._nero_history is None or not self._nero_history.available:
                return reply("REJECTED","HISTORY_UNAVAILABLE")
            history=self._nero_history.history
            # Refresh observed episodes before reserving and linking the attempt.
            r=self.nero_report()
            history.observe(r)
            prior=history.begin_clear(operation,scope,operator,time.time())
            if prior is not None:
                return nero_clear_envelope(instance,prior)
            def rejected(reason):
                return clear_result(operation,scope,"REJECTED",reason)
            v=rejected("NOT_COMMISSIONED")
            if self._nero_clear_transport is not None:
                v=rejected("INTERLOCK")
                if (self.station_report()["state"]=="NO_ACTIVE_SESSION"
                        and not self._inspection._poisoned and not self._inspection._marker_exists()
                        and nero_eligible(r)):
                    try:
                        other=self._nero_clear_interlock()
                    except Exception:
                        other={}
                    if other.get("coreConnection")=="CONNECTED" and other.get("state")=="NO_ACTIVE_SESSION":
                        try:
                            v=self._nero_clear_transport.change(operation,scope)
                            if not validate_clear_result(v) or v["operationId"]!=operation or v["scope"]!=scope:
                                raise ValueError("invalid driver response")
                        except Exception:
                            v=clear_result(operation,scope,"UNVERIFIED","TRANSPORT_UNAVAILABLE",invoked=None)
            history.finish_clear(operation,v,time.time())
            return nero_clear_envelope(instance,v)
        finally:
            self._lifecycle_lock.release()

    def attach_runtime(self, runtime):
        if not isinstance(runtime, VisionRuntimeCoordinator):
            raise ValueError("an existing Vision Runtime coordinator is required")
        with self._lifecycle_lock:
            if self._simulation_twist is not None or self._manual_dev_twist is not None:
                raise ValueError("disconnected MANUAL cannot attach an inspection")
            if self._inspection.owned_id is not None:
                raise ValueError("owned inspection cannot be replaced")
            view_id = self._reader.bind_core(runtime.engine)
            self._runtime, self._view_id = runtime, view_id
            return view_id

    def clear_runtime(self, expected_view_id):
        """Retired cleanup cannot detach a newer inspection.

        Read bindings keep their engine alive and reject a concurrent cutover.
        The actual runtime composition closes its retired journal only after
        completing its own work; this read adapter never closes an engine.
        """
        with self._lifecycle_lock:
            if self._view_id != expected_view_id or self._runtime is None:
                return False
            if not self._reader.clear_core(expected_view_id):
                return False
            self._runtime, self._view_id = None, None
            return True

    def station_report(self):
        report = self._reader.station_report()
        # This is emitted by the live independent Core process. The API proxy
        # trusts it only after a successful, validated same-UID socket exchange.
        # Connection is independent of whether a specimen inspection exists.
        report["coreConnection"] = "CONNECTED"
        return report

    def manual_dev_servo_report(self):
        # The existing isolated drive fixture exercises the same UI/API contract.
        # It cannot share a physical station composition (constructor guard).
        if self._simulation_drive is not None:
            return {**self.simulation_servo_report(), "schema": MANUAL_DEV_SCHEMA}
        report = self.station_report()
        available = (self._manual_dev_twist is not None
                     and report["state"] == "NO_ACTIVE_SESSION"
                     and self._runtime is None and self._inspection.owned_id is None)
        drive = None
        if self._manual_dev_drive:
            feedback = self.nero_report()
            motors = feedback["motors"]
            gate = self._manual_gate_ack
            if (self._manual_motion_snapshot is not None
                    and self._manual_dev_twist.stop_snapshot() != self._manual_motion_snapshot):
                gate = None
            available = (available and self._manual_dev_motion and self._manual_motion_snapshot is not None
                         and gate is not None and not self._manual_drive_uncertain
                         and manual_feedback(feedback, True) and self._manual_dev_twist.ready())
            drive = {"enabled": [row["enabled"] for row in motors["rows"]] if motors else [None] * 7,
                     "gateAcknowledged": gate}
        elif available:
            available = disconnected_feedback(self.nero_report()) and self._manual_dev_twist.ready()
        return {"schema": MANUAL_DEV_SCHEMA, "source": "STATION",
                "instanceId": report["instanceId"], "available": available, "drive": drive}

    def manual_dev_drive_command(self, intent):
        if not self._manual_dev_drive:
            return {**self.simulation_drive_command(intent), "schema": MANUAL_DEV_SCHEMA}
        hold = (valid_drive_intent(intent) and intent["action"] == "HOLD"
                and intent["instanceId"] == self._reader.instance_id)
        if hold and not self._dev_hold.acquire(blocking=False):
            raise ReportUnavailable()
        acquired = False
        try:
            if hold:
                # Reserve the next turn without extending the original freshness window.
                remaining = (intent["sentAt"] + 1000 - time.time_ns() // 1_000_000) / 1000
                acquired = self._lifecycle_lock.acquire(timeout=max(0., min(1., remaining)))
                if not acquired or not valid_drive_intent(intent):
                    self._manual_drive_uncertain = True
                    self._manual_gate_ack = None
                    raise ReportUnavailable()
            else:
                acquired = self._lifecycle_lock.acquire(blocking=False)
                if not acquired:
                    raise ReportUnavailable()
            self._admit_drive_request(intent)
            if intent["action"] == "ENABLE" and self._dev_hold.locked():
                raise ReportUnavailable()
            if not self._manual_dev_twist.drive_owner():
                raise ReportUnavailable()
            action = intent["action"]
            if action != "ENABLE":
                self._manual_motion_snapshot = None
            stop_snapshot = None
            if action == "ENABLE":
                feedback = self.nero_report()
                if (self._manual_gate_ack is not False
                        or not disconnected_feedback(feedback)
                        or not self._manual_dev_twist.ready()
                        or any(row["velocityRadS"] is None or row["velocityRadS"] != 0
                               for row in feedback["joints"]["rows"])):
                    raise ReportUnavailable()
                if self._manual_dev_motion:
                    stop_snapshot = self._manual_dev_twist.stop_snapshot()
                    if stop_snapshot is None:
                        raise ReportUnavailable()
            def acknowledge(value):
                # After an uncertain operation the acknowledgement is no
                # longer valid for re-arming this commissioning instance.
                self._manual_gate_ack = None if self._manual_drive_uncertain else value
            def confirm(enabled):
                deadline = time.monotonic() + 3.0
                while time.monotonic() < deadline:
                    feedback = self.nero_report()
                    motors = feedback["motors"]
                    if (feedback["observer"] == "ACTIVE" and motors is not None
                            and motors["stamp"] > requested_at
                            and all(row["enabled"] is enabled for row in motors["rows"])):
                        return
                    time.sleep(0.1)
                raise ReportUnavailable()
            requested_at = None
            def invoke(name, request):
                nonlocal requested_at
                response = self._manual_dev_twist.invoke_drive(name, request)
                if name == "enable_agx_arm":
                    requested_at = time.time()
                return response
            cancelled = False
            try:
                if stop_snapshot is not None:
                    self._manual_dev_twist.prepare_measured_controller(feedback)
                    if (self._manual_dev_twist.stop_snapshot() != stop_snapshot
                            or not self._manual_dev_twist.ready()
                            or not disconnected_feedback(self.nero_report())):
                        raise ReportUnavailable()
                if action == "ENABLE" and (self._dev_hold.locked() or self._manual_drive_uncertain):
                    # No drive request was sent. Leave the pending HOLD to close the gate.
                    self._manual_motion_snapshot = None
                    cancelled = True
                    raise ReportUnavailable()
                vendor_drive_action(action, invoke=invoke, acknowledge_gate=acknowledge, confirm_drives=confirm)
                if stop_snapshot is not None:
                    if self._manual_dev_twist.stop_snapshot() != stop_snapshot:
                        raise ReportUnavailable()
                    self._manual_motion_snapshot = stop_snapshot
                report = self.manual_dev_servo_report()
                drive = report["drive"]
                if (not valid_drive(drive)
                        or (action in ("ENABLE", "DISABLE") and
                            drive["enabled"] != [action == "ENABLE"] * 7)):
                    raise ReportUnavailable()
                if hold:
                    self._dev_hold_completed_ms = time.time_ns() // 1_000_000
                return report
            except Exception as exc:
                if cancelled:
                    raise
                self._manual_motion_snapshot = None
                self._manual_drive_uncertain = True
                self._manual_gate_ack = None
                raise ReportUnavailable() from exc
        finally:
            if acquired:
                self._lifecycle_lock.release()
            if hold:
                self._dev_hold.release()

    def manual_dev_servo_input(self, intent):
        if type(intent) is dict and "gateOnly" in intent:
            if not self._manual_dev_motion or intent["gateOnly"] is not True:
                raise ReportUnavailable()
            intent = intent.copy()
            del intent["gateOnly"]
            return self._connected_manual_input(intent, gate_only=True)
        if self._manual_dev_motion:
            return self._connected_manual_input(intent)
        if self._manual_dev_drive:
            raise ReportUnavailable()
        if self._simulation_drive is not None:
            return {**self.simulation_servo_input(intent), "schema": MANUAL_DEV_SCHEMA}
        return self._servo_input(intent, disconnected=True)

    def _check_dev_hold(self, intent):
        # A queued sample can reach Core after HOLD released its reservation.
        pending = self._dev_hold.locked()
        if self._manual_drive_uncertain:
            raise ReportUnavailable()
        if (type(intent) is dict and intent.get("instanceId") == self._reader.instance_id
                and type(intent.get("sentAt")) is int
                and (pending or intent["sentAt"] < self._dev_hold_completed_ms)):
            try:
                if any(velocity(intent)):
                    raise MotionSupersededByHold()
            except ValueError:
                pass
        if pending:
            raise ReportUnavailable()

    def _connected_manual_input(self, intent, *, gate_only=False):
        if not self._lifecycle_lock.acquire(blocking=False):
            self._check_dev_hold(intent)
            raise ReportUnavailable()
        try:
            self._check_dev_hold(intent)
            values = velocity(intent)
            if gate_only and (self._manual_gate_ack is not False or not any(values)):
                raise ReportUnavailable()
            report = self.manual_dev_servo_report()
            if intent["instanceId"] != report["instanceId"]:
                raise ReportUnavailable()
            if not report["available"]:
                self._manual_motion_snapshot = None
                raise ReportUnavailable()
            if self._manual_gate_ack is False:
                if not any(values):
                    return report
                return self._open_manual_motion_gate(intent)
            self._check_dev_hold(intent)
            self._manual_dev_twist.publish(values, intent["sentAt"])
            return report
        finally:
            self._lifecycle_lock.release()

    def _open_manual_motion_gate(self, intent):
        transport = self._manual_dev_twist
        opening_attempted = False

        def acknowledge(value):
            self._manual_gate_ack = value

        try:
            with transport.lock_gate_open(self._manual_motion_snapshot):
                feedback = self.nero_report()
                if (not manual_feedback(feedback, True) or not transport.ready()
                        or any(row["velocityRadS"] != 0 for row in feedback["joints"]["rows"])
                        or not transport.controller_matches(feedback, timeout=.2)):
                    raise ReportUnavailable()
                # Controller/lock checks can outlive the operator sample.
                velocity(intent)
                def invoke(name, request):
                    def check_open():
                        if self._dev_hold.locked() or self._manual_drive_uncertain:
                            raise ReportUnavailable()
                        velocity(intent)
                    return transport.invoke_drive(name, request, before_send=check_open)
                opening_attempted = True
                vendor_gate_request(invoke, acknowledge, True)
                # The event that authorized gate opening is consumed. The
                # next fresh key sample is the first actual motion intent.
            return self.manual_dev_servo_report()
        except Exception as exc:
            self._manual_motion_snapshot = None
            self._manual_gate_ack = None
            self._manual_drive_uncertain = True
            if opening_attempted:
                try:
                    # An expired request may still execute at the vendor.
                    # Close the gate instead of retrying the open request.
                    vendor_gate_request(transport.invoke_drive, lambda _: None, False)
                except Exception:
                    # Keep the outcome unknown and block this Core instance.
                    pass
            raise ReportUnavailable() from exc

    def simulation_servo_report(self):
        drive = self._simulation_drive(None) if self._simulation_drive is not None else None
        if self._simulation_drive is not None and not valid_drive(drive):
            raise ReportUnavailable()
        if drive is not None and self._manual_drive_uncertain:
            # Keep the existing controls visible but never infer admission
            # from a later positive report after an uncertain operation.
            drive = {**drive, "gateAcknowledged": None}
        return {"schema": "vision.api.simulation-servo.v1", "source": "STATION",
                "instanceId": self.station_report()["instanceId"],
                "available": self._simulation_twist is not None, "drive": drive}

    def _reject_servo_input(self, intent, disconnected):
        # Only a fresh nonzero command for this simulation can be superseded.
        # This is not a confirmation that HOLD completed.
        if (not disconnected and self._simulation_hold.locked()
                and type(intent) is dict and intent.get("instanceId") == self._reader.instance_id):
            try:
                moving = any(velocity(intent))
            except ValueError:
                moving = False
            if moving:
                raise MotionSupersededByHold()
        raise ReportUnavailable()

    def simulation_servo_input(self, intent):
        return self._servo_input(intent, disconnected=False)

    def _servo_input(self, intent, *, disconnected):
        """One existing Core input path; preserve distinct admission checks.

        Disconnected DEV and the isolated simulation are not physical motion
        modes. Never use simulation feedback as a physical authorization.
        """
        if not self._lifecycle_lock.acquire(blocking=False):
            self._reject_servo_input(intent, disconnected)
        try:
            if not disconnected and self._simulation_hold.locked():
                self._reject_servo_input(intent, disconnected)
            if disconnected:
                values = velocity(intent)
                report = self.manual_dev_servo_report()
                if not report["available"] or intent["instanceId"] != report["instanceId"]:
                    raise ReportUnavailable()
                # Report includes stationary OFF feedback and isolated ROS graph.
                publish = self._manual_dev_twist.publish
            else:
                report = self.simulation_servo_report()
                if not report["available"] or intent.get("instanceId") != report["instanceId"]:
                    raise ReportUnavailable()
                station = self.station_report()
                if (station["instanceId"] != report["instanceId"]
                        or station["state"] != "NO_ACTIVE_SESSION"
                        or self._runtime is not None or self._inspection.owned_id is not None):
                    raise ReportUnavailable()
                values = velocity(intent)
                drive = report["drive"]
                if any(values) and self._simulation_drive is not None and (
                        drive is None or drive["gateAcknowledged"] is not True
                        or drive["enabled"] != [True] * 7):
                    raise ReportUnavailable()
                publish = self._simulation_twist
            # Exactly one direct TwistStamped through the admitted transport.
            # Servo owns the command timeout; no new loop, queue or retry.
            if not disconnected and self._simulation_hold.locked():
                self._reject_servo_input(intent, disconnected)
            publish(values, intent["sentAt"])
            return report
        finally:
            self._lifecycle_lock.release()

    def _admit_drive_request(self, intent):
        """Shared request validation under the existing lifecycle lock.

        The caller must still check its distinct transport and commissioning
        conditions. This does not admit a connected physical motion mode.
        """
        if not valid_drive_intent(intent):
            raise ValueError("invalid drive intent")
        station = self.station_report()
        if (intent["instanceId"] != station["instanceId"]
                or station["state"] != "NO_ACTIVE_SESSION"
                or self._runtime is not None or self._inspection.owned_id is not None
                or (intent["action"] == "ENABLE" and self._manual_drive_uncertain)):
            raise ReportUnavailable()

    def simulation_drive_command(self, intent):
        # Simulation only. Reserve HOLD before waiting for an in-flight publish.
        # Motion never waits or retries. Keep the existing drive freshness window.
        hold = (self._simulation_drive is not None and type(intent) is dict
                and intent.get("action") == "HOLD" and valid_drive_intent(intent)
                and intent["instanceId"] == self._reader.instance_id)
        if hold and not self._simulation_hold.acquire(blocking=False):
            raise ReportUnavailable()
        acquired = False
        try:
            if hold:
                remaining = (intent["sentAt"] + 1000 - time.time_ns() // 1_000_000) / 1000
                acquired = self._lifecycle_lock.acquire(timeout=max(0., min(1., remaining)))
            else:
                acquired = self._lifecycle_lock.acquire(blocking=False)
            if not acquired or (not hold and self._simulation_hold.locked()):
                if hold:
                    # An admitted HOLD expired while a publication was in flight.
                    # Never infer a closed gate or allow a later movement.
                    self._manual_drive_uncertain = True
                raise ReportUnavailable()
            try:
                self._admit_drive_request(intent)
            except (ValueError, ReportUnavailable):
                if hold:
                    self._manual_drive_uncertain = True
                raise
            if self._simulation_drive is None:
                raise ReportUnavailable()
            # Isolated fixture only. Retain the same unknown-outcome policy
            # as stationary commissioning; an acknowledgement is not proof
            # of completed physical stopping.
            try:
                result = self._simulation_drive(intent["action"])
                report = self.simulation_servo_report()
                drive = report["drive"]
                if not drive_result_matches(intent["action"], result, drive,
                                            uncertain=self._manual_drive_uncertain):
                    raise ReportUnavailable()
                return report
            except Exception as exc:
                self._manual_drive_uncertain = True
                raise ReportUnavailable() from exc
        finally:
            if acquired:
                self._lifecycle_lock.release()
            if hold:
                self._simulation_hold.release()

    def nero_report(self):
        return self._nero.report(self.station_report()["instanceId"])

    def luxonis_report(self, *, preview=False):
        station=self.station_report()
        report=self._luxonis.report(station["instanceId"],preview=preview,
            idle=station["state"]=="NO_ACTIVE_SESSION")
        if self._luxonis_ir is not None:
            report["irControlAvailable"]=controllable(report)
        return report

    def luxonis_ir(self, **intent):
        if not validate_request(intent):
            raise ValueError("invalid IR command")
        if not self._lifecycle_lock.acquire(timeout=EDITOR_LOCK_TIMEOUT):
            raise IRRejected()
        try:
            r=self.luxonis_report()
            if (self._luxonis_ir is None or r["instanceId"]!=intent["instanceId"]
                    or not controllable(r) or self._inspection._poisoned
                    or self._inspection._marker_exists()):
                raise IRRejected()
            # DEV does not own PROD sessions. A separately configured,
            # read-only production interlock must also report idle.
            if self._luxonis_ir_interlock is not None:
                other=self._luxonis_ir_interlock()
                if other["coreConnection"]!="CONNECTED" or other["state"]!="NO_ACTIVE_SESSION":
                    raise IRRejected()
            return self._luxonis_ir.change(intent["instanceId"],intent["channel"],intent["enabled"])
        finally:
            self._lifecycle_lock.release()

    def session_report(self):
        return self._reader.session_report()

    def events_report(self, *, view, after, through):
        return self._reader.events_report(view=view, after=after, through=through)

    # Do not queue operational requests behind a long library/editor operation.
    # The bound applies only to admission, never to execution already admitted.
    def inspection_report(self):
        if not self._inspection_lock.acquire(timeout=EDITOR_LOCK_TIMEOUT):
            raise ReportUnavailable()
        try:
            return self._inspection.report()
        finally:
            self._inspection_lock.release()

    def start_inspection(self, **intent):
        if not self._inspection_lock.acquire(timeout=EDITOR_LOCK_TIMEOUT):
            raise InspectionRejected()
        try:
            return self._inspection.start(**intent)
        finally:
            self._inspection_lock.release()

    def close_inspection(self, **intent):
        if not self._inspection_lock.acquire(timeout=EDITOR_LOCK_TIMEOUT):
            raise InspectionRejected()
        try:
            return self._inspection.close(**intent)
        finally:
            self._inspection_lock.release()

    def shutdown_inspection(self):
        with self._inspection_lock:
            self._inspection.shutdown()

    def draft_editor(self, action, args):
        # Reject contention before dispatch; never queue a mutation for later
        # execution after its caller has already lost the response deadline.
        if not self._lifecycle_lock.acquire(timeout=EDITOR_LOCK_TIMEOUT):
            raise DraftConflict()
        try:
            return self._draft_editor.dispatch(action, args)
        finally:
            self._lifecycle_lock.release()
