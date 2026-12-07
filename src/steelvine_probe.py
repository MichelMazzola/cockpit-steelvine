#!/usr/bin/env python3
"""SiI5744/SteelVine: experimental, read-only Linux USBXIP probe.
Version 3: JSON status for Cockpit; captured MODE SENSE and information pages 0, 2, 3, 5.
No arbitrary SCSI command input, no writes to the device.
"""
import argparse
import datetime
import json
import ctypes as C
import fcntl
import os
from pathlib import Path
import re
import stat
import struct
import sys

VID, PID = "1a4a", "1670"
MODE = bytes.fromhex("1a 00 3f 00 c0 00")
SIGNATURE = bytes.fromhex("d3 ba 00 00")
GET_DISKS = (0xa55a, 0x10, 0, 0, 2, 0)
FETCH = (0xa55a, 0xff, 0, 0, 0, 0)
PAGES = {p: (0xa55a, 0x10, 0, 0, p, 0) for p in (0, 2, 3, 5)}
PAGE_NAMES = {0: "Controleur", 2: "Disques physiques", 3: "Configuration RAID", 5: "Reconstruction / verification"}


def crc32_mpeg2(data):
    crc = 0xffffffff
    for byte in data:
        crc ^= byte << 24
        for _ in range(8):
            crc = ((crc << 1) ^ (0x04c11db7 if crc & 0x80000000 else 0)) & 0xffffffff
    return crc


def encode(words):
    payload = b"".join(struct.pack(">I", ((i + 1) << 16) | w)
                       for i, w in enumerate(words)) + bytes(256)
    crc = crc32_mpeg2(payload)
    return [(j + 1) * 16 + ((words[j // 4] >> (4 * (j % 4))) & 15)
            for j in range(24)] + [
        (0x119 + j) * 16 + ((crc >> (4 * j)) & 15)
        for j in range(7)] + [0x20 + (crc >> 28)]


def read_cdb(lba):
    return struct.pack(">BBIBHB", 0x28, 0, lba, 0, 1, 0)


ALLOWED_WORDS = (*PAGES.values(), FETCH)
ALLOWED_CDBS = frozenset(read_cdb(lba) for words in ALLOWED_WORDS for lba in encode(words))


class SGHeader(C.Structure):
    _fields_ = [
        ("interface_id", C.c_int), ("dxfer_direction", C.c_int),
        ("cmd_len", C.c_ubyte), ("mx_sb_len", C.c_ubyte),
        ("iovec_count", C.c_ushort), ("dxfer_len", C.c_uint),
        ("dxferp", C.c_void_p), ("cmdp", C.c_void_p), ("sbp", C.c_void_p),
        ("timeout", C.c_uint), ("flags", C.c_uint), ("pack_id", C.c_int),
        ("usr_ptr", C.c_void_p), ("status", C.c_ubyte),
        ("masked_status", C.c_ubyte), ("msg_status", C.c_ubyte),
        ("sb_len_wr", C.c_ubyte), ("host_status", C.c_ushort),
        ("driver_status", C.c_ushort), ("resid", C.c_int),
        ("duration", C.c_uint), ("info", C.c_uint),
    ]


class SCSI:
    def __init__(self, fd):
        self.fd = fd
        self.ioctl = C.CDLL(None, use_errno=True).ioctl
        self.ioctl.argtypes = (C.c_int, C.c_ulong, C.c_void_p)
        self.ioctl.restype = C.c_int

    def read(self, cdb, size):
        # Hard whitelist: no command accepting a data-out buffer.
        if not ((cdb == MODE and size == 192) or
                (size == 512 and cdb in ALLOWED_CDBS)):
            raise RuntimeError("Commande SCSI refusee")
        data, sense = C.create_string_buffer(size), C.create_string_buffer(64)
        cmd = C.create_string_buffer(cdb)
        h = SGHeader()
        h.interface_id, h.dxfer_direction = ord("S"), -3
        h.cmd_len, h.mx_sb_len, h.dxfer_len = len(cdb), 64, size
        h.dxferp, h.cmdp, h.sbp = C.addressof(data), C.addressof(cmd), C.addressof(sense)
        h.timeout = 10000
        if self.ioctl(self.fd, 0x2285, C.byref(h)) < 0:
            err = C.get_errno()
            raise OSError(err, f"SG_IO {cdb.hex()}: {os.strerror(err)}")
        if h.status or h.host_status or h.driver_status or h.info & 1:
            raise RuntimeError(f"SCSI {cdb.hex()}: status={h.status:#x} "
                               f"host={h.host_status:#x} driver={h.driver_status:#x} "
                               f"sense={sense.raw[:h.sb_len_wr].hex()}")
        if not 0 <= h.resid <= size:
            raise RuntimeError(f"Longueur SCSI incoherente: resid={h.resid}")
        result = data.raw[:size - h.resid]
        if len(result) != size:
            raise RuntimeError(f"Reponse SCSI courte: {len(result)}/{size}")
        return result

    def mode(self):
        data = self.read(MODE, 192)
        if b"<USBXIP>" not in data or b"<EUSBXIP>" not in data:
            raise RuntimeError("Marqueurs USBXIP/EUSBXIP absents: arret, aucun READ(10) supplementaire.")
        return data

    def exchange(self, words):
        if words not in ALLOWED_WORDS:
            raise RuntimeError("Page non autorisee")
        for lba in encode(words):
            self.mode()
            result = self.read(read_cdb(lba), 512)
        return result


def locate():
    found = []
    for entry in sorted(Path("/sys/class/scsi_generic").glob("sg[0-9]*")):
        if not re.fullmatch(r"sg\d+", entry.name):
            continue
        scsi = (entry / "device").resolve(strict=True)
        for node in (scsi, *scsi.parents):
            if (node / "idVendor").is_file() and (node / "idProduct").is_file():
                if ((node / "idVendor").read_text().strip().lower(),
                    (node / "idProduct").read_text().strip().lower()) == (VID, PID):
                    found.append((entry, scsi, node))
                break
    if len(found) != 1:
        raise RuntimeError(f"{len(found)} peripherique(s) SCSI {VID}:{PID}; exactement un requis.")
    return found[0]


def check_not_in_use(scsi):
    blocks = list((scsi / "block").glob("*"))
    if len(blocks) != 1:
        raise RuntimeError("Impossible d'identifier un unique disque bloc: arret.")
    block = blocks[0]
    devices = [block] + [p for p in block.iterdir() if (p / "partition").is_file()]
    ids = {(p / "dev").read_text().strip() for p in devices}
    for p in devices:
        if any((p / "holders").glob("*")):
            raise RuntimeError(f"{p.name} utilise par un volume mappe: arret.")
    for line in Path("/proc/self/mountinfo").read_text().splitlines():
        if line.split()[2] in ids:
            raise RuntimeError(f"{block.name} monte: demonter avant ce test.")
    for line in Path("/proc/swaps").read_text().splitlines()[1:]:
        swap = line.split()[0]
        try:
            st = os.stat(swap)
        except OSError:
            continue
        if stat.S_ISBLK(st.st_mode) and f"{os.major(st.st_rdev)}:{os.minor(st.st_rdev)}" in ids:
            raise RuntimeError("Disque utilise comme swap: arret.")
    return block.name


def ata_string(data):
    swapped = bytes(data[i ^ 1] for i in range(len(data)))
    return swapped.decode("ascii", errors="replace").strip(" \x00")


def disk_info(data):
    if len(data) != 512 or data[:4] != SIGNATURE:
        raise RuntimeError("Signature page 2 inconnue, pas de decodage.")
    for slot in range(2):
        start = 4 + slot * 96
        idx, sectors = struct.unpack_from("<II", data, start)
        model = ata_string(data[start + 12:start + 52])
        serial = ata_string(data[start + 52:start + 72])
        print(f"Disque {slot}: id={idx}, secteurs={sectors}, "
              f"capacite={sectors * 512 / 1e9:.3f} Go")
        print(f"  Modele : {model!r}\n  Serie  : {serial!r}")


def validate_page(page, data):
    if len(data) != 512:
        raise RuntimeError("Longueur de page incorrecte.")
    # VTAB page uses a different ordering of 16-bit words.
    if page == 3:
        if data[4:6] != b"\xd3\xba":
            raise RuntimeError("Signature VTAB inconnue.")
    elif data[:4] != SIGNATURE:
        raise RuntimeError(f"Signature page {page} inconnue.")
    if page == 0 and data[4:6] != b"\xd3\xba":
        raise RuntimeError("Signature firmware inconnue.")


def controller_info(data):
    validate_page(0, data)
    version = struct.unpack_from("<H", data, 10)[0]
    serial = ata_string(data[52:60])
    print(f"Firmware (code decimal): {version}")
    if version == 11576:
        print("Firmware : 1.1576")
    print(f"Identifiant controleur : {serial!r}")


def vtab_info(data):
    validate_page(3, data)
    # The Windows VTAB code swaps the two little-endian words of every DWORD.
    words = [(v >> 16) | ((v & 0xffff) << 16)
             for v in struct.unpack("<128I", data)]
    # Decode ONLY the single-volume, single-slice, two-member layout
    # observed in this capture. Never infer health from unrecognised layouts.
    header = words[3]
    slice_flags = words[6]
    if ((header >> 8) & 0xf) != 1 or (header & 255) != 11 or words[14] != 0:
        print("VTAB : disposition non reconnue; interpretation suspendue.")
        return
    if slice_flags & 3 or not slice_flags & 4:
        print("VTAB : disposition non SAFE; interpretation suspendue.")
        return
    members = (words[9], words[12])
    if sorted(v & 7 for v in members) != [0, 1]:
        print("VTAB : membres inattendus; interpretation suspendue.")
        return
    sectors = (words[4] << 32) | words[5]
    print("Mode configure : SAFE (RAID 1 / miroir)")
    print(f"Volume virtuel {(header >> 12) & 15}: {sectors} secteurs ({sectors * 512 / 1e9:.3f} Go)")
    for member in members:
        print(f"Membre {member & 7} (VTAB) : {'en ligne' if member & 8 else 'hors ligne'}")
    print("Configuration VTAB : " + ("deux membres en ligne" if all(v & 8 for v in members)
                                         else "au moins un membre hors ligne"))
    print("Attention : la VTAB seule ne prouve pas la synchronisation ni la sante des disques.")


def progress_info(data):
    validate_page(5, data)
    need = struct.unpack_from("<2H", data, 0xa0)
    for i, v in enumerate(need):
        print(f"Disque {i} : indicateur Need Rebuild = {v}")
    for slot in range(3):
        base = 4 + slot * 0x34
        record = data[base:base + 0x34]
        if not any(record):
            continue
        target, dest, source, operation, cause = struct.unpack_from("<5H", record)
        flags = record[0x0c:0x14]
        done, total = struct.unpack_from("<QQ", record, 0x24)
        print(f"Entree {slot}: volume={target}, destination={dest}, source={source}, type={operation}, cause={cause}")
        print(f"  Indicateurs (rebuild done/suspended/canceled, verify done/suspended/canceled, error ID/status): {flags.hex(' ')}")
        print(f"  Secteurs traites : {done}/{total}")
        if total and done <= total:
            print(f"  Compteur progression : {100 * done / total:.2f}% (activite non deduite)")
    if not any(data[4:0xa0]):
        print("Aucun enregistrement de progression renseigne.")
    print("La page 5 ne constitue pas un test d'integrite complet.")


def decode_page(page, data):
    validate_page(page, data)
    {0: controller_info, 2: disk_info, 3: vtab_info, 5: progress_info}[page](data)


def structured_status(pages, device=None):
    """Decode the four validated pages; never claim full integrity."""
    for page in PAGES:
        validate_page(page, pages[page])
    controller = pages[0]
    version = struct.unpack_from("<H", controller, 10)[0]
    disks = []
    for slot in range(2):
        start = 4 + slot * 96
        idx, sectors = struct.unpack_from("<II", pages[2], start)
        model = ata_string(pages[2][start + 12:start + 52])
        serial = ata_string(pages[2][start + 52:start + 72])
        disks.append({
            "slot": slot, "id": idx, "model": model, "serial": serial,
            "sectors": sectors, "capacity_bytes": sectors * 512,
            "identified": bool(model and serial and sectors and idx == slot),
            "online": None,
        })
    words = [(v >> 16) | ((v & 0xffff) << 16)
             for v in struct.unpack("<128I", pages[3])]
    header, slice_flags = words[3], words[6]
    members = (words[9], words[12])
    recognized = (((header >> 8) & 15) == 1 and (header & 255) == 11
                  and words[14] == 0 and not (slice_flags & 3)
                  and bool(slice_flags & 4)
                  and sorted(v & 7 for v in members) == [0, 1])
    sectors = ((words[4] << 32) | words[5]) if recognized else None
    if recognized:
        for member in members:
            disks[member & 7]["online"] = bool(member & 8)
    need = struct.unpack_from("<2H", pages[5], 0xa0)
    for disk, flag in zip(disks, need):
        disk["need_rebuild_raw"] = flag
    records = []
    for slot in range(3):
        base = 4 + slot * 0x34
        record = pages[5][base:base+0x34]
        if not any(record):
            continue
        target, dest, source, operation, cause = struct.unpack_from("<5H", record)
        done, total = struct.unpack_from("<QQ", record, 0x24)
        records.append({
            "slot": slot, "target": target, "destination": dest,
            "source": source, "operation_raw": operation, "cause_raw": cause,
            "flags_hex": record[0x0c:0x14].hex(),
            "sectors_done": done, "sectors_total": total,
            "counter_percent": round(100 * done / total, 2) if total and done <= total else None,
        })
    if not recognized or not all(d["identified"] for d in disks):
        state = "unknown"
    elif not all(d["online"] for d in disks):
        state = "member_offline"
    elif any(need):
        state = "rebuild_flag_reported"
    elif records:
        state = "progress_records_present"
    else:
        state = "both_online_no_rebuild_flag"
    return {
        "schema_version": 1,
        "timestamp": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "device": device,
        "controller": {"usb_id": VID + ":" + PID,
                       "identifier": ata_string(controller[52:60]),
                       "firmware_code": version,
                       "firmware": "1.1576" if version == 11576 else None},
        "raid": {"mode": "SAFE" if recognized else None,
                 "level": 1 if recognized else None,
                 "capacity_bytes": sectors * 512 if sectors is not None else None,
                 "state": state, "progress_records": records,
                 "integrity_verified": False},
        "disks": disks,
        "page_checks": {str(page): {"matching_responses": True,
                                    "byte_sum_mod256": sum(pages[page]) & 255}
                        for page in PAGES},
        "limitations": ["offline_probe_only", "not_smart", "not_integrity_test",
                        "progress_records_do_not_prove_active_operation"],
    }


def dump(data):
    for offset in range(0, len(data), 16):
        print(f"{offset:03x}: {data[offset:offset+16].hex(' ')}")


def self_test():
    assert crc32_mpeg2(b"123456789") == 0x0376e6e7
    assert encode(GET_DISKS)[24:] == [0x1194, 0x11a1, 0x11ba, 0x11c6,
                                        0x11de, 0x11e4, 0x11ff, 0x21]
    assert read_cdb(0x1a).hex() == "28000000001a00000100"
    assert C.sizeof(SGHeader) == (88 if C.sizeof(C.c_void_p) == 8 else 64)
    assert ata_string(b"DW") == "WD"
    # Anonymized test fixture based on the four observed pages.
    pages = {i: bytearray(512) for i in PAGES}
    pages[0][:16] = bytes.fromhex("d3 ba 00 00 d3 ba fe 00 01 00 38 2d 01 00 01 00")
    pages[0][52:60] = bytes.fromhex("65 44 6f 6d 41 52 44 49")
    pages[2][:4] = SIGNATURE
    for slot, serial in enumerate(("TEST-DISK-0001", "TEST-DISK-0002")):
        start = 4 + slot * 96
        struct.pack_into("<II", pages[2], start, slot, 1953525168)
        for off, value, length in ((12, "WDC WD10EADS-00P8B0", 40), (52, serial, 20)):
            raw = value.ljust(length).encode("ascii")
            pages[2][start+off:start+off+length] = bytes(raw[i ^ 1] for i in range(length))
    pages[3][:64] = bytes.fromhex(
        "00 01 01 00 d3 ba 53 00 00 00 00 00 00 00 0b 01 "
        "00 00 00 00 70 74 b0 6d 00 00 04 00 00 00 00 00 "
        "70 74 b0 6d 00 00 08 00 00 00 00 00 00 00 00 00 "
        "00 00 09 00 00 00 00 00 00 00 00 00 00 00 00 00")
    pages[5][:4] = SIGNATURE
    result = structured_status(pages)
    assert result["controller"]["identifier"] == "DemoRAID"
    assert result["controller"]["firmware"] == "1.1576"
    assert result["raid"]["state"] == "both_online_no_rebuild_flag"
    assert result["raid"]["capacity_bytes"] == 1000204886016
    assert result["raid"]["integrity_verified"] is False
    assert result["disks"][0]["serial"] == "TEST-DISK-0001"
    assert result["disks"][1]["serial"] == "TEST-DISK-0002"
    assert json.loads(json.dumps(result)) == result
    pages[3][50] = 1
    assert structured_status(pages)["raid"]["state"] == "member_offline"
    pages[3][50] = 9
    pages[5][0xa0] = 1
    assert structured_status(pages)["raid"]["state"] == "rebuild_flag_reported"
    pages[5][0xa0] = 0
    struct.pack_into("<QQ", pages[5], 4+0x24, 25, 100)
    result = structured_status(pages)
    assert result["raid"]["state"] == "progress_records_present"
    assert result["raid"]["progress_records"][0]["counter_percent"] == 25
    pages[3][50] = 7
    assert structured_status(pages)["raid"]["state"] == "unknown"
    pages[5][0] = 0
    try:
        structured_status(pages)
    except RuntimeError:
        pass
    else:
        raise AssertionError("Signature invalide acceptee")
    print("Autotest CRC, CDB, ABI, chaines ATA et JSON : OK")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--self-test", action="store_true", help="test hors ligne")
    action.add_argument("--probe", action="store_true", help="MODE SENSE uniquement")
    action.add_argument("--page", type=int, choices=list(PAGES), help="page de consultation")
    action.add_argument("--status", action="store_true", help="lire les pages 0, 2, 3, 5")
    action.add_argument("--json", action="store_true", help="etat JSON, disque non monte")
    args = parser.parse_args()
    if args.self_test:
        self_test()
        return
    entry, scsi, usb = locate()
    dev = Path("/dev") / entry.name
    pages = list(PAGES) if (args.status or args.json) else ([] if args.page is None else [args.page])
    block = check_not_in_use(scsi) if pages else None
    if not args.json:
        print(f"Controleur {VID}:{PID}, {dev}, USB {usb.name}", flush=True)
    if block and not args.json:
        print(f"Disque /dev/{block} non monte dans cette session", flush=True)
    expected = (entry / "dev").read_text().strip()
    fd = os.open(dev, os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW)
    try:
        st = os.fstat(fd)
        if not stat.S_ISCHR(st.st_mode) or expected != f"{os.major(st.st_rdev)}:{os.minor(st.st_rdev)}":
            raise RuntimeError("Identite du fichier de peripherique modifiee.")
        if locate() != (entry, scsi, usb):
            raise RuntimeError("Identite USB modifiee.")
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        s = SCSI(fd)
        mode = s.mode()
        if not args.json:
            print("MODE SENSE : USBXIP + EUSBXIP reconnus")
            dump(mode)
        results = {}
        for page in pages:
            check_not_in_use(scsi)
            if not args.json:
                print(f"\nLecture page {page} - {PAGE_NAMES[page]} (32 + 32 READ(10))...", flush=True)
            first = s.exchange(PAGES[page])
            second = s.exchange(FETCH)
            if not args.json:
                print(f"Reponse page {page} (512 octets):")
                dump(second)
            if first != second:
                if not args.json:
                    print("Premiere reponse differente:")
                    dump(first)
                raise RuntimeError("Reponses differentes: pas de decodage.")
            validate_page(page, second)
            results[page] = second
            if not args.json:
                decode_page(page, second)
                print(f"Page {page}: deux reponses identiques.")
                print(f"Somme des octets modulo 256 (indicative): {sum(second) & 255:#04x}")
        if args.json:
            print(json.dumps(structured_status(results, {"sg": str(dev), "block": "/dev/" + block, "usb_path": usb.name}), indent=2))
    finally:
        os.close(fd)


if __name__ == "__main__":
    try:
        main()
    except (OSError, RuntimeError) as exc:
        print(f"ARRET : {exc}", file=sys.stderr)
        sys.exit(1)
