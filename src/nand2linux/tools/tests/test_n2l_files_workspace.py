import hashlib
from pathlib import Path

import pytest

from src.nand2linux.tools import n2l_files_workspace as files
from src.nand2linux.tools.n2l_workbench import HostBrowser
from src.nand2linux.tools.n2l_workbench_remote import RemoteOperations


def test_host_manifest_recurses_without_following_links(tmp_path):
    root = tmp_path / 'dropbox'
    (root / 'folder' / 'nested').mkdir(parents=True)
    (root / 'folder' / 'a.txt').write_bytes(b'a')
    (root / 'folder' / 'nested' / 'b.bin').write_bytes(b'bb')
    manifest = files.host_manifest(root, ('folder',))
    assert [(x.relative, x.size, x.sha256) for x in manifest] == [
        ('folder/a.txt', 1, hashlib.sha256(b'a').hexdigest()),
        ('folder/nested/b.bin', 2, hashlib.sha256(b'bb').hexdigest()),
    ]
    assert all(x.data is not None for x in manifest)
    (root / 'folder' / 'nested' / 'outside').symlink_to(tmp_path)
    with pytest.raises(files.WorkspaceError, match='links'):
        files.host_manifest(root, ('folder',))


def test_manifest_rejects_escape_duplicate_and_large_file(tmp_path):
    root = tmp_path / 'dropbox'
    root.mkdir()
    (root / 'x').write_bytes(b'x')
    (root / 'large').write_bytes(b'x' * (files.MAX_FILE_BYTES + 1))
    for names in (('../x',), ('/x',), ('x', 'x')):
        with pytest.raises(files.WorkspaceError):
            files.host_manifest(root, names)
    with pytest.raises(files.WorkspaceError, match='regular file'):
        files.host_manifest(root, ('large',))


def test_plan_maps_fixed_destination_and_requires_every_collision_choice(tmp_path):
    root = tmp_path / 'dropbox'
    root.mkdir()
    (root / 'one').write_bytes(b'1')
    (root / 'two').write_bytes(b'2')
    manifest = files.host_manifest(root, ('one', 'two'))
    original = files.plan('host', str(root), manifest, {'one': (1, 2, 1, 3)})
    assert original.destination == files.FPGA_INBOX
    assert [c.choice for c in original.choices] == ['review', 'create']
    with pytest.raises(files.WorkspaceError, match='one decision'):
        files.resolve(original, {})
    approved = files.resolve(original, {'one': ('replace', None)})
    assert approved.choices[0].expected == (1, 2, 1, 3)
    renamed = files.resolve(original, {'one': ('rename', 'another')})
    assert renamed.choices[0].target == 'another'
    skipped = files.resolve(original, {'one': ('skip', None)})
    assert skipped.choices[0].choice == 'skip'
    with pytest.raises(files.WorkspaceError, match='already in plan'):
        files.resolve(original, {'one': ('rename', 'two')})


def test_fpga_path_requires_canonical_absolute_name():
    for bad in ('etc', '/tmp/../x', '/tmp//x', '/tmp/./x', '/a\x00b'):
        with pytest.raises(files.WorkspaceError):
            files.guest_path(bad)
    assert files.guest_path('/etc') == '/etc'


def test_selection_is_exclusive_by_side_and_cleared_on_navigation(tmp_path):
    state = files.WorkspaceState(tmp_path)
    state.toggle('host', 'a')
    state.toggle('host', 'b')
    assert state.selected() == ('a', 'b')
    state.toggle('fpga', 'c')
    assert state.checked['host'] == set()
    assert state.selected() == ('c',)
    state.navigate('fpga', '/etc')
    assert state.active is None
    assert state.selected() == ()


def test_host_browser_parent_stops_at_dropbox_root(tmp_path):
    root = tmp_path / 'dropbox'
    (root / 'inside').mkdir(parents=True)
    browser = HostBrowser(root)
    browser.parent()
    assert browser.directory == root
    browser.enter('inside')
    browser.parent()
    browser.parent()
    assert browser.directory == root


def test_host_tree_keeps_empty_selected_directories(tmp_path):
    root = tmp_path / 'dropbox'
    (root / 'outer' / 'empty').mkdir(parents=True)
    (root / 'outer' / 'data').write_bytes(b'x')
    manifest, directories = files.host_tree(root, ('outer',))
    assert [item.relative for item in manifest] == ['outer/data']
    assert directories == ('outer', 'outer/empty')


def test_remote_offers_only_mailbox_or_fixed_inbox_paths():
    assert RemoteOperations._offered_wire('/host/program') == '/.host-rw/program'
    assert RemoteOperations._offered_wire('/tmp/n2l-inbox/program') == '/tmp/n2l-inbox/program'
    for outside in ('/etc/passwd', '/tmp/program', '/tmp/n2l-inbox/../escape'):
        with pytest.raises(ValueError):
            RemoteOperations._offered_wire(outside)


def test_private_replace_stage_is_exactly_bounded(tmp_path):
    from src.nand2linux.tools import n2l_file_service as service
    stage = '/tmp/n2l-inbox/.n2l-stage-' + 'a' * 32
    assert str(service.inbox_stage(stage)) == stage
    with pytest.raises(ValueError):
        service.inbox_write(stage)
    for outside in ('/tmp/n2l-inbox/.n2l-stage-short',
                    '/tmp/n2l-inbox/sub/.n2l-stage-' + 'a' * 32):
        with pytest.raises(ValueError):
            service.inbox_stage(outside)
