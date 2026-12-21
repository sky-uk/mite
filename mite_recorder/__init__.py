"""Keeps the test data that data creation journeys create, in msgpack files
for datapools to read in later tests. See docs/plugins/recorder.md."""

from .recorder import Recorder

__all__ = ["Recorder"]
