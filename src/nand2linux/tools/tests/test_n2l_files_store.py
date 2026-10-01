import hashlib
import os
from unittest.mock import patch

import pytest

from src.nand2linux.tools.n2l_files_store import HostStore, HostPublicationUncertain
from src.nand2linux.tools.n2l_files_workspace import WorkspaceError


def test_install_create_replace_and_changed_destination(tmp_path):
    root = tmp_path / 'dropbox'
    root.mkdir()
    with HostStore(root) as store:
        first = store.install('sub/program', b'old', hashlib.sha256(b'old').hexdigest())
        assert first['replaced'] is False
        assert (root / 'sub' / 'program').read_bytes() == b'old'
        before = store.inspect('sub/program')
        with pytest.raises(WorkspaceError, match='changed'):
            store.install('sub/program', b'new', hashlib.sha256(b'new').hexdigest())
        assert (root / 'sub' / 'program').read_bytes() == b'old'
        assert store.install('sub/program', b'new', hashlib.sha256(b'new').hexdigest(),
                             expected=before)['replaced'] is True
        assert (root / 'sub' / 'program').read_bytes() == b'new'
        assert not list(root.rglob('.n2l-*.tmp'))


def test_install_refuses_bad_digest_and_symlink_parent(tmp_path):
    root = tmp_path / 'dropbox'
    root.mkdir()
    outside = tmp_path / 'outside'
    outside.mkdir()
    (root / 'link').symlink_to(outside, target_is_directory=True)
    with HostStore(root) as store:
        with pytest.raises(WorkspaceError, match='verified'):
            store.install('x', b'bad', '0' * 64)
        with pytest.raises(OSError):
            store.install('link/x', b'ok', hashlib.sha256(b'ok').hexdigest())
    assert list(outside.iterdir()) == []


def test_delete_requires_reviewed_identity_and_refuses_link(tmp_path):
    root = tmp_path / 'dropbox'
    root.mkdir()
    (root / 'x').write_bytes(b'one')
    (root / 'link').symlink_to(root / 'x')
    with HostStore(root) as store:
        reviewed = store.inspect('x')
        with pytest.raises(WorkspaceError):
            store.inspect('link')
        (root / 'x').write_bytes(b'two')
        with pytest.raises(WorkspaceError, match='changed'):
            store.delete('x', reviewed)
        assert (root / 'x').exists()
        assert store.delete('x', store.inspect('x'))['deleted']
    assert not (root / 'x').exists()


def test_recursive_delete_manifest_is_exact_and_nofollow(tmp_path):
    root = tmp_path / 'dropbox'
    (root / 'folder' / 'nested').mkdir(parents=True)
    (root / 'folder' / 'nested' / 'data').write_bytes(b'x')
    with HostStore(root) as store:
        file_paths, directories = store.delete_manifest(('folder',))
        assert [path for path, _ in file_paths] == ['folder/nested/data']
        assert [path for path, _ in directories] == ['folder/nested', 'folder']
        for path, expected in file_paths:
            store.delete(path, expected)
        for path, expected in directories:
            store.delete_dir(path, expected)
    assert not (root / 'folder').exists()
    (root / 'folder').mkdir()
    (root / 'folder' / 'link').symlink_to(tmp_path)
    with HostStore(root) as store:
        with pytest.raises(WorkspaceError, match='links'):
            store.delete_manifest(('folder',))


def test_ensure_empty_folder_stays_below_dropbox_and_refuses_link(tmp_path):
    root = tmp_path / 'dropbox'
    root.mkdir()
    outside = tmp_path / 'outside'
    outside.mkdir()
    (root / 'link').symlink_to(outside, target_is_directory=True)
    with HostStore(root) as store:
        store.ensure_dir('empty/nested')
        store.ensure_dir('empty/nested')
        with pytest.raises(OSError):
            store.ensure_dir('link/escaped')
    assert (root / 'empty' / 'nested').is_dir()
    assert list(outside.iterdir()) == []


def test_reviewed_folder_identity_rechecked_before_publication(tmp_path):
    root = tmp_path / 'dropbox'
    (root / 'folder').mkdir(parents=True)
    with HostStore(root) as store:
        reviewed = store.inspect_dir('folder')
        (root / 'folder').rename(root / 'old-folder')
        (root / 'folder').mkdir()
        with pytest.raises(WorkspaceError, match='changed'):
            store.ensure_dir('folder', expected=reviewed)
        with pytest.raises(WorkspaceError, match='changed'):
            store.install('folder/x', b'x', hashlib.sha256(b'x').hexdigest(),
                          expected_dirs={'folder': reviewed})
    assert not (root / 'folder' / 'x').exists()


def test_reviewed_folder_tracks_only_own_nested_creation_and_file_publications(tmp_path):
    root = tmp_path / 'dropbox'
    (root / 'folder').mkdir(parents=True)
    (root / 'folder' / 'unrelated').write_bytes(b'keep')
    with HostStore(root) as store:
        reviewed = {'folder': store.inspect_dir('folder'), 'folder/nested': None}
        reviewed['folder'] = store.ensure_dir('folder', expected=reviewed['folder'], expected_dirs=reviewed)
        reviewed['folder/nested'] = store.ensure_dir('folder/nested', expected=None, expected_dirs=reviewed)
        for name, data in (('one', b'one'), ('two', b'two')):
            receipt = store.install('folder/nested/' + name, data, hashlib.sha256(data).hexdigest(),
                                    expected_dirs=reviewed)
            assert receipt['bytes'] == len(data)
            assert reviewed['folder/nested'] == store.inspect_dir('folder/nested')
        assert reviewed['folder'] == store.inspect_dir('folder')
    assert (root / 'folder' / 'nested' / 'one').read_bytes() == b'one'
    assert (root / 'folder' / 'nested' / 'two').read_bytes() == b'two'
    assert (root / 'folder' / 'unrelated').read_bytes() == b'keep'


def test_new_child_replaced_during_directory_sync_is_uncertain(tmp_path):
    root = tmp_path / 'dropbox'
    (root / 'folder').mkdir(parents=True)
    outside = tmp_path / 'outside'
    outside.mkdir()
    with HostStore(root) as store:
        reviewed = {'folder': store.inspect_dir('folder'), 'folder/nested': None}
        real_fsync = os.fsync
        replaced = False
        def replace_child_after_creation(fd):
            nonlocal replaced
            if not replaced:
                replaced = True
                (root / 'folder' / 'nested').rename(root / 'folder' / 'moved')
                (root / 'folder' / 'nested').symlink_to(outside, target_is_directory=True)
            return real_fsync(fd)
        with patch.object(os, 'fsync', side_effect=replace_child_after_creation):
            with pytest.raises(HostPublicationUncertain, match='changed during creation'):
                store.ensure_dir('folder/nested', expected=None, expected_dirs=reviewed)
        assert reviewed['folder/nested'] is None
    assert list(outside.iterdir()) == []


def test_existing_reviewed_child_replaced_during_directory_sync_is_refused(tmp_path):
    root = tmp_path / 'dropbox'
    (root / 'folder').mkdir(parents=True)
    with HostStore(root) as store:
        reviewed = store.inspect_dir('folder')
        real_fsync = os.fsync
        replaced = False
        def replace_child_during_sync(fd):
            nonlocal replaced
            if not replaced:
                replaced = True
                (root / 'folder').rename(root / 'old-folder')
                (root / 'folder').mkdir()
            return real_fsync(fd)
        with patch.object(os, 'fsync', side_effect=replace_child_during_sync):
            with pytest.raises(WorkspaceError, match='destination folder changed after review'):
                store.ensure_dir('folder', expected=reviewed,
                                 expected_dirs={'folder': reviewed})
        assert store.inspect_dir('folder') != reviewed


def test_reviewed_folder_refuses_copy_that_exceeds_host_listing_bound(tmp_path):
    root = tmp_path / 'dropbox'
    folder = root / 'folder'
    folder.mkdir(parents=True)
    for index in range(4096):
        (folder / f'f{index:04d}').touch()
    with HostStore(root) as store:
        reviewed = {'folder': store.inspect_dir('folder')}
        with pytest.raises(WorkspaceError, match='4096 entries'):
            store.ensure_dir('folder/new', expected=None, expected_dirs=reviewed)
        with pytest.raises(WorkspaceError, match='4096 entries'):
            store.install('folder/new', b'x', hashlib.sha256(b'x').hexdigest(),
                          expected_dirs=reviewed)
    assert not (folder / 'new').exists()
    assert not list(folder.glob('.n2l-*.tmp'))


def test_reviewed_folder_rejects_external_change_before_and_during_staging(tmp_path):
    root = tmp_path / 'dropbox'
    (root / 'folder').mkdir(parents=True)
    with HostStore(root) as store:
        reviewed = {'folder': store.inspect_dir('folder')}
        (root / 'folder' / 'outside').write_bytes(b'outside')
        os.utime(root / 'folder', ns=(reviewed['folder'][3] + 1_000_000_000,
                                      reviewed['folder'][3] + 1_000_000_000))
        with pytest.raises(WorkspaceError, match='folder changed'):
            store.install('folder/one', b'one', hashlib.sha256(b'one').hexdigest(),
                          expected_dirs=reviewed)
        assert not (root / 'folder' / 'one').exists()
        reviewed['folder'] = store.inspect_dir('folder')
        real_fsync = os.fsync
        changed = False
        def external_after_staging(fd):
            nonlocal changed
            if not changed:
                changed = True
                (root / 'folder' / 'newcomer').write_bytes(b'newcomer')
                os.utime(root / 'folder', ns=(reviewed['folder'][3] + 1_000_000_000,
                                              reviewed['folder'][3] + 1_000_000_000))
            return real_fsync(fd)
        with patch.object(os, 'fsync', side_effect=external_after_staging):
            with pytest.raises(WorkspaceError, match='folder changed'):
                store.install('folder/two', b'two', hashlib.sha256(b'two').hexdigest(),
                              expected_dirs=reviewed)
        assert not (root / 'folder' / 'two').exists()
        assert reviewed['folder'] != store.inspect_dir('folder')
    assert not list(root.rglob('.n2l-*.tmp'))


def test_type_collision_classification_and_nofollow_listing(tmp_path):
    root = tmp_path / 'dropbox'
    (root / 'folder').mkdir(parents=True)
    (root / 'file').write_bytes(b'x')
    (root / 'large').write_bytes(b'x' * (256 * 1024 + 1))
    outside = tmp_path / 'outside'
    outside.mkdir()
    (outside / 'secret').write_bytes(b'secret')
    with HostStore(root) as store:
        assert store.kind('folder')[0] == 'directory'
        assert store.kind('file')[0] == 'file'
        assert store.kind('large')[0] == 'large-file'
        assert store.kind('missing') == (None, None)
        (root / 'folder').rename(root / 'moved')
        (root / 'folder').symlink_to(outside, target_is_directory=True)
        with pytest.raises(OSError):
            store.list_dir('folder')
        with pytest.raises(OSError):
            store.read('folder/secret', 100)


def test_fsync_after_publication_reports_uncertain(tmp_path, monkeypatch):
    root = tmp_path / 'dropbox'
    root.mkdir()
    real_fsync = os.fsync
    calls = 0
    def fail_parent(fd):
        nonlocal calls
        calls += 1
        if calls == 2:
            raise OSError('injected directory fsync failure')
        return real_fsync(fd)
    monkeypatch.setattr(os, 'fsync', fail_parent)
    with HostStore(root) as store:
        with pytest.raises(HostPublicationUncertain, match='published'):
            store.install('x', b'data', hashlib.sha256(b'data').hexdigest())
    assert (root / 'x').read_bytes() == b'data'


def test_large_host_file_delete_uses_reviewed_metadata(tmp_path):
    root = tmp_path / 'dropbox'
    root.mkdir()
    target = root / 'large'
    target.write_bytes(b'x' * (256 * 1024 + 1))
    with HostStore(root) as store:
        files, directories = store.delete_manifest(['large'])
        assert directories == []
        assert len(files[0][1]) == 6
        target.write_bytes(b'y' * (256 * 1024 + 1))
        with pytest.raises(WorkspaceError, match='changed'):
            store.delete(*files[0])
        reviewed = store.delete_manifest(['large'])[0][0]
        store.delete(*reviewed)
    assert not target.exists()


def test_oversize_delete_refuses_before_reading(tmp_path):
    root = tmp_path / 'dropbox'
    root.mkdir()
    with (root / 'huge').open('wb') as stream:
        stream.truncate(1 << 30)
    with HostStore(root) as store, patch.object(os, 'read', side_effect=AssertionError('unbounded read')):
        with pytest.raises(WorkspaceError, match='4 MiB'):
            store.delete_manifest(['huge'])


def test_delete_aggregate_bound_is_checked_before_hashing(tmp_path):
    root = tmp_path / 'dropbox'
    bundle = root / 'bundle'
    bundle.mkdir(parents=True)
    for index in range(5):
        with (bundle / f'{index}.bin').open('wb') as stream:
            stream.truncate(4 * 1024 * 1024)
    with HostStore(root) as store, patch.object(os, 'read', side_effect=AssertionError('hashing began')):
        with pytest.raises(WorkspaceError, match='16 MiB'):
            store.delete_manifest(['bundle'])


def test_delete_prepass_rejects_growth_before_hashing(tmp_path):
    root = tmp_path / 'dropbox'
    bundle = root / 'bundle'
    bundle.mkdir(parents=True)
    for index in range(5):
        (bundle / f'{index}.bin').write_bytes(b'')
    with HostStore(root) as store:
        real = store.inspect_delete
        changed = False
        def grow(path, *, expected=None):
            nonlocal changed
            if not changed:
                changed = True
                for entry in bundle.iterdir():
                    with entry.open('wb') as stream:
                        stream.truncate(4 * 1024 * 1024)
            return real(path, expected=expected)
        with patch.object(store, 'inspect_delete', side_effect=grow), \
             patch.object(os, 'read', side_effect=AssertionError('hashing began')):
            with pytest.raises(WorkspaceError, match='changed after manifest preflight'):
                store.delete_manifest(['bundle'])
