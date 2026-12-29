"""Another analyzer than the one expected, opened by the real transport over a stand-in for the USB library: what is
written to it, and that the error says exactly that."""
import sys
from types import SimpleNamespace

import pytest

from qa403 import QA403
from qa403 import protocol as P
from qa403.errors import OtherUnit
from qa403.transport import UsbTransport


class Unit:
    """An analyzer on USB with this serial, which keeps what is written to it."""

    def __init__(self, serial):
        self.serial, self.written, self.closed = serial, [], False

    def bulkWrite(self, ep, data, timeout):
        self.written.append((ep, bytes(data)))
        return len(data)

    def bulkRead(self, ep, size, timeout):
        raise USB.USBErrorTimeout

    getConfiguration = lambda self: 1                      # noqa: E731
    claimInterface = releaseInterface = lambda self, n: None     # noqa: E731
    getManufacturer = getProduct = lambda self: "stand-in"  # noqa: E731
    getSerialNumber = lambda self: self.serial             # noqa: E731

    def close(self):
        self.closed = True


class USBError(Exception):
    pass


USB = SimpleNamespace(USBError=USBError, **{n: type(n, (USBError,), {}) for n in (
    "USBErrorTimeout", "USBErrorAccess", "USBErrorBusy", "USBErrorNoDevice", "USBErrorNotFound")})


@pytest.mark.parametrize("serial", ["ANOTHER", ""])
def test_another_unit_gets_the_stop_command_only_and_the_error_says_so(serial, monkeypatch):
    unit = Unit(serial)
    context = SimpleNamespace(open=lambda: None, close=lambda: None, openByVendorIDAndProductID=lambda vid, pid: unit)
    monkeypatch.setitem(sys.modules, "usb1", SimpleNamespace(USBContext=lambda: context, **vars(USB)))
    with pytest.raises(OtherUnit) as e:
        QA403(UsbTransport()).connect(expect_serial="EXPECTED")
    assert unit.written == [(P.EP_REG_OUT, P.pack_write(P.REG_STREAM, P.STREAM_STOP))] and unit.closed
    assert str(e.value) == ("The analyzer opened is another one, or one whose serial can't be read. Only the stop command, "
                            "which is sent whenever an analyzer is opened, was written to it.")
