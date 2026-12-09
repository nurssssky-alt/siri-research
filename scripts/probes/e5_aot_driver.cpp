// Call the Espresso AOT compiler driver from the command line.
//
// `Espresso::AOT::AOTCompilerDriver::Run` is exported by
// `Espresso.framework/Versions/A/Espresso` on macOS 26 and by the same dylib
// inside an iOS simulator runtime, but it has no public header. The class is
// private, so the object is constructed through its exported constructor into
// a raw buffer and `Run` is called through a function pointer with the
// documented signature `Run(int, char**, std::ostream&) const`.
//
// The host build answers `--query-e5-platforms` and compiles ML Programs for
// any listed target. Compilation that needs the ANE backend only works on
// hardware with a Neural Engine; without one every segment is lowered to BNNS.
//
// Usage: e5_aot_driver <path-to-Espresso-dylib> <AOT compiler arguments...>

#include <dlfcn.h>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <iostream>

namespace {

const char *kCtor =
    "_ZN8Espresso3AOT17AOTCompilerDriverC1Ev";
const char *kRun =
    "_ZNK8Espresso3AOT17AOTCompilerDriver3RunEiPPcRNSt3__113basic_ostream"
    "IcNS4_11char_traitsIcEEEE";

typedef void (*CtorFn)(void *);
typedef void (*RunFn)(const void *, int, char **, std::ostream &);

}  // namespace

int main(int argc, char **argv) {
  if (argc < 2) {
    std::fprintf(stderr, "usage: %s <Espresso dylib> <aot args...>\n", argv[0]);
    return 2;
  }

  void *handle = dlopen(argv[1], RTLD_NOW | RTLD_LOCAL);
  if (handle == nullptr) {
    std::fprintf(stderr, "dlopen: %s\n", dlerror());
    return 3;
  }

  CtorFn construct = reinterpret_cast<CtorFn>(dlsym(handle, kCtor));
  RunFn run = reinterpret_cast<RunFn>(dlsym(handle, kRun));
  if (construct == nullptr || run == nullptr) {
    std::fprintf(stderr, "missing symbol: %s\n",
                 construct == nullptr ? kCtor : kRun);
    return 4;
  }

  // The driver object is a few hundred bytes; keep generous slack and align.
  void *storage = std::calloc(1, 1 << 16);
  if (storage == nullptr) {
    return 5;
  }
  construct(storage);
  run(storage, argc - 1, argv + 1, std::cout);
  std::cout.flush();
  return 0;
}
