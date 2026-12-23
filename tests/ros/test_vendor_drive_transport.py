"""Opt-in regression of stock ROS service transport, strictly isolated from hardware."""
import os
import threading
import time
import unittest
from unittest.mock import patch

from vision_station.servo_input import DevServoPublisher


@unittest.skipUnless(os.environ.get('ROS_DOMAIN_ID') == '219' and
                     os.environ.get('ROS_LOCALHOST_ONLY') == '1',
                     'requires explicitly isolated local ROS domain 219')
class VendorDriveTransportTest(unittest.TestCase):
    def test_private_context_and_unique_vendor_services(self):
        import rclpy
        from rclpy.context import Context
        from rclpy.executors import SingleThreadedExecutor
        from rclpy.signals import SignalHandlerOptions
        from std_srvs.srv import Empty, SetBool

        context = Context()
        rclpy.init(context=context, domain_id=219, signal_handler_options=SignalHandlerOptions.NO)
        self.addCleanup(context.try_shutdown)
        self.assertEqual(context.get_domain_id(), 219)
        client = rclpy.create_node('vision_audit_transport_only', context=context)
        self.addCleanup(client.destroy_node)
        # Never instantiate the production publisher or import the hardware SDK.
        time.sleep(0.5)
        self.assertEqual(client.get_node_names_and_namespaces(), [(client.get_name(), '/')])
        server = rclpy.create_node('agx_arm_ctrl_single_node', namespace='/nero_guarded', context=context)
        self.addCleanup(server.destroy_node)
        trace = []
        delays = {}
        def boolean(name):
            def respond(request, response):
                trace.append((name, request.data))
                time.sleep(delays.get(name, 0.0))
                response.success = True
                return response
            return respond
        def stop(request, response):
            trace.append(('emergency_stop', None))
            return response
        server.create_service(SetBool, 'control_enable', boolean('control_enable'))
        server.create_service(SetBool, 'enable_agx_arm', boolean('enable_agx_arm'))
        server.create_service(Empty, 'emergency_stop', stop)
        adapter = DevServoPublisher.__new__(DevServoPublisher)
        adapter.context, adapter.node = context, client
        adapter.drive_clients = {name: client.create_client(kind, '/nero_guarded/' + name)
                                 for name, kind in (('control_enable', SetBool),
                                                    ('enable_agx_arm', SetBool),
                                                    ('emergency_stop', Empty))}
        executor = SingleThreadedExecutor(context=context)
        executor.add_node(server)
        thread = threading.Thread(target=executor.spin, daemon=True)
        thread.start()
        def stop_executor():
            executor.shutdown()
            thread.join(timeout=3)
        self.addCleanup(stop_executor)
        def wait_until(predicate):
            deadline = time.monotonic() + 8
            while time.monotonic() < deadline:
                if predicate():
                    return True
                time.sleep(0.1)
            return False
        self.assertTrue(wait_until(adapter.drive_owner))
        self.assertTrue(adapter.invoke_drive('control_enable', SetBool.Request(data=False)).success)
        self.assertIsInstance(adapter.invoke_drive('emergency_stop', Empty.Request()), Empty.Response)
        self.assertTrue(adapter.invoke_drive('enable_agx_arm', SetBool.Request(data=False)).success)
        self.assertEqual(trace, [('control_enable', False), ('emergency_stop', None), ('enable_agx_arm', False)])
        # Only the isolated fake server receives this ENABLE. Its response is
        # slower than the previous two-second client deadline.
        delays['enable_agx_arm'] = 2.5
        started = time.monotonic()
        self.assertTrue(adapter.invoke_drive('enable_agx_arm', SetBool.Request(data=True)).success)
        self.assertGreaterEqual(time.monotonic() - started, 2.5)
        self.assertEqual(trace[-1], ('enable_agx_arm', True))
        # Exercise the timeout path quickly without waiting 45 s. A timeout
        # is reported as unknown, never as cancellation or an automatic retry.
        delays['enable_agx_arm'] = 0.5
        with patch('vision_station.servo_input.VENDOR_ENABLE_RESPONSE_TIMEOUT', 0.1):
            with self.assertRaisesRegex(RuntimeError, 'outcome unknown'):
                adapter.invoke_drive('enable_agx_arm', SetBool.Request(data=True))
        time.sleep(0.7)
        self.assertEqual(trace.count(('enable_agx_arm', True)), 2)
        duplicate = rclpy.create_node('duplicate_test_service', namespace='/nero_guarded', context=context)
        self.addCleanup(duplicate.destroy_node)
        duplicate.create_service(SetBool, 'control_enable', boolean('unexpected'))
        self.assertTrue(wait_until(lambda: not adapter.drive_owner()))
        with self.assertRaises(RuntimeError):
            adapter.invoke_drive('control_enable', SetBool.Request(data=False))
        self.assertEqual(len(trace), 5)
