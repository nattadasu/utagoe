"""QQ Music QRC decryption (pure Python, stdlib only).

QQ distributes QRC in three wrappings around the same core payload
(triple-DES-encrypted zlib-compressed XML carrying ``LyricContent``):

- API hex strings: even-length hex encoding the encrypted payload.
- PC local ``.qrc`` files: an ``[offset:N]`` header line followed by the
  raw encrypted payload.
- PC cache ``.qm.qrc`` files: the whole file (header included) XOR-masked
  with the QMC dynamic mask.

The cipher is 3DES-EDE with fixed keys (decrypt ``K1``, encrypt ``K2``,
decrypt ``K3``), implemented here at the bit level. The flow mirrors
``qrcDecrypt``/``LRC-GET``/``QQMusicDecoder`` ports of QQ's decoder, but
uses no third-party dependencies (notably no numpy).
"""

from __future__ import annotations

import zlib

# fmt: off
_SBOXES: tuple[tuple[int, ...], ...] = (
    (
        14,  4, 13,  1,  2, 15, 11,  8,  3, 10,  6, 12,  5,  9,  0,  7,
         0, 15,  7,  4, 14,  2, 13,  1, 10,  6, 12, 11,  9,  5,  3,  8,
         4,  1, 14,  8, 13,  6,  2, 11, 15, 12,  9,  7,  3, 10,  5,  0,
        15, 12,  8,  2,  4,  9,  1,  7,  5, 11,  3, 14, 10,  0,  6, 13,
    ),
    (
        15,  1,  8, 14,  6, 11,  3,  4,  9,  7,  2, 13, 12,  0,  5, 10,
         3, 13,  4,  7, 15,  2,  8, 15, 12,  0,  1, 10,  6,  9, 11,  5,
         0, 14,  7, 11, 10,  4, 13,  1,  5,  8, 12,  6,  9,  3,  2, 15,
        13,  8, 10,  1,  3, 15,  4,  2, 11,  6,  7, 12,  0,  5, 14,  9,
    ),
    (
        10,  0,  9, 14,  6,  3, 15,  5,  1, 13, 12,  7, 11,  4,  2,  8,
        13,  7,  0,  9,  3,  4,  6, 10,  2,  8,  5, 14, 12, 11, 15,  1,
        13,  6,  4,  9,  8, 15,  3,  0, 11,  1,  2, 12,  5, 10, 14,  7,
         1, 10, 13,  0,  6,  9,  8,  7,  4, 15, 14,  3, 11,  5,  2, 12,
    ),
    (
         7, 13, 14,  3,  0,  6,  9, 10,  1,  2,  8,  5, 11, 12,  4, 15,
        13,  8, 11,  5,  6, 15,  0,  3,  4,  7,  2, 12,  1, 10, 14,  9,
        10,  6,  9,  0, 12, 11,  7, 13, 15,  1,  3, 14,  5,  2,  8,  4,
         3, 15,  0,  6, 10, 10, 13,  8,  9,  4,  5, 11, 12,  7,  2, 14,
    ),
    (
         2, 12,  4,  1,  7, 10, 11,  6,  8,  5,  3, 15, 13,  0, 14,  9,
        14, 11,  2, 12,  4,  7, 13,  1,  5,  0, 15, 10,  3,  9,  8,  6,
         4,  2,  1, 11, 10, 13,  7,  8, 15,  9, 12,  5,  6,  3,  0, 14,
        11,  8, 12,  7,  1, 14,  2, 13,  6, 15,  0,  9, 10,  4,  5,  3,
    ),
    (
        12,  1, 10, 15,  9,  2,  6,  8,  0, 13,  3,  4, 14,  7,  5, 11,
        10, 15,  4,  2,  7, 12,  9,  5,  6,  1, 13, 14,  0, 11,  3,  8,
         9, 14, 15,  5,  2,  8, 12,  3,  7,  0,  4, 10,  1, 13, 11,  6,
         4,  3,  2, 12,  9,  5, 15, 10, 11, 14,  1,  7,  6,  0,  8, 13,
    ),
    (
         4, 11,  2, 14, 15,  0,  8, 13,  3, 12,  9,  7,  5, 10,  6,  1,
        13,  0, 11,  7,  4,  9,  1, 10, 14,  3,  5, 12,  2, 15,  8,  6,
         1,  4, 11, 13, 12,  3,  7, 14, 10, 15,  6,  8,  0,  5,  9,  2,
         6, 11, 13,  8,  1,  4, 10,  7,  9,  5,  0, 15, 14,  2,  3, 12,
    ),
    (
        13,  2,  8,  4,  6, 15, 11,  1, 10,  9,  3, 14,  5,  0, 12,  7,
         1, 15, 13,  8, 10,  3,  7,  4, 12,  5,  6, 11,  0, 14,  9,  2,
         7, 11,  4,  1,  9, 12, 14,  2,  0,  6, 10, 13, 15,  3,  5,  8,
         2,  1, 14,  7,  4, 10,  8, 13, 15, 12,  9,  0,  3,  5,  6, 11,
    ),
)

_KEY_RND_SHIFT = (
    1, 1, 2, 2, 2,
    2, 2, 2, 1, 2,
    2, 2, 2, 2, 2,
    1,
)

_KEY_PERM_C = (
    56, 48, 40, 32, 24, 16,  8,  0, 57, 49,
    41, 33, 25, 17,  9,  1, 58, 50, 42, 34,
    26, 18, 10,  2, 59, 51, 43, 35,
)

_KEY_PERM_D = (
    62, 54, 46, 38, 30, 22, 14,  6, 61, 53,
    45, 37, 29, 21, 13,  5, 60, 52, 44, 36,
    28, 20, 12,  4, 27, 19, 11,  3,
)

_KEY_COMPRESSION = (
    13, 16, 10, 23,  0,  4,  2, 27, 14,  5,
    20,  9, 22, 18, 11,  3, 25,  7, 15,  6,
    26, 19, 12,  1, 40, 51, 30, 36, 46, 54,
    29, 39, 50, 44, 32, 47, 43, 48, 38, 55,
    33, 52, 45, 41, 49, 35, 28, 31,
)
# fmt: on

_KEY1 = b"!@#)(NHL"
_KEY2 = b"123ZXC!@"
_KEY3 = b"!@#)(*$%"

_QMC_SEED_MAP: tuple[tuple[int, ...], ...] = (
    (0x4A, 0xD6, 0xCA, 0x90, 0x67, 0xF7, 0x52),
    (0x5E, 0x95, 0x23, 0x9F, 0x13, 0x11, 0x7E),
    (0x47, 0x74, 0x3D, 0x90, 0xAA, 0x3F, 0x51),
    (0xC6, 0x09, 0xD5, 0x9F, 0xFA, 0x66, 0xF9),
    (0xF3, 0xD6, 0xA1, 0x90, 0xA0, 0xF7, 0xF0),
    (0x1D, 0x95, 0xDE, 0x9F, 0x84, 0x11, 0xF4),
    (0x0E, 0x74, 0xBB, 0x90, 0xBC, 0x3F, 0x92),
    (0x00, 0x09, 0x5B, 0x9F, 0x62, 0x66, 0xA1),
)


def _bit_num(data: bytes, bit: int, shift: int) -> int:
    byte_index = (bit // 32) * 4 + 3 - (bit % 32) // 8
    return ((data[byte_index] >> (7 - bit % 8)) & 1) << shift


def _bit_right(value: int, bit: int, shift: int) -> int:
    return ((value >> (31 - bit)) & 1) << shift


def _bit_left(value: int, bit: int, shift: int) -> int:
    return ((value << bit) & 0x80000000) >> shift


def _sbox_bit(value: int) -> int:
    return (value & 0x20) | ((value & 0x1F) >> 1) | ((value & 1) << 4)


def _initial_permutation(state: list[int], data: bytes) -> None:
    state[0] = (
        _bit_num(data, 57, 31)
        | _bit_num(data, 49, 30)
        | _bit_num(data, 41, 29)
        | _bit_num(data, 33, 28)
        | _bit_num(data, 25, 27)
        | _bit_num(data, 17, 26)
        | _bit_num(data, 9, 25)
        | _bit_num(data, 1, 24)
        | _bit_num(data, 59, 23)
        | _bit_num(data, 51, 22)
        | _bit_num(data, 43, 21)
        | _bit_num(data, 35, 20)
        | _bit_num(data, 27, 19)
        | _bit_num(data, 19, 18)
        | _bit_num(data, 11, 17)
        | _bit_num(data, 3, 16)
        | _bit_num(data, 61, 15)
        | _bit_num(data, 53, 14)
        | _bit_num(data, 45, 13)
        | _bit_num(data, 37, 12)
        | _bit_num(data, 29, 11)
        | _bit_num(data, 21, 10)
        | _bit_num(data, 13, 9)
        | _bit_num(data, 5, 8)
        | _bit_num(data, 63, 7)
        | _bit_num(data, 55, 6)
        | _bit_num(data, 47, 5)
        | _bit_num(data, 39, 4)
        | _bit_num(data, 31, 3)
        | _bit_num(data, 23, 2)
        | _bit_num(data, 15, 1)
        | _bit_num(data, 7, 0)
    )
    state[1] = (
        _bit_num(data, 56, 31)
        | _bit_num(data, 48, 30)
        | _bit_num(data, 40, 29)
        | _bit_num(data, 32, 28)
        | _bit_num(data, 24, 27)
        | _bit_num(data, 16, 26)
        | _bit_num(data, 8, 25)
        | _bit_num(data, 0, 24)
        | _bit_num(data, 58, 23)
        | _bit_num(data, 50, 22)
        | _bit_num(data, 42, 21)
        | _bit_num(data, 34, 20)
        | _bit_num(data, 26, 19)
        | _bit_num(data, 18, 18)
        | _bit_num(data, 10, 17)
        | _bit_num(data, 2, 16)
        | _bit_num(data, 60, 15)
        | _bit_num(data, 52, 14)
        | _bit_num(data, 44, 13)
        | _bit_num(data, 36, 12)
        | _bit_num(data, 28, 11)
        | _bit_num(data, 20, 10)
        | _bit_num(data, 12, 9)
        | _bit_num(data, 4, 8)
        | _bit_num(data, 62, 7)
        | _bit_num(data, 54, 6)
        | _bit_num(data, 46, 5)
        | _bit_num(data, 38, 4)
        | _bit_num(data, 30, 3)
        | _bit_num(data, 22, 2)
        | _bit_num(data, 14, 1)
        | _bit_num(data, 6, 0)
    )


def _inverse_permutation(state: list[int]) -> bytes:
    out = bytearray(8)
    out[3] = (
        _bit_right(state[1], 7, 7)
        | _bit_right(state[0], 7, 6)
        | _bit_right(state[1], 15, 5)
        | _bit_right(state[0], 15, 4)
        | _bit_right(state[1], 23, 3)
        | _bit_right(state[0], 23, 2)
        | _bit_right(state[1], 31, 1)
        | _bit_right(state[0], 31, 0)
    )
    out[2] = (
        _bit_right(state[1], 6, 7)
        | _bit_right(state[0], 6, 6)
        | _bit_right(state[1], 14, 5)
        | _bit_right(state[0], 14, 4)
        | _bit_right(state[1], 22, 3)
        | _bit_right(state[0], 22, 2)
        | _bit_right(state[1], 30, 1)
        | _bit_right(state[0], 30, 0)
    )
    out[1] = (
        _bit_right(state[1], 5, 7)
        | _bit_right(state[0], 5, 6)
        | _bit_right(state[1], 13, 5)
        | _bit_right(state[0], 13, 4)
        | _bit_right(state[1], 21, 3)
        | _bit_right(state[0], 21, 2)
        | _bit_right(state[1], 29, 1)
        | _bit_right(state[0], 29, 0)
    )
    out[0] = (
        _bit_right(state[1], 4, 7)
        | _bit_right(state[0], 4, 6)
        | _bit_right(state[1], 12, 5)
        | _bit_right(state[0], 12, 4)
        | _bit_right(state[1], 20, 3)
        | _bit_right(state[0], 20, 2)
        | _bit_right(state[1], 28, 1)
        | _bit_right(state[0], 28, 0)
    )
    out[7] = (
        _bit_right(state[1], 3, 7)
        | _bit_right(state[0], 3, 6)
        | _bit_right(state[1], 11, 5)
        | _bit_right(state[0], 11, 4)
        | _bit_right(state[1], 19, 3)
        | _bit_right(state[0], 19, 2)
        | _bit_right(state[1], 27, 1)
        | _bit_right(state[0], 27, 0)
    )
    out[6] = (
        _bit_right(state[1], 2, 7)
        | _bit_right(state[0], 2, 6)
        | _bit_right(state[1], 10, 5)
        | _bit_right(state[0], 10, 4)
        | _bit_right(state[1], 18, 3)
        | _bit_right(state[0], 18, 2)
        | _bit_right(state[1], 26, 1)
        | _bit_right(state[0], 26, 0)
    )
    out[5] = (
        _bit_right(state[1], 1, 7)
        | _bit_right(state[0], 1, 6)
        | _bit_right(state[1], 9, 5)
        | _bit_right(state[0], 9, 4)
        | _bit_right(state[1], 17, 3)
        | _bit_right(state[0], 17, 2)
        | _bit_right(state[1], 25, 1)
        | _bit_right(state[0], 25, 0)
    )
    out[4] = (
        _bit_right(state[1], 0, 7)
        | _bit_right(state[0], 0, 6)
        | _bit_right(state[1], 8, 5)
        | _bit_right(state[0], 8, 4)
        | _bit_right(state[1], 16, 3)
        | _bit_right(state[0], 16, 2)
        | _bit_right(state[1], 24, 1)
        | _bit_right(state[0], 24, 0)
    )
    return bytes(out)


def _feistel(state: int, subkey: list[int]) -> int:
    t1 = (
        _bit_left(state, 31, 0)
        | ((state & 0xF0000000) >> 1)
        | _bit_left(state, 4, 5)
        | _bit_left(state, 3, 6)
        | ((state & 0x0F000000) >> 3)
        | _bit_left(state, 8, 11)
        | _bit_left(state, 7, 12)
        | ((state & 0x00F00000) >> 5)
        | _bit_left(state, 12, 17)
        | _bit_left(state, 11, 18)
        | ((state & 0x000F0000) >> 7)
        | _bit_left(state, 16, 23)
    )
    t2 = (
        _bit_left(state, 15, 0)
        | ((state & 0x0000F000) << 15)
        | _bit_left(state, 20, 5)
        | _bit_left(state, 19, 6)
        | ((state & 0x00000F00) << 13)
        | _bit_left(state, 24, 11)
        | _bit_left(state, 23, 12)
        | ((state & 0x000000F0) << 11)
        | _bit_left(state, 28, 17)
        | _bit_left(state, 27, 18)
        | ((state & 0x0000000F) << 9)
        | _bit_left(state, 0, 23)
    )
    expanded = (
        (t1 >> 24) & 0xFF,
        (t1 >> 16) & 0xFF,
        (t1 >> 8) & 0xFF,
        (t2 >> 24) & 0xFF,
        (t2 >> 16) & 0xFF,
        (t2 >> 8) & 0xFF,
    )
    mixed = [byte ^ subkey[i] for i, byte in enumerate(expanded)]
    substituted = (
        _SBOXES[0][_sbox_bit(mixed[0] >> 2)] << 28
        | _SBOXES[1][_sbox_bit(((mixed[0] & 3) << 4) | (mixed[1] >> 4))] << 24
        | _SBOXES[2][_sbox_bit(((mixed[1] & 0x0F) << 2) | (mixed[2] >> 6))] << 20
        | _SBOXES[3][_sbox_bit(mixed[2] & 0x3F)] << 16
        | _SBOXES[4][_sbox_bit(mixed[3] >> 2)] << 12
        | _SBOXES[5][_sbox_bit(((mixed[3] & 3) << 4) | (mixed[4] >> 4))] << 8
        | _SBOXES[6][_sbox_bit(((mixed[4] & 0x0F) << 2) | (mixed[5] >> 6))] << 4
        | _SBOXES[7][_sbox_bit(mixed[5] & 0x3F)]
    )
    return (
        _bit_left(substituted, 15, 0)
        | _bit_left(substituted, 6, 1)
        | _bit_left(substituted, 19, 2)
        | _bit_left(substituted, 20, 3)
        | _bit_left(substituted, 28, 4)
        | _bit_left(substituted, 11, 5)
        | _bit_left(substituted, 27, 6)
        | _bit_left(substituted, 16, 7)
        | _bit_left(substituted, 0, 8)
        | _bit_left(substituted, 14, 9)
        | _bit_left(substituted, 22, 10)
        | _bit_left(substituted, 25, 11)
        | _bit_left(substituted, 4, 12)
        | _bit_left(substituted, 17, 13)
        | _bit_left(substituted, 30, 14)
        | _bit_left(substituted, 9, 15)
        | _bit_left(substituted, 1, 16)
        | _bit_left(substituted, 7, 17)
        | _bit_left(substituted, 23, 18)
        | _bit_left(substituted, 13, 19)
        | _bit_left(substituted, 31, 20)
        | _bit_left(substituted, 26, 21)
        | _bit_left(substituted, 2, 22)
        | _bit_left(substituted, 8, 23)
        | _bit_left(substituted, 18, 24)
        | _bit_left(substituted, 12, 25)
        | _bit_left(substituted, 29, 26)
        | _bit_left(substituted, 5, 27)
        | _bit_left(substituted, 21, 28)
        | _bit_left(substituted, 10, 29)
        | _bit_left(substituted, 3, 30)
        | _bit_left(substituted, 24, 31)
    )


def _key_schedule(key: bytes, *, decrypt: bool) -> list[list[int]]:
    """Build the 16 DES subkeys for an 8-byte key."""
    half_c = half_d = 0
    for i in range(28):
        half_c |= _bit_num(key, _KEY_PERM_C[i], 31 - i)
        half_d |= _bit_num(key, _KEY_PERM_D[i], 31 - i)
    schedule: list[list[int]] = [[0] * 6 for _ in range(16)]
    for i in range(16):
        shift = _KEY_RND_SHIFT[i]
        half_c = ((half_c << shift) | (half_c >> (28 - shift))) & 0xFFFFFFF0
        half_d = ((half_d << shift) | (half_d >> (28 - shift))) & 0xFFFFFFF0
        slot = 15 - i if decrypt else i
        for j in range(24):
            schedule[slot][j // 8] |= _bit_right(half_c, _KEY_COMPRESSION[j], 7 - j % 8)
        for j in range(24, 48):
            schedule[slot][j // 8] |= _bit_right(
                half_d, _KEY_COMPRESSION[j] - 27, 7 - j % 8
            )
    return schedule


def _crypt_block(block: bytes, schedule: list[list[int]]) -> bytes:
    state = [0, 0]
    _initial_permutation(state, block)
    for index in range(15):
        hold = state[1]
        state[1] = _feistel(state[1], schedule[index]) ^ state[0]
        state[0] = hold
    state[0] = _feistel(state[1], schedule[15]) ^ state[0]
    return _inverse_permutation(state)


def _crypt_blocks(data: bytes, schedule: list[list[int]]) -> bytes:
    """Run every 8-byte block through one DES pass (zero-pads a short tail)."""
    out = bytearray()
    for offset in range(0, len(data), 8):
        chunk = data[offset : offset + 8]
        if len(chunk) < 8:
            chunk = chunk.ljust(8, b"\0")
        out += _crypt_block(chunk, schedule)
    return bytes(out)


_SCHED_DECRYPT_K1 = _key_schedule(_KEY1, decrypt=True)
_SCHED_ENCRYPT_K2 = _key_schedule(_KEY2, decrypt=False)
_SCHED_DECRYPT_K3 = _key_schedule(_KEY3, decrypt=True)
_SCHED_ENCRYPT_K1 = _key_schedule(_KEY1, decrypt=False)
_SCHED_DECRYPT_K2 = _key_schedule(_KEY2, decrypt=True)
_SCHED_ENCRYPT_K3 = _key_schedule(_KEY3, decrypt=False)


def decrypt_qrc_payload(data: bytes) -> bytes:
    """Triple-DES-decrypt a QRC payload (decrypt K1, encrypt K2, decrypt K3)."""
    step = _crypt_blocks(data, _SCHED_DECRYPT_K1)
    step = _crypt_blocks(step, _SCHED_ENCRYPT_K2)
    return _crypt_blocks(step, _SCHED_DECRYPT_K3)


def encrypt_qrc_payload(data: bytes) -> bytes:
    """Inverse of :func:`decrypt_qrc_payload` (test helper, pads to 8)."""
    padded = data.ljust((len(data) + 7) // 8 * 8 or 8, b"\0")
    step = _crypt_blocks(padded, _SCHED_ENCRYPT_K3)
    step = _crypt_blocks(step, _SCHED_DECRYPT_K2)
    return _crypt_blocks(step, _SCHED_ENCRYPT_K1)


def inflate_qrc_payload(data: bytes) -> bytes:
    """Decompress a decrypted payload (zlib, falling back to raw inflate)."""
    try:
        return zlib.decompress(data)
    except zlib.error:
        pass
    try:
        return zlib.decompressobj(-15).decompress(data)
    except zlib.error as exc:
        raise ValueError("invalid qrc: payload is not compressed data") from exc


def unmask_qmc_file(data: bytes) -> bytes:
    """Remove the QMC dynamic mask from a PC-cache file (self-inverse)."""
    out = bytearray(len(data))
    x = -1
    y = 8
    dx = 1
    index = -1

    def next_mask() -> int:
        nonlocal x, y, dx, index
        index += 1
        if x < 0:
            dx = 1
            y = (8 - y) % 8
            mask = 0xC3
        elif x > 6:
            dx = -1
            y = 7 - y
            mask = 0xD8
        else:
            mask = _QMC_SEED_MAP[y][x]
        x += dx
        if index == 0x8000 or (index > 0x8000 and (index + 1) % 0x8000 == 0):
            return next_mask()
        return mask

    for offset, byte in enumerate(data):
        out[offset] = byte ^ next_mask()
    return bytes(out)
