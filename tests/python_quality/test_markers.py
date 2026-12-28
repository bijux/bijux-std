from .fixtures import QualityFixture


class MarkerTests(QualityFixture):
    def installed_success(self):
        result = self.command()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.marker.read_bytes(), b'OK\n')
        return self.marker.stat().st_mtime_ns

    def test_success_then_failure_invalidates_prior_marker_and_retains_diagnostic(self):
        self.installed_success()
        self.modes['mypy'] = {'exit': 17, 'stderr': 'current typing diagnostic\n'}
        result = self.command()
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(self.marker.exists())
        self.assertIn('current typing diagnostic', (self.output / 'mypy.log').read_text())

    def test_pre_hook_failure_invalidates_success_before_first_tool(self):
        self.installed_success()
        before = (self.root / 'invocations.jsonl').read_bytes()
        result = self.command('QUALITY_PRE_TARGETS=failed-hook')
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(self.marker.exists())
        self.assertIn('hook diagnostic', result.stdout)
        self.assertEqual((self.root / 'invocations.jsonl').read_bytes(), before)

    def test_interrupted_check_does_not_leave_prior_success(self):
        self.installed_success()
        self.modes['mypy'] = {'interrupt': True}
        result = self.command(interrupt=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(self.marker.exists())
        self.assertIn('Static typing', result.stdout)

    def test_post_hook_failure_never_publishes_success(self):
        self.installed_success()
        result = self.command('QUALITY_POST_TARGETS=failed-hook')
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(self.marker.exists())
        self.assertIn('hook diagnostic', result.stdout)

    def test_clean_success_publishes_new_marker_after_current_tools(self):
        first = self.installed_success()
        self.assertGreater(self.installed_success(), first)
        self.assertEqual(len((self.root / 'invocations.jsonl').read_text().splitlines()), 8)
        self.assertEqual(list(self.output.glob('_passed.*')), [])

    def test_missing_helper_runtime_cannot_retain_prior_quality_success(self):
        self.installed_success()
        result = self.command('PYTHON=/nonexistent/bijux-quality-python')
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(self.marker.exists())
        self.assertFalse((self.output / 'vulture.result.json').exists())
        self.assertFalse((self.output / 'interrogate.result.json').exists())
        self.assertIn('bijux-quality-python', result.stderr)
