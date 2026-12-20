#!/bin/sh
# Linux host. Run build_ptx.py first, then pass the same output directory.
# Optional third argument is a Zig 0.13 executable for Windows cross compilation.
set -eu
out=${1:?Specify the build directory containing convert_ptx.h}
include=${2:?Specify the CUDA 11.8 include directory containing cuda.h}
src="$(dirname "$0")/driver.cpp"
set_flags='-std=c++17 -O3 -g0 -fno-exceptions -fno-rtti -Wall -Wextra -Werror'
g++ $set_flags -I"$out" -isystem "$include" -shared -fPIC -fvisibility=hidden \
    "$src" -o "$out/ifsee_convert.so" -ldl
[ "$#" -ge 3 ] || exit 0
zig=$3
printf '%s\n' 'LIBRARY KERNEL32.dll' EXPORTS LoadLibraryExW GetProcAddress FreeLibrary >"$out/kernel32.def"
"$zig" lld-link /lib "/def:$out/kernel32.def" /machine:x64 "/out:$out/kernel32.lib"
"$zig" c++ -target x86_64-windows-gnu $set_flags -I"$out" -isystem "$include" \
    -c "$src" -o "$out/driver.obj"
"$zig" lld-link /dll /noentry /nodefaultlib /machine:x64 /timestamp:0 \
    "/out:$out/ifsee_convert.dll" "$out/driver.obj" "$out/kernel32.lib"
