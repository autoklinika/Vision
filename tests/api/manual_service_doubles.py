"""ROS message shapes for API tests running without a ROS installation."""
import sys
import types
from unittest.mock import patch


class Request:
    def __init__(self, data=None):
        self.data = data


services = types.ModuleType("std_srvs.srv")
services.Empty = types.SimpleNamespace(Request=Request, Response=types.SimpleNamespace)
services.SetBool = types.SimpleNamespace(Request=Request, Response=types.SimpleNamespace)
package = types.ModuleType("std_srvs")
package.srv = services


def isolated_services():
    return patch.dict(sys.modules, {"std_srvs": package, "std_srvs.srv": services})
