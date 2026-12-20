// Optional IFC conversion backend for one serial worker. The NVIDIA driver
// is loaded only on the first requested GPU conversion. No CUDA runtime.
#include <cuda.h>
#include <stdint.h>
#include <string.h>
#include "convert_ptx.h"

#ifdef _WIN32
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#define IFSEE_API extern "C" __declspec(dllexport)
#else
#include <dlfcn.h>
#define IFSEE_API extern "C" __attribute__((visibility("default")))
#endif

namespace {
static_assert(sizeof(void*) == 8 && sizeof(CUdeviceptr) == 8, "64-bit worker required");

// Pin ABI versions and use NVIDIA's declarations to type each dynamic call.
#define DRIVER_FUNCTIONS(F) \
    F(cuInit) F(cuDeviceGet) F(cuCtxCreate_v2) F(cuCtxDestroy_v2) \
    F(cuCtxPushCurrent_v2) F(cuCtxPopCurrent_v2) F(cuModuleLoadData) \
    F(cuModuleGetFunction) F(cuMemAlloc_v2) F(cuMemcpyHtoD_v2) \
    F(cuMemcpyDtoH_v2) F(cuLaunchKernel)

#define CHECK(call) do { CUresult rc = (call); if (rc != CUDA_SUCCESS) return rc; } while (0)

struct Driver {
#ifdef _WIN32
    HMODULE library;
#else
    void* library;
#endif
#define DECLARE(name) decltype(&::name) name;
    DRIVER_FUNCTIONS(DECLARE)
#undef DECLARE

    CUcontext context;
    CUfunction kernel;
    CUdeviceptr buffer;
    static constexpr size_t chunk = 16 * 1024 * 1024;

    int enter() {
        if (context) return cuCtxPushCurrent_v2(context);
#ifdef _WIN32
        library = LoadLibraryExW(L"nvcuda.dll", nullptr, LOAD_LIBRARY_SEARCH_SYSTEM32);
        auto symbol = GetProcAddress;
#else
        library = dlopen("libcuda.so.1", RTLD_NOW | RTLD_LOCAL);
        auto symbol = dlsym;
#endif
        if (!library) return -2;
#define BIND(name) name = reinterpret_cast<decltype(name)>(symbol(library, #name)); if (!name) return -2;
        DRIVER_FUNCTIONS(BIND)
#undef BIND
        CUdevice device;
        CUmodule module;
        CHECK(cuInit(0));
        CHECK(cuDeviceGet(&device, 0));
        CHECK(cuCtxCreate_v2(&context, CU_CTX_SCHED_BLOCKING_SYNC, device));
        CHECK(cuModuleLoadData(&module, kPtx));
        CHECK(cuModuleGetFunction(&kernel, module, "ifsee_convert"));
        CHECK(cuMemAlloc_v2(&buffer, 2 * chunk + sizeof(uint32_t)));
        return 0;
    }

    void close() {
        // Destroying our own context releases its module and buffers, including
        // after a failed allocation or a failed kernel launch.
        if (context) cuCtxDestroy_v2(context);
        context = nullptr;
        if (!library) return;
#ifdef _WIN32
        FreeLibrary(library);
#else
        dlclose(library);
#endif
        library = nullptr;
    }

    int convert(const char* xyz, uint32_t points, const char* indices, uint32_t count, uint32_t* out) {
        CUdeviceptr faces = buffer + chunk, flag = faces + chunk;
        uint32_t bad = 0, remaining = points * 3;
        CHECK(cuMemcpyHtoD_v2(flag, &bad, sizeof bad));
        while (remaining || count) {
            uint32_t nv = remaining > chunk/8 ? chunk/8 : remaining;
            uint32_t ni = count > chunk/4 ? chunk/4 : count;
            if (nv) CHECK(cuMemcpyHtoD_v2(buffer, xyz, nv * 8));
            if (ni) CHECK(cuMemcpyHtoD_v2(faces, indices, ni * 4));
            void* args[] = {&buffer, &nv, &faces, &ni, &points, &flag};
            unsigned blocks = ((nv > ni ? nv : ni) + 255) / 256;
            CHECK(cuLaunchKernel(kernel, blocks, 1, 1, 256, 1, 1, 0, nullptr, args, nullptr));
            if (ni) CHECK(cuMemcpyDtoH_v2(out, faces, ni * 4));
            xyz += nv * 8;
            indices += ni * 4;
            out += ni;
            remaining -= nv;
            count -= ni;
        }
        // Synchronous readback also waits for any coordinate-only tail.
        CHECK(cuMemcpyDtoH_v2(&bad, flag, sizeof bad));
        return bad ? -1 : 0;
    }
} gpu{};
} // namespace

IFSEE_API void ifsee_cuda_close() { gpu.close(); }

// The caller verifies IFM1 header and CRC. On ANY nonzero return discard out.
// -1 invalid mesh, -2 driver unavailable, positive values are CUDA error codes.
IFSEE_API int ifsee_convert_ifm1(const char* data, size_t bytes, size_t points,
                                 uint32_t* out, size_t count, int cuda) {
    if (!data || !out || bytes < 16 || bytes > UINT32_MAX || points < 3 ||
        points > (bytes - 16) / 24 || !count || count % 3 || count > UINT32_MAX/4 ||
        16 + 24*points + 4*count != bytes) return -1;
    const char* xyz = data + 16;
    const char* faces = xyz + points * 24;
    if (cuda) {
        int rc = gpu.enter();
        if (!rc) {
            rc = gpu.convert(xyz, uint32_t(points), faces, uint32_t(count), out);
            CUcontext previous;
            int pop = gpu.cuCtxPopCurrent_v2(&previous);
            if (!rc) rc = pop;
        }
        if (rc) gpu.close();
        return rc;
    }
    // Comparable CPU control. Packed input may be unaligned.
    for (const char* p = xyz; p != faces; p += 8) {
        double n;
        memcpy(&n, p, sizeof n);
        if (!(n >= -2.e9 && n <= 2.e9)) return -1;
    }
    for (size_t i = 0; i < count; ++i) {
        uint32_t index;
        memcpy(&index, faces + i*4, sizeof index);
        if (index >= points) return -1;
        out[i] = index + 1;
    }
    return 0;
}
