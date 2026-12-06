import io
from unittest import mock

from django.core.management.base import CommandError
from django.test import SimpleTestCase

from api.management.commands.seed_illustrations_wikimedia import Command


class LectureTokenSeedTests(SimpleTestCase):
    def test_variable_d_environnement(self):
        with mock.patch.dict('os.environ', {'SEED_TOKEN': ' abc '}):
            self.assertEqual(Command()._read_token({'token': None}), 'abc')

    def test_argument_prioritaire(self):
        with mock.patch.dict('os.environ', {'SEED_TOKEN': 'env'}):
            self.assertEqual(Command()._read_token({'token': 'arg'}), 'arg')

    def test_entree_standard(self):
        stdin = io.StringIO('depuis-stdin\n')
        stdin.isatty = lambda: False
        with mock.patch.dict('os.environ', {}, clear=True), mock.patch('sys.stdin', stdin):
            self.assertEqual(Command()._read_token({'token': None}), 'depuis-stdin')

    def test_token_absent(self):
        stdin = io.StringIO('')
        stdin.isatty = lambda: False
        with mock.patch.dict('os.environ', {}, clear=True), mock.patch('sys.stdin', stdin):
            with self.assertRaises(CommandError):
                Command()._read_token({'token': None})
