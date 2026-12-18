"""Generated protobuf / gRPC stubs for the control plane.

Everything under this package is produced by ``buf generate`` from
``proto/`` and must not be edited by hand. Re-run ``buf generate`` from the
``proto/`` directory after changing any ``.proto`` file.

The Python protoc plugin emits imports rooted at the proto module root
(``from runner.v1 import runner_pb2``), so the directory holding the
generated packages is added to ``sys.path`` once when this package is
imported. Consumers simply use::

    from app.gen.runner.v1 import runner_pb2, runner_pb2_grpc
"""

from __future__ import annotations

import sys
from pathlib import Path

_GEN_ROOT = str(Path(__file__).resolve().parent)
if _GEN_ROOT not in sys.path:
    sys.path.insert(0, _GEN_ROOT)

__all__ = ["runner"]
