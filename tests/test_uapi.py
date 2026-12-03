"""Wire ABI regression classification without requiring a compiler."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from verify_uapi import compare


class UapiTests(unittest.TestCase):
    def test_optional_manager_feature_is_reported_separately(self):
        kernel = {"ioctls": {"GET": 42}, "structs": {"data": "layout"}, "features": {"OLD": 1}}
        manager = {**kernel, "features": {"OLD": 1, "NEW": 2}}
        result = compare(kernel, manager)
        self.assertTrue(result["wire_abi_matches"])
        self.assertEqual(result["manager_only_features"], ["NEW"])
        self.assertIsNone(result["runtime_compatible"])

    def test_changed_ioctl_struct_layout_and_feature_value_fail(self):
        kernel = {"ioctls": {"GET": 42}, "structs": {"data": "old layout"}, "features": {"OLD": 1}}
        manager = {"ioctls": {"GET": 43, "NEW": 44}, "structs": {"data": "new layout"},
                   "features": {"OLD": 2}}
        result = compare(kernel, manager)
        self.assertFalse(result["wire_abi_matches"])
        self.assertEqual(result["differences"], {"ioctls": ["GET", "NEW"], "structs": ["data"],
                                                 "features": ["OLD"]})
