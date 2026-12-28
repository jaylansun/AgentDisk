from pathlib import Path
import subprocess
import unittest
from unittest.mock import patch

from App import docker_usage
from App.storage import Unavailable


class DockerUsageTests(unittest.TestCase):
    def test_only_fixed_local_usage_command(self):
        remote = "unix:///fixture/.docker/run/docker.sock"
        with patch.object(docker_usage, "endpoint", return_value=remote), patch.object(subprocess, "run") as run:
            run.return_value.stdout = b'{"Type":"Build Cache","Size":"2.5GB","Reclaimable":"15.2 MB (5%)"}\n'
            result = docker_usage.usage(Path("/fixture"))
            self.assertEqual(result, [dict(name="构建缓存", size="2.5GB", reclaim="15.2 MB")])
            args = run.call_args.args[0]
            self.assertEqual(args[3:], ["--host", remote, "system", "df", "--format", "{{json .}}"])
            self.assertNotIn("DOCKER_HOST", run.call_args.kwargs["env"])
            self.assertFalse(run.call_args.kwargs.get("shell"))

    def test_no_discovery_outside_isolated_home(self):
        with patch.object(subprocess, "run") as run:
            with self.assertRaises(Unavailable):
                docker_usage.usage(Path("/nonexistent-test-root"))
            run.assert_not_called()

    def test_no_private_labels_or_invalid_data(self):
        with self.assertRaises(ValueError):
            docker_usage.parse(b'{"Type":"My private volume","Size":"12B", "Reclaimable":"2B"}')
        with self.assertRaises(ValueError):
            docker_usage.parse(b'{"Type":"Images","Size":"other-data", "Reclaimable":"2B"}')
