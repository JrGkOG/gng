from types import SimpleNamespace as Object
import unittest
from unittest.mock import Mock

from kubernetes.client.exceptions import ApiException

from runner.namespace import rehearsal_namespace


class NamespaceTests(unittest.IsolatedAsyncioTestCase):
    async def test_failure_still_cleans_up_only_the_owned_namespace(self):
        core = Mock()
        core.create_namespace.return_value = Object(metadata=Object(uid="created-uid"))
        core.read_namespace.side_effect = ApiException(status=404)
        with self.assertRaisesRegex(RuntimeError, "rehearsal failure"):
            async with rehearsal_namespace(core, "lane-1"):
                raise RuntimeError("rehearsal failure")
        self.assertEqual(core.delete_namespace.call_args.args, ("lane-1",))
        self.assertEqual(core.delete_namespace.call_args.kwargs["body"].preconditions.uid, "created-uid")

    async def test_existing_namespace_is_never_deleted_on_create_conflict(self):
        core = Mock()
        core.create_namespace.side_effect = ApiException(status=409)
        with self.assertRaises(ApiException):
            async with rehearsal_namespace(core, "lane-2"):
                self.fail("namespace creation should fail")
        core.delete_namespace.assert_not_called()
