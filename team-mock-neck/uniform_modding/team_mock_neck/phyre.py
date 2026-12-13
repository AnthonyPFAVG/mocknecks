#!/usr/bin/env python3
"""Inspect SMB4 raw-deflate Phyre containers without modifying the game.

This stdlib-only inspector inflates `.mt`/`.mt.stream` files and reads the
verified RYHP header, self-describing class namespace, and 40-byte SMB4
instance-list records when their class descriptor and aggregate sizes validate.
Array/pointer/user-fixup resolution remains open. Optional decoded output is
for a private analysis copy.
"""

from __future__ import annotations

import pathlib
import struct
import zlib

MAX_DECODED_SIZE = 1024 * 1024 * 1024


class FormatError(ValueError):
    pass


def inflate_if_needed(data: bytes) -> tuple[bytes, str]:
    if data[:4] == b"RYHP":
        return data, "raw RYHP"
    inflater = zlib.decompressobj(-zlib.MAX_WBITS)
    decoded = inflater.decompress(data, MAX_DECODED_SIZE + 1)
    if len(decoded) > MAX_DECODED_SIZE or inflater.unconsumed_tail:
        raise FormatError(f"decoded asset exceeds {MAX_DECODED_SIZE} byte safety limit")
    decoded += inflater.flush()
    if len(decoded) > MAX_DECODED_SIZE:
        raise FormatError(f"decoded asset exceeds {MAX_DECODED_SIZE} byte safety limit")
    if decoded[:4] != b"RYHP":
        raise FormatError("input is neither an RYHP object nor a raw-deflate RYHP stream")
    return decoded, "raw deflate"


def u32(data: bytes, offset: int) -> int:
    if offset < 0 or offset + 4 > len(data):
        raise FormatError(f"u32 at 0x{offset:x} exceeds file bounds")
    return struct.unpack_from("<I", data, offset)[0]


def cstring(data: bytes, offset: int, limit: int | None = None) -> str:
    end_limit = len(data) if limit is None else min(len(data), offset + limit)
    if offset < 0 or offset >= end_limit:
        return ""
    end = data.find(b"\0", offset, end_limit)
    if end < 0:
        end = end_limit
    return data[offset:end].decode("utf-8", errors="replace")


def parse(data: bytes, source: pathlib.Path, compression: str) -> dict:
    if len(data) < 0x50 or data[:4] != b"RYHP":
        raise FormatError("expected a little-endian Phyre RYHP object")

    header_size = u32(data, 0x04)
    namespace_size = u32(data, 0x08)
    platform = data[0x0C:0x10].replace(b"\0", b"").decode("ascii", errors="replace")
    instance_count = u32(data, 0x10)
    array_fixup_size = u32(data, 0x14)
    array_fixup_count = u32(data, 0x18)
    pointer_fixup_size = u32(data, 0x1C)
    pointer_fixup_count = u32(data, 0x20)
    pointer_array_fixup_size = u32(data, 0x24)
    pointer_array_fixup_count = u32(data, 0x28)
    pointers_in_arrays_count = u32(data, 0x2C)
    user_fixup_count = u32(data, 0x30)
    user_fixup_data_size = u32(data, 0x34)
    total_data_size = u32(data, 0x38)

    if header_size not in (0x50, 0x58):
        raise FormatError(f"unexpected Phyre header size 0x{header_size:x}")
    ns_start = header_size
    ns_end = ns_start + namespace_size
    if ns_end > len(data) or namespace_size < 0x20:
        raise FormatError("namespace size is invalid or extends past end of file")

    type_count = u32(data, ns_start + 0x08)
    class_count = u32(data, ns_start + 0x0C)
    member_count = u32(data, ns_start + 0x10)
    string_table_size = u32(data, ns_start + 0x14)
    default_buffer_count = u32(data, ns_start + 0x18)
    default_buffer_size = u32(data, ns_start + 0x1C)
    type_start = ns_start + 0x20
    class_start = type_start + type_count * 4
    member_start = class_start + class_count * 36
    string_start = ns_end - string_table_size - default_buffer_count * default_buffer_size
    if member_start + member_count * 24 > string_start or string_start < member_start:
        raise FormatError("namespace tables overlap or exceed namespace bounds")

    classes = []
    member_cursor = 0
    for index in range(class_count):
        offset = class_start + index * 36
        base_id = u32(data, offset)
        size_align = u32(data, offset + 4)
        name_offset = u32(data, offset + 8)
        own_member_count = u32(data, offset + 12)
        members = []
        for n in range(own_member_count):
            mo = member_start + (member_cursor + n) * 24
            members.append({
                "name": cstring(data, string_start + u32(data, mo)),
                "type_id": u32(data, mo + 4),
                "offset": u32(data, mo + 8),
                "size": u32(data, mo + 12),
                "flags": u32(data, mo + 16),
            })
        member_cursor += own_member_count
        classes.append({
            "id": index + 1,
            "name": cstring(data, string_start + name_offset),
            "base_class_id": base_id,
            "size_and_alignment": size_align,
            "members": members,
        })
    if member_cursor > member_count:
        raise FormatError("class member descriptors exceed namespace member count")

    # SMB4's 0x58-byte Phyre header declares the byte lengths of each
    # post-object fixup section. User fixups are 12-byte records in this
    # build. Keep this as a boundary calculation; record encodings are not
    # yet decoded.
    records_start = ns_end
    data_start = records_start + instance_count * 40
    array_fixup_start = data_start + total_data_size
    pointer_fixup_start = array_fixup_start + array_fixup_size
    pointer_array_fixup_start = pointer_fixup_start + pointer_fixup_size
    user_fixup_start = pointer_array_fixup_start + pointer_array_fixup_size
    user_fixup_data_start = user_fixup_start + user_fixup_count * 12
    declared_end = user_fixup_data_start + user_fixup_data_size
    if header_size == 0x58 and declared_end > len(data):
        raise FormatError("declared Phyre sections extend past available bytes")

    # SMB4's namespace declares PInstanceListHeader as ten u32 fields (40 B).
    # Resolve these records only when that descriptor and byte totals agree.
    instance_header = next((c for c in classes if c["name"] == "PInstanceListHeader"), None)
    instances = []
    if header_size == 0x58 and instance_header and instance_header["size_and_alignment"] & 0xFFFF == 40:
        fields = {m["name"]: m["offset"] for m in instance_header["members"]}
        expected = {
            "m_classID": 0, "m_count": 4, "m_size": 8, "m_objectsSize": 12,
            "m_arraysSize": 16, "m_pointersInArraysCount": 20,
            "m_arrayFixupCount": 24, "m_pointerFixupCount": 28,
            "m_pointerArrayFixupCount": 32, "m_dynamicOverAllocKey": 36,
        }
        if fields == expected:
            if data_start > len(data):
                raise FormatError("instance-list records exceed file bounds")
            data_cursor = data_start
            for index in range(instance_count):
                offset = records_start + index * 40
                values = struct.unpack_from("<10I", data, offset)
                (class_id, count, size, objects_size, arrays_size, pointers_in_arrays,
                 array_fixups, pointer_fixups, pointer_array_fixups, dynamic_key) = values
                if class_id == 0 or class_id > len(classes) or objects_size + arrays_size != size:
                    raise FormatError(f"invalid SMB4 instance-list record {index}")
                instances.append({
                    "class_id": class_id,
                    "class": classes[class_id - 1]["name"],
                    "count": count,
                    "size": size,
                    "objects_size": objects_size,
                    "arrays_size": arrays_size,
                    "pointers_in_arrays_count": pointers_in_arrays,
                    "array_fixup_count": array_fixups,
                    "pointer_fixup_count": pointer_fixups,
                    "pointer_array_fixup_count": pointer_array_fixups,
                    "dynamic_overalloc_key": dynamic_key,
                    "objects_offset": data_cursor,
                    "arrays_offset": data_cursor + objects_size,
                })
                data_cursor += size
            if data_cursor - data_start != total_data_size:
                raise FormatError("SMB4 instance-list sizes do not match declared data size")

    return {
        "source": str(source),
        "compression": compression,
        "compressed_bytes": source.stat().st_size,
        "decoded_bytes": len(data),
        "sha256_decoded": __import__("hashlib").sha256(data).hexdigest(),
        "header": {
            "magic": "RYHP",
            "size": header_size,
            "platform": platform,
            "namespace_size": namespace_size,
            "instance_count": instance_count,
            "total_data_size": total_data_size,
            "array_fixup_size": array_fixup_size,
            "array_fixup_count": array_fixup_count,
            "pointer_fixup_size": pointer_fixup_size,
            "pointer_fixup_count": pointer_fixup_count,
            "pointer_array_fixup_size": pointer_array_fixup_size,
            "pointer_array_fixup_count": pointer_array_fixup_count,
            "pointers_in_arrays_count": pointers_in_arrays_count,
            "user_fixup_count": user_fixup_count,
            "user_fixup_data_size": user_fixup_data_size,
            "section_offsets": {
                "instance_data": data_start,
                "array_fixups": array_fixup_start,
                "pointer_fixups": pointer_fixup_start,
                "pointer_array_fixups": pointer_array_fixup_start,
                "user_fixups": user_fixup_start,
                "user_fixup_data": user_fixup_data_start,
                "declared_end": declared_end,
            },
            "tables": "section boundaries resolved; fixup record encodings are not decoded",
            "instance_descriptor_status": "resolved and size-checked" if instances else "not resolved",
        },
        "instances": instances,
        "classes": classes,
    }


def parse_clusters(data: bytes, source: pathlib.Path, compression: str) -> list[dict]:
    """Find and validate concatenated RYHP clusters in one decoded asset."""
    candidates = []
    cursor = 0
    while True:
        offset = data.find(b"RYHP", cursor)
        if offset < 0:
            break
        cursor = offset + 1
        try:
            parse(data[offset:], source, compression)
        except FormatError:
            continue
        candidates.append(offset)

    clusters = []
    for index, offset in enumerate(candidates):
        end = candidates[index + 1] if index + 1 < len(candidates) else len(data)
        report = parse(data[offset:end], source, compression)
        report.pop("source", None)
        report.pop("compression", None)
        report.pop("compressed_bytes", None)
        report.pop("decoded_bytes", None)
        report.pop("sha256_decoded", None)
        report["offset"] = offset
        report["span_bytes"] = end - offset
        declared_end = report["header"]["section_offsets"]["declared_end"]
        report["declared_cluster_bytes"] = declared_end
        report["trailing_bytes_after_declared_sections"] = max(0, end - declared_end)
        report["class_count"] = len(report["classes"])
        report["namespace_classes"] = [item["name"] for item in report["classes"]]
        report.pop("classes", None)
        clusters.append(report)
    return clusters
