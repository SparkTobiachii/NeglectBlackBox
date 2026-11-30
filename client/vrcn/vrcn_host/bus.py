"""vrcn_host.bus - the one `Bus` instance type of the program; defined in the frozen contract, re-exported here for the host's own imports."""

from vrcn_host.contracts import BUS_SIGNALS, Bus

__all__ = ["BUS_SIGNALS", "Bus"]
