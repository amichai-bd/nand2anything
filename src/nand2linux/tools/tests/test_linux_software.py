"""Cache identity and failure behavior without network or external builds."""
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest import mock
from contextlib import ExitStack, redirect_stderr
import io
from src.nand2linux.tools import linux_software as sw
from src.nand2linux.tools import n2l_console_relay as relay
from src.nand2linux.tools import n2l_hostd_build as hostd

class SoftwareTests(unittest.TestCase):
    def setUp(self):
        parent=sw.ROOT/'workdir/unit-tests';parent.mkdir(parents=True,exist_ok=True)
        self.temp=tempfile.TemporaryDirectory(dir=parent)
        self.addCleanup(self.temp.cleanup)
        self.path=Path(self.temp.name)
        self.cfg=sw.config()

    def firmware_cache(self):
        files={'bin':'fw_jump.bin','elf':'fw_jump.elf'}
        for name in files.values():(self.path/name).write_bytes(b'fixture')
        record={'commit':self.cfg['opensbi']['commit'],
                'patches':sw.firmware_patch_identity(), 'patched_source_sha256':'a'*64,
                'flags':{k:f'0x{self.cfg[v]:08x}' for k,v in [('FW_TEXT_START','firmware'),('FW_JUMP_ADDR','kernel'),('FW_JUMP_FDT_ADDR','dtb')]},
                'make_variables':['PLATFORM_RISCV_XLEN=32','PLATFORM_RISCV_ISA=rv32ima_zicsr_zifencei','PLATFORM_RISCV_ABI=ilp32','FW_PIC=n','FW_JUMP=y'],
                'artifacts':{k:{'bytes':7,'sha256':sw.sha(self.path/n)} for k,n in files.items()}}
        (self.path/'build.json').write_text(json.dumps(record));return record

    def test_firmware_staging_omits_git_without_mutating_tagged_source(self):
        source = self.path/'opensbi-source'; source.mkdir()
        (source/'.git').mkdir(); (source/'.git/HEAD').write_text('tagged-source-metadata')
        (source/'Makefile').write_text('all:\n')
        patches = self.path/'patches'; patches.mkdir()
        (patches/'0001-test.patch').write_text(
            '--- a/Makefile\n+++ b/Makefile\n@@ -1 +1 @@\n-all:\n+all: patched\n')
        cfg = dict(opensbi=dict(inputs_sha256=sw.tree_hash(patches)))
        with mock.patch.object(sw, 'FIRMWARE_PATCHES', patches):
            staged, identity = sw.stage_firmware(self.path, source, cfg)
        self.assertFalse((staged/'.git').exists())
        self.assertEqual((source/'.git/HEAD').read_text(), 'tagged-source-metadata')
        self.assertEqual((source/'Makefile').read_text(), 'all:\n')
        self.assertEqual((staged/'Makefile').read_text(), 'all: patched\n')
        self.assertEqual(identity, {'0001-test.patch': sw.sha(patches/'0001-test.patch')})

    def test_resolved_config_must_match_recipe(self):
        recipe=self.path/'recipe';resolved=self.path/'resolved'
        recipe.write_text('CONFIG_MMU=y\n# CONFIG_FPU is not set\n')
        resolved.write_text('CONFIG_MMU=y\nCONFIG_EXTRA=y\n')
        sw.validate_configuration(recipe,resolved)
        for content in ('CONFIG_MMU=n\n', 'CONFIG_MMU=y\nCONFIG_FPU=y\n'):
            resolved.write_text(content)
            with self.assertRaisesRegex(ValueError,'configuration mismatch'):
                sw.validate_configuration(recipe,resolved)

    def test_cache_checks_content_not_manifest_paths(self):
        record=self.firmware_cache()
        for entry in record['artifacts'].values():entry['path']='/unused/recorded/path'
        (self.path/'build.json').write_text(json.dumps(record))
        sw.validate_cache('opensbi',self.path,self.cfg)
        (self.path/'fw_jump.bin').write_bytes(b'corrupt')
        with self.assertRaisesRegex(ValueError,'artifact mismatch'):
            sw.validate_cache('opensbi',self.path,self.cfg)

    def test_wrong_pin_and_load_map(self):
        for field,value in [('commit','wrong'),('flags',{}),('patches',{}),('patched_source_sha256','')]:
            record=self.firmware_cache();record[field]=value
            (self.path/'build.json').write_text(json.dumps(record))
            with self.assertRaises(ValueError):sw.validate_cache('opensbi',self.path,self.cfg)

    def test_no_output_outside_workdir(self):
        with self.assertRaisesRegex(ValueError,'workdir'):sw.output_path(sw.PROJECT/'sw')

    def test_invalid_build_concurrency(self):
        with self.assertRaisesRegex(ValueError,'jobs'):
            sw.build('buildroot',self.path,self.cfg,3,1,'unused')

    def assert_no_mutation(self, action):
        # Intercept all helper mutation gateways. Fixtures are entirely local;
        # rejection must precede even an otherwise harmless mkdir or tool run.
        with ExitStack() as stack:
            guards = [stack.enter_context(mock.patch.object(obj, name,
                      side_effect=AssertionError('mutation reached before rejection')))
                      for obj, name in ((Path, 'mkdir'), (Path, 'write_text'),
                                        (Path, 'write_bytes'), (sw.shutil, 'copyfile'),
                                        (sw, 'run'), (sw.subprocess, 'Popen'))]
            with self.assertRaisesRegex(ValueError, 'output'):
                action()
            for guard in guards:
                guard.assert_not_called()

    def test_action_destinations_rejected_before_any_mutation(self):
        self.firmware_cache()
        victim = self.path/'victim'
        victim.mkdir()
        (victim/'sentinel').write_bytes(b'unchanged')
        actions = {
            'import': lambda out: sw.import_cache('opensbi', self.path, out, self.cfg),
            'build': lambda out: sw.build('opensbi', out, self.cfg, 2, 1, 'unused'),
            'buildroot': lambda out: sw.build('buildroot', out, self.cfg, 2, 1, 'unused'),
        }
        paths = {
            'import': ['opensbi', 'opensbi/fw_jump.bin', 'opensbi/fw_jump.elf', 'opensbi/build.json'],
            'build': ['opensbi', 'opensbi-source', 'opensbi-build', 'downloads',
                      'opensbi-fetch.log', 'opensbi-build.log', 'opensbi/build.json',
                      'opensbi-build/platform/generic/firmware/fw_jump.bin'],
            'buildroot': ['buildroot', 'buildroot-source', 'buildroot-build', 'downloads',
                          'buildroot-configure.log', 'buildroot/Image', 'buildroot/manifest.json',
                          'buildroot-build/.config', 'buildroot-build/images/Image'],
        }
        for action, relatives in paths.items():
            for relative in relatives:
                for target in (victim, victim/'sentinel', victim/'missing'):
                    with self.subTest(action=action, path=relative, target=target.name):
                        with tempfile.TemporaryDirectory(dir=self.path) as temp:
                            out = Path(temp)/'out'
                            node = out/relative
                            node.parent.mkdir(parents=True)
                            node.symlink_to(target)
                            self.assert_no_mutation(lambda: actions[action](out))
        self.assertEqual((victim/'sentinel').read_bytes(), b'unchanged')
        self.assertEqual(sorted(p.name for p in victim.iterdir()), ['sentinel'])

    def test_non_directory_ancestors_and_directory_leaves(self):
        self.firmware_cache()
        for relative, directory in [('opensbi', False), ('opensbi/build.json', True)]:
            with tempfile.TemporaryDirectory(dir=self.path) as temp:
                out = Path(temp)/'out'; node = out/relative
                node.parent.mkdir(parents=True)
                if directory: node.mkdir()
                else: node.write_bytes(b'file is not a directory')
                self.assert_no_mutation(lambda: sw.import_cache('opensbi', self.path, out, self.cfg))
        out = self.path/'ancestor';out.write_bytes(b'not a directory')
        self.assert_no_mutation(lambda: sw.import_cache('opensbi', self.path, out/'new', self.cfg))

    def test_build_tree_escape_and_safe_internal_link(self):
        out=self.path/'out'; tree=out/'opensbi-build';tree.mkdir(parents=True)
        victim=self.path/'victim';victim.mkdir()
        link=tree/'nested';link.symlink_to(victim, target_is_directory=True)
        self.assert_no_mutation(lambda: sw.build('opensbi',out,self.cfg,2,1,'unused'))
        link.unlink();local=tree/'local';local.mkdir();link.symlink_to(local,target_is_directory=True)
        self.assertEqual(sw.preflight_output(out,'build','opensbi'),out)

    def test_cli_rejects_child_escape_without_creating_output(self):
        self.firmware_cache()
        out=self.path/'out';out.mkdir()
        (out/'opensbi').symlink_to(self.path, target_is_directory=True)
        args=['linux_software.py','import-cache','--kind','opensbi','--source',str(self.path),'--output',str(out)]
        with mock.patch('sys.argv',args), mock.patch.object(sw.shutil,'copyfile') as copy, \
                mock.patch.object(Path,'mkdir') as mkdir, redirect_stderr(io.StringIO()):
            self.assertEqual(sw.main(),1)
            copy.assert_not_called();mkdir.assert_not_called()

    def test_valid_local_import_and_readonly_preflight(self):
        self.firmware_cache();out=self.path/'new'/'output'
        self.assertEqual(sw.preflight_output(out,'import-cache','opensbi'),out)
        self.assertFalse(out.exists())
        sw.import_cache('opensbi',self.path,out,self.cfg)
        sw.validate_cache('opensbi',out/'opensbi',self.cfg)
        # A populated output is never reused, not even for the identical cache.
        with self.assertRaisesRegex(ValueError,'never reused'):
            sw.import_cache('opensbi',out/'opensbi',out,self.cfg)

    def test_transitive_alias_escapes_rejected_before_mutation(self):
        # Both alias escapes: another ignored subtree and outside workdir.
        # Neither target is ever written; the tracked-source path is only a
        # symlink destination. All created links/fixtures belong to this test.
        victim=self.path/'victim';victim.mkdir()
        (victim/'sentinel').write_bytes(b'unchanged')
        for kind in ('opensbi','buildroot'):
            for target in (victim, sw.PROJECT):
                with self.subTest(kind=kind,target=target), tempfile.TemporaryDirectory(dir=self.path) as temp:
                    out=Path(temp)/'output';build=out/(kind+'-build')
                    build.mkdir(parents=True)
                    aux=out/'aux';aux.mkdir()
                    more=out/'elsewhere';more.mkdir()
                    (build/'target').symlink_to(aux,target_is_directory=True)
                    (aux/'nested').symlink_to(more,target_is_directory=True)
                    (more/'etc').symlink_to(target,target_is_directory=True)
                    self.assert_no_mutation(lambda: sw.build(kind,out,self.cfg,2,1,'unused'))
        self.assertEqual((victim/'sentinel').read_bytes(),b'unchanged')
        self.assertEqual(sorted(p.name for p in victim.iterdir()),['sentinel'])

    def test_safe_aliases_and_directory_cycles_checked_once(self):
        out=self.path/'output';build=out/'buildroot-build';build.mkdir(parents=True)
        aux=out/'aux';aux.mkdir();nested=aux/'nested';nested.mkdir()
        (nested/'payload').write_bytes(b'local')
        (build/'target').symlink_to(aux,target_is_directory=True)
        (build/'same-target').symlink_to(aux,target_is_directory=True)
        (aux/'file-alias').symlink_to(nested/'payload')
        (nested/'back').symlink_to(build,target_is_directory=True)
        (nested/'self-directory').symlink_to(nested,target_is_directory=True)
        (build/'directory-chain').symlink_to(build/'target',target_is_directory=True)
        seen={};iterate=Path.iterdir
        def once(path):
            seen[path]=seen.get(path,0)+1
            self.assertEqual(seen[path],1,'directory revisited through a cycle')
            return iterate(path)
        with mock.patch.object(Path,'iterdir',once), mock.patch.object(sw,'run') as run:
            self.assertEqual(sw.preflight_output(out,'build','buildroot',self.cfg),out)
            run.assert_not_called()
        self.assertEqual(set(seen),{build,aux,nested})

    def test_uncheckable_aliases_and_reachable_special_files(self):
        for case in ('dangling','self-loop','two-link-loop','fifo'):
            with self.subTest(case=case), tempfile.TemporaryDirectory(dir=self.path) as temp:
                out=Path(temp)/'output';build=out/'opensbi-build';build.mkdir(parents=True)
                aux=out/'not-a-walk-root';aux.mkdir()
                (build/'target').symlink_to(aux,target_is_directory=True)
                link=aux/'entry'
                if case=='dangling':link.symlink_to(aux/'absent')
                elif case=='self-loop':link.symlink_to(link)
                elif case=='two-link-loop':
                    link.symlink_to(aux/'other');(aux/'other').symlink_to(link)
                else:os.mkfifo(link)
                self.assert_no_mutation(lambda: sw.build('opensbi',out,self.cfg,2,1,'unused'))


class RelayPackageTests(unittest.TestCase):
    """The image ships the console relay: the Buildroot package compiles the staged sources
    with the console's exact argv, so its bytes equal the host-side relay build."""
    MK = sw.RECIPE/'package/n2l-relay/n2l-relay.mk'

    def setUp(self):
        parent=sw.ROOT/'workdir/unit-tests';parent.mkdir(parents=True,exist_ok=True)
        self.temp=tempfile.TemporaryDirectory(dir=parent);self.addCleanup(self.temp.cleanup)
        self.path=Path(self.temp.name)

    def test_package_argv_equals_the_console_relay_build(self):
        text=self.MK.read_text()
        flags=[line.split('=',1)[1].strip() for line in text.splitlines() if line.startswith('N2L_RELAY_CFLAGS =')]
        self.assertEqual(flags,[' '.join(relay.FLAGS)])
        block=text.split('N2L_RELAY_SOURCES =',1)[1].split('\n\n',1)[0]
        sources=[part.strip() for part in block.replace('\\\n',' ').split() if part.strip()]
        self.assertEqual(tuple(sources),relay.SOURCES)
        self.assertIn('$(TARGET_STRIP) --strip-debug',text)
        self.assertIn('-I$(@D)/headers -I$(@D)/src/nand2linux/sw/workbench',text)
        defconfig=(sw.RECIPE/'configs/nand2linux_defconfig').read_text()
        self.assertIn('BR2_PACKAGE_N2L_RELAY=y',defconfig)
        self.assertIn('BR2_STRIP_EXCLUDE_FILES="n2l-relay"',defconfig)
        inittab=(sw.RECIPE/'rootfs_overlay/etc/inittab').read_text()
        self.assertIn('::sysinit:/bin/cp /usr/bin/n2l-relay '+relay.GUEST_PATH+'\n',inittab)
        self.assertIn('::sysinit:/bin/mkdir -p '+relay.GUEST_PATH.rsplit('/',1)[0]+'\n',inittab)

    def test_staged_sources_are_exact_copies_with_generated_headers(self):
        record=sw.stage_relay_sources(self.path)
        staged=self.path/'relay-source'
        self.assertEqual(set(record['sources']),set(relay.SOURCES+relay.HEADERS))
        for rel,digest in record['sources'].items():
            self.assertEqual((staged/rel).read_bytes(),(sw.ROOT/rel).read_bytes())
            self.assertEqual(sw.sha(staged/rel),digest)
        self.assertEqual(set(record['generated']),set(relay.generated_headers()))
        for name in record['generated']:
            self.assertEqual((staged/'headers'/name).read_text(),relay.generated_headers()[name])
        self.assertEqual(record['flags'],list(relay.FLAGS))
        self.assertEqual(json.loads((staged/'relay-sources.json').read_text()),record)
        with self.assertRaisesRegex(ValueError,'fresh output'):
            sw.stage_relay_sources(self.path)   # never reused or deleted

    def test_relay_artifact_is_required_by_the_cache_contract(self):
        names=['Image','vmlinux','rootfs.cpio','linux.config','buildroot.config','manifest.json','n2l-relay','n2l-hostd']
        (self.path/'buildroot').mkdir()
        for name in names:(self.path/'buildroot'/name).write_bytes(b'x')
        with self.assertRaisesRegex(ValueError,'owned'):
            sw.preflight_output(self.path,'import-cache','buildroot',sw.config())


class HostdPackageTests(unittest.TestCase):
    """The image ships the host drop daemon: the Buildroot package compiles the staged
    sources with the argv n2l_hostd_build.py names; the kernel gets the n2l-hostwin driver;
    inittab mounts /host and respawns the daemon."""
    MK = sw.RECIPE/'package/n2l-hostd/n2l-hostd.mk'

    def setUp(self):
        parent=sw.ROOT/'workdir/unit-tests';parent.mkdir(parents=True,exist_ok=True)
        self.temp=tempfile.TemporaryDirectory(dir=parent);self.addCleanup(self.temp.cleanup)
        self.path=Path(self.temp.name)

    def test_package_argv_equals_the_build_facts(self):
        text=self.MK.read_text()
        flags=[line.split('=',1)[1].strip() for line in text.splitlines() if line.startswith('N2L_HOSTD_CFLAGS =')]
        self.assertEqual(flags,[' '.join(hostd.FLAGS)])
        block=text.split('N2L_HOSTD_SOURCES =',1)[1].split('\n\n',1)[0]
        sources=[part.strip() for part in block.replace('\\\n',' ').split() if part.strip()]
        self.assertEqual(tuple(sources),hostd.SOURCES)
        self.assertIn('-I$(@D)/'+hostd.INCLUDE_DIR,text)
        self.assertIn('$(TARGET_DIR)'+hostd.IMAGE_PATH,text)
        for relative in hostd.SOURCES+hostd.HEADERS+(hostd.TEST_SOURCE,):
            self.assertTrue((sw.ROOT/relative).is_file(),relative)

    def test_recipe_enables_driver_daemon_and_host_mount(self):
        defconfig=(sw.RECIPE/'configs/nand2linux_defconfig').read_text()
        for line in ('BR2_PACKAGE_N2L_HOSTWIN=y','BR2_LINUX_KERNEL_EXT_N2L_HOSTWIN=y','BR2_PACKAGE_N2L_HOSTD=y'):
            self.assertIn(line+'\n',defconfig)
        self.assertEqual(sw.config_values(sw.RECIPE/'linux.config').get('CONFIG_N2L_HOSTWIN'),'y')
        self.assertEqual(sw.config_values(sw.RECIPE/'linux.config').get('CONFIG_TMPFS'),'y')
        inittab=(sw.RECIPE/'rootfs_overlay/etc/inittab').read_text()
        self.assertIn('::sysinit:/bin/mkdir -p /host '+hostd.ROOT+'\n',inittab)
        self.assertIn('::sysinit:/bin/mount -t tmpfs -o size=4m,mode=0755 tmpfs '+hostd.ROOT+'\n',inittab)
        self.assertIn('::respawn:/bin/sh -c "'+hostd.IMAGE_PATH+' </dev/null >/run/n2l-hostd.log 2>&1"\n',inittab)
        self.assertLess(inittab.index('tmpfs '+hostd.ROOT),inittab.index('::respawn:/bin/sh -c'))
        for command in ('mount -o bind /.host-rw /host', 'mount -o remount,bind,ro,noexec /host'):
            self.assertIn(command, inittab)
            self.assertLess(inittab.index(command), inittab.index('::respawn:/bin/sh -c'))
        daemon=(sw.ROOT/hostd.SOURCES[0]).read_text()
        self.assertIn('view.st_dev!=root.st_dev||view.st_ino!=root.st_ino', daemon)
        self.assertIn('(ro.f_flag&(ST_RDONLY|ST_NOEXEC))!=(ST_RDONLY|ST_NOEXEC)', daemon)
        self.assertLess(daemon.index('readonly,noexec /host'), daemon.index('int fd=open(HOSTD_DEVICE'))
        for name in ('n2l-hostwin','n2l-hostd'):
            self.assertIn(f'package/{name}/Config.in"',(sw.RECIPE/'Config.in').read_text())
        self.assertIn('LINUX_EXTENSIONS += n2l-hostwin',(sw.RECIPE/'linux/linux-ext-n2l-hostwin.mk').read_text())
        self.assertIn('config BR2_LINUX_KERNEL_EXT_N2L_HOSTWIN',(sw.RECIPE/'linux/Config.ext.in').read_text())
        driver=(sw.RECIPE/'package/n2l-hostwin/src/n2l_hostwin.c').read_text()
        self.assertIn('"nand2linux,host-mailbox"',driver)
        self.assertIn('"nand2linux,window"',driver)
        self.assertEqual(driver.count('hw->misc.name = "n2l_hostwin"'),1)

    def test_staged_sources_are_exact_copies(self):
        record=sw.stage_hostd_sources(self.path)
        staged=self.path/'hostd-source'
        self.assertEqual(set(record['sources']),set(hostd.SOURCES+hostd.HEADERS))
        for rel,digest in record['sources'].items():
            self.assertEqual((staged/rel).read_bytes(),(sw.ROOT/rel).read_bytes())
            self.assertEqual(sw.sha(staged/rel),digest)
        self.assertEqual(set(record['generated']),set(hostd.generated_headers()))
        for name,text in hostd.generated_headers().items():
            self.assertEqual((staged/'headers'/name).read_text(),text)
            self.assertEqual(sw.sha(staged/'headers'/name),record['generated'][name])
        self.assertEqual(record['flags'],list(hostd.FLAGS))
        self.assertEqual(json.loads((staged/'hostd-sources.json').read_text()),record)
        with self.assertRaisesRegex(ValueError,'fresh output'):
            sw.stage_hostd_sources(self.path)   # never reused or deleted
