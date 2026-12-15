"""EShard branch selection and build-only adaptations for released LLVM ABIs."""

import re
import shutil
from pathlib import Path

from .archive import extract_ndk, sha256_file
from .upstream import CONFIG, _download, api

PLUGIN = CONFIG['ollvm']


def branches(major):
    if major < PLUGIN['minimum_llvm_major']:
        return []
    # InsertPosition changed in LLVM 19. Older passes need the pre-19 APIs.
    if major < 19:
        return [PLUGIN['legacy_branch'], PLUGIN['branch']]
    return [PLUGIN['branch']]


def heads():
    repo = PLUGIN['repository']
    return {branch: api(f'repos/{repo}/commits/{branch}')['sha']
            for branch in (PLUGIN['branch'], PLUGIN['legacy_branch'])}


def supported_major(latest):
    confirmed = PLUGIN['confirmed_major']
    if latest <= confirmed:
        return confirmed
    # Require explicit upstream evidence before attempting a new ABI. Use
    # commit subjects, not arbitrary references to version numbers in bodies.
    commits = api(f"repos/{PLUGIN['repository']}/commits?sha={PLUGIN['branch']}&per_page=100")
    for entry in commits:
        match = re.match(r'upgrade:\s*\(llvm (\d+)\)', entry['commit']['message'], re.I)
        if match:
            confirmed = max(confirmed, int(match[1]))
    return confirmed


def verify_license(source):
    license_path = source / 'LICENSE-OBFUSCATOR.TXT'
    if not license_path.is_file() or sha256_file(license_path) != PLUGIN['license_sha256']:
        raise RuntimeError('EShard license missing or changed, review required before redistribution')


def _replace(path, before, after):
    text = path.read_text('utf-8')
    if text.count(before) != 1:
        raise RuntimeError(f'unsupported upstream layout in {path.name}: expected {before!r}')
    path.write_text(text.replace(before, after), 'utf-8')


def adapt(source: Path, major: int, supplement: Path | None = None):
    verify_license(source)
    if major >= 19:
        return
    verify_license(supplement)
    # Keep classic function passes, use main's registration, arm64 support,
    # corrected split bound and string pass. Both tarballs are authenticated.
    for name in ('Plugin.cpp', 'CMakeLists.txt', 'utils/CryptoUtils.h', 'split/SplitBasicBlocks.cpp'):
        shutil.copyfile(supplement / name, source / name)
    shutil.copytree(supplement / 'string', source / 'string', dirs_exist_ok=True)
    entry = source / 'Plugin.cpp'
    if major < 14:
        _replace(entry, '#include "llvm/Passes/OptimizationLevel.h"', '')
        _replace(entry, 'namespace llvm {', 'namespace llvm {\nusing OptimizationLevel = PassBuilder::OptimizationLevel;')
    if major < 13:
        _replace(entry, 'SmallVector<StringRef> passes;', 'SmallVector<StringRef, 8> passes;')
        flatten = source / 'flattening/Flattening.cpp'
        _replace(flatten, '#include "llvm/Transforms/Utils/LowerSwitch.h"',
                 '#if __has_include("llvm/Transforms/Utils/LowerSwitch.h")\n'
                 '#include "llvm/Transforms/Utils/LowerSwitch.h"\n#else\n'
                 '#include "llvm/Transforms/Utils.h"\n#endif')
    if major < 12:
        flatten = source / 'flattening/Flattening.cpp'
        _replace(flatten, '#include "llvm/IR/PassManager.h"',
                 '#include "llvm/IR/PassManager.h"\n#include "llvm/IR/LegacyPassManager.h"')
        _replace(flatten, 'analysis.intersect(LowerSwitchPass().run(F, AM));',
                 'legacy::FunctionPassManager lower(F.getParent());\n'
                 '  lower.add(createLowerSwitchPass());\n'
                 '  lower.doInitialization();\n'
                 '  if (lower.run(F)) {\n'
                 '    AM.invalidate(F, PreservedAnalyses::none());\n'
                 '    analysis = PreservedAnalyses::none();\n'
                 '  }\n'
                 '  lower.doFinalization();')
    if major < 11:
        # OptimizerLast on 9/10 is function-only. Use the module callback.
        anchor = 'addPassesFromEnvVar(MPM, EnvVarPrefix + "PIPELINESTART_PASSES");'
        _replace(entry, anchor, anchor + '\n          addPassesFromEnvVar(MPM, EnvVarPrefix + "OPTIMIZERLASTEP_PASSES");')


def generator_ndk(major, work, ndk):
    if major >= 19:
        return ndk
    # New LLVM can read older bitcode. The reverse fails for opaque pointers,
    # newer attributes, etc. Use Google's LLVM 9 host compiler for 9–18.
    name = 'android-ndk-r21e-linux-x86_64.zip'
    archive = work / 'downloads' / name
    digest = _download('https://dl.google.com/android/repository/' + name, archive, 1190670072)
    if digest['sha1'] != 'c3ebc83c96a4d7f539bd72c241b2be9dcd29bda9':
        raise RuntimeError('NDK r21e SHA-1 differs from repository2-3.xml')
    root = extract_ndk(archive, work / 'generator-ndk', 'android-ndk-r21e')
    if not re.search(r'(?m)^Pkg\.Revision\s*=\s*21\.4\.7075529\s*$', (root / 'source.properties').read_text()):
        raise RuntimeError('NDK r21e revision mismatch')
    return root
