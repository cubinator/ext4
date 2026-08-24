"""
Regression test for GH issue #14 (cubinator/ext4):

    NameError: name 'xattr' is not defined

raised from Inode._parse_xattrs() whenever an extended attribute is stored
externally (i.e. xattr_entry.e_value_inum != 0). The loop variable holding
the current xattr_entry is named ``xattr_entry``, but the external-xattr
branch mistakenly referenced an undefined name ``xattr`` instead:

    xattr_inode = self.volume.get_inode(xattr.e_value_inum)

This constructs a minimal, on-disk-accurate ext4_xattr_entry buffer (per the
struct layout in ext4.py) describing a single external xattr, and drives
Inode._parse_xattrs() directly against it with a stubbed Volume, so the test
does not depend on building a full ext4 filesystem image.
"""

import struct
import unittest
from unittest.mock import MagicMock

import ext4


def build_external_xattr_entry(name, name_index, value_inum, value_size):
    """
    Packs a single ext4_xattr_entry (16-byte fixed header + variable-length
    name, 4-byte aligned) followed by an all-zero terminator entry, matching
    the layout parsed by ext4.ext4_xattr_entry._from_buffer_copy /
    Inode._parse_xattrs.
    """
    name_bytes = name.encode("iso-8859-2")

    # e_name_len (B), e_name_index (B), e_value_offs (H), e_value_inum (I),
    # e_value_size (I), e_hash (I)
    header = struct.pack(
        "<BBHIII",
        len(name_bytes),
        name_index,
        0,              # e_value_offs (unused for external xattrs)
        value_inum,
        value_size,
        0,              # e_hash
    )
    entry = header + name_bytes
    # 4-byte align, matching ext4_xattr_entry._size
    while len(entry) % 4 != 0:
        entry += b"\x00"

    # Terminator: an all-zero entry (e_name_len | e_name_index | e_value_offs
    # | e_value_inum == 0) so the parser loop in _parse_xattrs() stops.
    terminator = b"\x00" * 16

    return entry + terminator


class ExternalXattrTest(unittest.TestCase):
    def test_external_xattr_does_not_raise_nameerror(self):
        raw_data = build_external_xattr_entry(
            name="big", name_index=1, value_inum=999, value_size=8000
        )

        fake_value_inode = MagicMock()
        fake_value_inode.inode_idx = 999
        fake_value_inode.inode.i_flags = 0
        fake_value_inode.open_read.return_value.read.return_value = b"external-value-bytes"

        fake_volume = MagicMock()
        fake_volume.ignore_flags = True
        fake_volume.platform64 = True
        fake_volume.get_inode.return_value = fake_value_inode

        inode = object.__new__(ext4.Inode)
        inode.volume = fake_volume
        inode.inode_idx = 1

        results = list(inode._parse_xattrs(raw_data, 0))

        # The bug raised `NameError: name 'xattr' is not defined` before a
        # single result could even be produced.
        self.assertEqual(len(results), 1)
        name, value = results[0]
        self.assertEqual(name, "user.big")
        self.assertEqual(value, b"external-value-bytes")

        # get_inode must be called with the *entry's* e_value_inum (999),
        # proving the correct loop variable (xattr_entry, not the undefined
        # `xattr`) is now referenced.
        fake_volume.get_inode.assert_called_once_with(999)


if __name__ == "__main__":
    unittest.main()
