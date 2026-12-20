// Optional little-endian IFM1 validator. Python has already checked the
// header, counts and CRC. Keep all input read-only, even on failure.
#include <stdint.h>
#include <string.h>

#ifdef _WIN32
#define IFSEE_API __declspec(dllexport)
#else
#define IFSEE_API __attribute__((visibility("default")))
#endif

// A Python bytes buffer need not be aligned for a double or uint32_t.
template<class T> static T read_value(const char* p) noexcept {
    T value;
    memcpy(&value, p, sizeof value);
    return value;
}

extern "C" IFSEE_API int ifsee_validate_ifm1(const char* data, size_t bytes, size_t points) noexcept {
    if (!data || bytes < 16 || points < 3 || points > (bytes - 16) / 24) return 0;
    const char* indices = data + 16 + points * 24;
    const char* end = data + bytes;
    if (indices == end || (end - indices) % 12) return 0;
    for (const char* p = data + 16; p != indices; p += 8) {
        const double n = read_value<double>(p);
        if (!(n >= -2.e9 && n <= 2.e9)) return 0;  // Reject NaN and both infinities.
    }
    for (const char* p = indices; p != end; p += 4)
        if (read_value<uint32_t>(p) >= points) return 0;
    return 1;
}
