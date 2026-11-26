"""On-demand LoRAs: fetch only the named files from R2, drop only the named files, and a switch
with r2_keep downloads only the kept R2 files. Temp models folder and a fake R2; no network."""
import importlib.util
import pathlib
import tempfile
import unittest
from unittest.mock import patch

ROOT = pathlib.Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('paperspace_hub', ROOT / 'scripts/hub.py')
hub = importlib.util.module_from_spec(spec)
spec.loader.exec_module(hub)

R2 = {'keep.safetensors': ('krea2-loras/keep.safetensors', 10, True),
      'pose.safetensors': ('krea2-loras/pose.safetensors', 20, True),
      'other.safetensors': ('h3-loras/other.safetensors', 30, False)}


class FakeS3:
    def __init__(self):
        self.got = []

    def get_paginator(self, op):
        return self

    def paginate(self, Bucket, Prefix):
        yield {'Contents': [{'Key': k} for k, _, _ in R2.values() if k.startswith(Prefix)]}

    def download_file(self, bucket, key, path):
        self.got.append(key)
        pathlib.Path(path).write_bytes(b'x')


class OnDemand(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = pathlib.Path(self.tmp.name)
        self.loras = root / 'ComfyUI' / 'models' / 'loras'
        self.loras.mkdir(parents=True)
        self.s3 = FakeS3()
        for p in (patch.object(hub, 'ROOT', root), patch.object(hub, 'MODELS', root / 'ComfyUI' / 'models'),
                  patch.object(hub, '_r2_index', lambda prefixes: R2),
                  patch.object(hub, '_r2_client', lambda: (self.s3, 'bucket')),
                  patch.object(hub, '_preset_index', lambda: {}), patch.object(hub, '_keys', lambda: {})):
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(self.tmp.cleanup)

    def test_fetch_downloads_only_missing_family_files(self):
        (self.loras / 'keep.safetensors').write_bytes(b'k')
        r = hub.fetch_loras(['keep.safetensors', 'pose.safetensors', 'other.safetensors', 'nope.safetensors'],
                            ['krea2-loras/'])
        self.assertEqual(r, {'got': ['pose.safetensors'], 'have': ['keep.safetensors'],
                             'missing': ['other.safetensors', 'nope.safetensors']})
        self.assertEqual(self.s3.got, ['krea2-loras/pose.safetensors'])
        self.assertTrue((self.loras / 'pose.safetensors').is_file())
        self.assertFalse(list(self.loras.glob('*.part')))

    def test_drop_deletes_only_named_basenames(self):
        for n in ('a.safetensors', 'b.safetensors'):
            (self.loras / n).write_bytes(b'x')
        (self.loras.parent / 'outside.safetensors').write_bytes(b'x')
        r = hub.drop_loras(['a.safetensors', '../outside.safetensors', 'gone.safetensors'])
        self.assertEqual(r, {'dropped': ['a.safetensors']})
        self.assertTrue((self.loras / 'b.safetensors').is_file())
        self.assertTrue((self.loras.parent / 'outside.safetensors').is_file())

    def test_switch_with_r2_keep_downloads_only_kept(self):
        (self.loras / 'pose.safetensors').write_bytes(b'p')
        plan = hub.switch_plan({'want': [], 'r2_prefixes': ['krea2-loras/'], 'r2_folder': 'loras',
                                'r2_keep': ['keep.safetensors']})
        self.assertEqual([d['name'] for d in plan['download']], ['keep.safetensors'])
        self.assertEqual([pathlib.PurePath(d['path']).as_posix() for d in plan['delete']], ['loras/pose.safetensors'])

    def test_r2_loras_lists_only_family_prefix(self):
        self.assertEqual(hub.r2_loras(['krea2-loras/']), {'keep.safetensors': 'krea2-loras/keep.safetensors',
                                                          'pose.safetensors': 'krea2-loras/pose.safetensors'})

    def test_switch_without_r2_keep_wants_whole_prefix(self):
        plan = hub.switch_plan({'want': [], 'r2_prefixes': ['krea2-loras/'], 'r2_folder': 'loras'})
        self.assertEqual(sorted(d['name'] for d in plan['download']), ['keep.safetensors', 'pose.safetensors'])


if __name__ == '__main__':
    unittest.main()
