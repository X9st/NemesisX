"""Bindings to the gRPC ``RunnerControlService`` generated from protobuf contracts.

The modules under ``app/gen`` are produced by ``buf generate`` from
``proto/runner/v1/runner.proto`` and are owned by the contract pipeline. This
module only reads the generated service descriptor so the rest of the control
plane (and its tests) can pin the canonical service name and RPC list without
hard-coding strings.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Final, Protocol, cast

from app.gen.runner.v1 import runner_pb2, runner_pb2_grpc

__all__ = [
    "RUNNER_RPC_NAMES",
    "RUNNER_SERVICE_FULL_NAME",
    "RUNNER_SERVICE_NAME",
    "runner_pb2",
    "runner_pb2_grpc",
]

RUNNER_SERVICE_NAME: Final[str] = "RunnerControlService"


class _MethodDescriptor(Protocol):
    """Minimal view of a protobuf method descriptor."""

    @property
    def name(self) -> str: ...


class _ServiceDescriptor(Protocol):
    """Minimal view of a protobuf service descriptor."""

    @property
    def full_name(self) -> str: ...

    @property
    def methods(self) -> Sequence[_MethodDescriptor]: ...


def _service_descriptor() -> _ServiceDescriptor:
    """Return the protobuf descriptor for the runner control service."""
    services = runner_pb2.DESCRIPTOR.services_by_name
    return cast(_ServiceDescriptor, services[RUNNER_SERVICE_NAME])


RUNNER_SERVICE_FULL_NAME: Final[str] = _service_descriptor().full_name
RUNNER_RPC_NAMES: Final[tuple[str, ...]] = tuple(
    method.name for method in _service_descriptor().methods
)
