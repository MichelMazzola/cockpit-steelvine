# Observed SteelVine USB protocol

This describes the implemented information queries, not a complete vendor specification. No configuration or write commands are implemented.

- USB VID/PID: 1a4a:1670, discovered via Linux sysfs and the SCSI generic device.
- MODE SENSE(6) CDB: `1a 00 3f 00 c0 00`. Both markers `<USBXIP>` and `<EUSBXIP>` must be present in the 192-byte response.
- A request of six 16-bit words is encoded into 32 READ(10) addresses. The code computes CRC-32/MPEG-2 over the indexed big-endian words and zero padding, then encodes request and CRC nibbles in the addresses.
- Each READ(10) requests a single 512-byte block using SG_IO with data-in direction. A MODE SENSE check precedes each read.
- The observed information request words are `a55a 0010 0000 0000 PAGE 0000`; the fetch words are `a55a 00ff 0000 0000 0000 0000`.
- The final responses from the request and fetch must agree byte-for-byte; otherwise the status is rejected.

| Page | Interpretation |
| --- | --- |
| 0 | Controller identifier (ATA word-swapped text), firmware code |
| 2 | Two 96-byte physical disk records, IDs, sector count, model and serial |
| 3 | VTAB: swapped 16-bit words within DWORDs, virtual capacity and two-member SAFE layout |
| 5 | Raw rebuild indicators and operation records; counters are not evidence that an operation is active |

Signatures and layout recognition are implemented in `src/steelvine_probe.py`. Byte-sum modulo 256 is reported as an observation only; it is not a verified page integrity check. The test fixture uses synthetic identifiers. Only the observed SAFE layout is interpreted, and no undocumented pages are probed.
