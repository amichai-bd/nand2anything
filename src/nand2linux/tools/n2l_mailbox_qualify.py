"""Cross-compile mailbox driver, daemon and changed relay from exact sources.

Uses a private copied kernel cache. Records commands, SDK/source/generated-header
hashes and artifact hashes; does not build an Image or touch devices.
"""
import argparse
import hashlib
import json
import re
from pathlib import Path
import subprocess
import time
from . import n2l_hostd_build as hostd, n2l_console_relay as relay, n2l_workbench as wb

ROOT = Path(__file__).resolve().parents[3]


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def qualify(output, sdk_manifest, kernel_cache):
    output = output.resolve()
    if not output.is_relative_to(ROOT/'workdir') or output.exists():
        raise ValueError('fresh output below this checkout workdir required')
    output.mkdir(parents=True)
    sdk = wb.verify_sdk(sdk_manifest.resolve())
    compiler = sdk.root/sdk.roles['compiler']
    env = dict(PATH=str(sdk.root/'bin')+':/usr/bin:/bin', LC_ALL='C', TZ='UTC',
               KBUILD_BUILD_VERSION='1', KBUILD_BUILD_USER='buildroot', KBUILD_BUILD_HOST='buildroot',
               KBUILD_BUILD_TIMESTAMP='Thu Jan 1 00:00:00 UTC 1970')
    manifest = dict(sdk_manifest_sha256=sha(sdk_manifest), sdk_identity=sdk.identity,
                    commands=[], sources={}, generated={}, artifacts={},
                    kernel_cache=str(kernel_cache.resolve()),
                    kernel_config_sha256=sha(kernel_cache/'.config'),
                    kernel_makefile_sha256=sha(kernel_cache/'Makefile'))

    def save():
        (output/'provenance.json').write_text(json.dumps(manifest, indent=2)+'\n')

    def run(name, argv, cwd=ROOT, timeout=60):
        entry=dict(name=name,argv=list(map(str,argv)),cwd=str(cwd),timeout=timeout)
        manifest['commands'].append(entry);save();start=time.monotonic()
        with (output/(name+'.log')).open('wb') as log:
            result=subprocess.run(entry['argv'],cwd=cwd,env=env,stdout=log,stderr=subprocess.STDOUT,timeout=timeout)
        entry.update(returncode=result.returncode,elapsed=time.monotonic()-start);save()
        if result.returncode or 'warning:' in (output/(name+'.log')).read_text(errors='replace'):
            raise RuntimeError(name+' failed or emitted a warning; inspect log')

    sources=set(hostd.SOURCES+hostd.HEADERS+relay.SOURCES+relay.HEADERS)
    extension=ROOT/'src/nand2linux/sw/linux/buildroot/package/n2l-hostwin/src'
    sources.update(str(p.relative_to(ROOT)) for p in extension.iterdir() if p.is_file())
    for name in sorted(sources):
        manifest['sources'][name]=sha(ROOT/name)
    for name,text in hostd.generated_headers().items():
        (output/name).write_text(text);manifest['generated'][name]=sha(output/name)
    manifest['compiler_sha256']=sha(compiler.resolve())
    run('compiler',[compiler,'--version'])
    includes=['-I'+str(output),'-I'+str(ROOT/hostd.INCLUDE_DIR)]
    run('daemon',[compiler,*hostd.FLAGS,*includes,*[ROOT/p for p in hostd.SOURCES],'-o',output/'n2l-hostd'])
    run('relay',[compiler,*relay.FLAGS,*includes,*[ROOT/p for p in relay.SOURCES],'-o',output/'n2l-relay'])
    kernel=output/'linux';kernel.mkdir()
    run('copy-kernel',['cp','-a','--reflink=auto',str(kernel_cache.resolve())+'/.',kernel],timeout=180)
    run('stage-driver',['sh',extension/'prepare-kernel-tree.sh','--linux-dir='+str(kernel)])
    # Invalidate only the copied object; original cache remains untouched.
    (kernel/'drivers/misc/n2l_hostwin.o').unlink(missing_ok=True)
    prefix=str(sdk.root/'bin/riscv32-buildroot-linux-musl-')
    run('driver',['make','-j2','ARCH=riscv','CROSS_COMPILE='+prefix,'HOSTCC=/usr/bin/gcc',
                  'drivers/misc/n2l_hostwin.o'],cwd=kernel,timeout=180)
    for name,path in [('daemon',output/'n2l-hostd'),('relay',output/'n2l-relay'),
                      ('driver',kernel/'drivers/misc/n2l_hostwin.o')]:
        manifest['artifacts'][name]=dict(path=str(path),sha256=sha(path),bytes=path.stat().st_size)
    manifest['resolved_kernel_config_sha256']=sha(kernel/'.config')
    dependency=kernel/'drivers/misc/.n2l_hostwin.o.cmd'
    manifest['kernel_compile_command_sha256']=sha(dependency)
    manifest['kernel_compile_inputs']={}
    for name in sorted(set(re.findall(r'[A-Za-z0-9_./+-]+\.(?:h|c|S)\b',dependency.read_text()))):
        path=kernel/name
        if path.is_file():
            manifest['kernel_compile_inputs'][name]=sha(path)
    (output/'driver-command.txt').write_text(dependency.read_text())
    run('elf',['file',output/'n2l-hostd',output/'n2l-relay',kernel/'drivers/misc/n2l_hostwin.o'])
    save()
    return output/'provenance.json'


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--sdk-manifest',type=Path,required=True)
    parser.add_argument('--kernel-cache',type=Path,required=True)
    args=parser.parse_args()
    print(qualify(args.output,args.sdk_manifest,args.kernel_cache))


if __name__=='__main__':
    main()
