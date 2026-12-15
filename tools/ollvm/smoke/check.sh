#!/bin/sh
set -eu
cd "$TMPDIR"
src=${SMOKE_SOURCE:-/source/tools/ollvm/smoke/hello.c}
wrapper="$OLLVM_HOME/bin/clang-ollvm"
export LLVM_OBF_SEED=0123456789ABCDEF0123456789ABCDEF
"$LLVM_HOME/bin/clang" "$@" -O1 -S -emit-llvm "$src" -o plain.ll
export LLVM_OBF_SCALAROPTIMIZERLATE_PASSES=flattening,bogus,substitution
export LLVM_OBF_OPTIMIZERLASTEP_PASSES=string-encryption
"$wrapper" "$@" -O1 -S -emit-llvm "$src" -o plugin.ll
grep -Fq 'AIDE LLVM smoke passed' plain.ll
if grep -Fq 'AIDE LLVM smoke passed' plugin.ll; then
  echo 'String pass left the smoke literal unchanged' >&2
  exit 1
fi
grep -Fq '@llvm.global_ctors' plugin.ll
before=$(grep -Ec '^[[:space:]]*(br|switch) ' plain.ll)
after=$(grep -Ec '^[[:space:]]*(br|switch) ' plugin.ll)
echo "IR branches: $before -> $after"
test "$after" -gt "$before"
"$wrapper" "$@" -fuse-ld=lld -O1 "$src" -o hello-ollvm
./hello-ollvm
