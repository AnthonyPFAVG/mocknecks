#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#include <windows.h>
#include <bcrypt.h>

#include <algorithm>
#include <array>
#include <atomic>
#include <bit>
#include <cstddef>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <cwchar>
#include <limits>
#include <vector>

#include "style.hpp"

namespace {

constexpr wchar_t kLogFilename[] = L"\\SMB4-Team-Mock-Neck.log";
constexpr std::array<unsigned char, 32> kGameHash = {
    0xd7, 0x98, 0xe5, 0x58, 0x4c, 0xc7, 0x97, 0x74, 0x6e, 0xd2, 0x65, 0x71, 0x03, 0xf0, 0xbb, 0x8d,
    0x2e, 0x26, 0x3f, 0x7a, 0x2f, 0xe7, 0xfa, 0xd3, 0x92, 0x3e, 0xbe, 0x8a, 0x48, 0xbb, 0x60, 0x49,
};

uintptr_t image_base;

template <typename Fn>
Fn GameFunction(uintptr_t rva) noexcept {
    return std::bit_cast<Fn>(image_base + rva);
}

template <typename T>
bool Read(uintptr_t address, T& value) noexcept {
    SIZE_T count = 0;
    return address && ReadProcessMemory(GetCurrentProcess(), reinterpret_cast<void*>(address),
                                        &value, sizeof(value), &count) && count == sizeof(value);
}

uintptr_t Pointer(uintptr_t address) noexcept {
    uintptr_t value = 0;
    Read(address, value);
    return value;
}

void Log(const char* message) noexcept {
    wchar_t path[MAX_PATH] = {};
    // A launch gets a short diagnostic log outside the installation and save directories.
    const DWORD length = GetTempPathW(_countof(path), path);
    if (length == 0 || length + _countof(kLogFilename) >= _countof(path)) return;
    const DWORD end = path[length - 1] == L'\\' ? length - 1 : length;
    std::memcpy(path + end, kLogFilename, sizeof(kLogFilename));
    const HANDLE log = CreateFileW(path, FILE_APPEND_DATA, FILE_SHARE_READ | FILE_SHARE_WRITE,
                                   nullptr, OPEN_ALWAYS, FILE_ATTRIBUTE_NORMAL, nullptr);
    if (log == INVALID_HANDLE_VALUE) return;
    char line[330];
    const int written = std::snprintf(line, sizeof(line), "[%lu] %s\r\n", GetCurrentProcessId(), message);
    DWORD ignored;
    if (written > 0 && written < static_cast<int>(sizeof(line))) {
        WriteFile(log, line, static_cast<DWORD>(written), &ignored, nullptr);
    }
    CloseHandle(log);
}

struct CallSite {
    uintptr_t rva;
    uint64_t original_word;
    uintptr_t hook;
};

constexpr uintptr_t PatchWordAddress(const CallSite& site) noexcept {
    return (site.rva + 1) & ~uintptr_t{7};
}

uint64_t PatchedWord(const CallSite& site, uintptr_t target) noexcept {
    const auto instruction = image_base + site.rva;
    const auto displacement = static_cast<int64_t>(target) - static_cast<int64_t>(instruction + 5);
    if (displacement < std::numeric_limits<int32_t>::min() || displacement > std::numeric_limits<int32_t>::max()) {
        return 0;
    }
    const auto shift = static_cast<unsigned>((site.rva + 1) & 7) * 8;
    return (site.original_word & ~(uint64_t{0xffffffff} << shift)) |
           (static_cast<uint64_t>(static_cast<uint32_t>(displacement)) << shift);
}

// Each CALL displacement fits in one aligned word. The opcode and adjacent bytes are preserved.
bool SwapWord(uintptr_t address, uint64_t from, uint64_t to, bool& swapped) noexcept {
    auto* word = reinterpret_cast<volatile LONG64*>(address);
    DWORD previous, ignored;
    if (!VirtualProtect(reinterpret_cast<void*>(address), sizeof(*word), PAGE_EXECUTE_READWRITE, &previous)) {
        return false;
    }
    swapped = InterlockedCompareExchange64(word, static_cast<LONG64>(to), static_cast<LONG64>(from)) ==
              static_cast<LONG64>(from);
    const bool restored = VirtualProtect(reinterpret_cast<void*>(address), sizeof(*word), previous, &ignored);
    const bool flushed = !swapped || FlushInstructionCache(GetCurrentProcess(), reinterpret_cast<void*>(address), 8);
    return swapped && restored && flushed;
}

unsigned char* AllocateRelayPage() noexcept {
    using AllocateNear = PVOID (WINAPI *)(HANDLE, PVOID, SIZE_T, ULONG, ULONG, MEM_EXTENDED_PARAMETER*, ULONG);
    const auto alloc = std::bit_cast<AllocateNear>(GetProcAddress(GetModuleHandleW(L"kernelbase.dll"), "VirtualAlloc2"));
    if (!alloc) return nullptr;
    MEM_ADDRESS_REQUIREMENTS range{};
    range.LowestStartingAddress = reinterpret_cast<void*>(image_base);
    range.HighestEndingAddress = reinterpret_cast<void*>(image_base + 0x6fffffff);
    MEM_EXTENDED_PARAMETER parameter{};
    parameter.Type = MemExtendedParameterAddressRequirements;
    parameter.Pointer = &range;
    return static_cast<unsigned char*>(alloc(GetCurrentProcess(), nullptr, 4096, MEM_RESERVE | MEM_COMMIT,
                                            PAGE_READWRITE, &parameter, 1));
}

template <size_t Count>
bool InstallCalls(const std::array<CallSite, Count>& sites) noexcept {
    for (const auto& site : sites) {
        uint8_t opcode;
        uint64_t bytes;
        if (((site.rva + 1) & 7) > 4 || !Read(image_base + site.rva, opcode) || opcode != 0xe8 ||
            !Read(image_base + PatchWordAddress(site), bytes) || bytes != site.original_word) {
            Log("Disabled. A live character call site differs from the supported image.");
            return false;
        }
    }
    constexpr size_t kRelayStride = 16;
    auto* relays = AllocateRelayPage();
    if (!relays) return false;
    std::array<uint64_t, Count> patched{};
    for (size_t i = 0; i < sites.size(); ++i) {
        auto* relay = relays + kRelayStride * i;
        // A RIP-relative indirect tail jump preserves the original CALL argument registers.
        constexpr unsigned char jump[] = {0xff, 0x25, 0, 0, 0, 0};
        std::memcpy(relay, jump, sizeof(jump));
        std::memcpy(relay + sizeof(jump), &sites[i].hook, sizeof(sites[i].hook));
        patched[i] = PatchedWord(sites[i], reinterpret_cast<uintptr_t>(relay));
    }
    DWORD ignored;
    if (std::ranges::find(patched, 0) != patched.end() ||
        !VirtualProtect(relays, 4096, PAGE_EXECUTE_READ, &ignored) ||
        !FlushInstructionCache(GetCurrentProcess(), relays, 4096)) {
        VirtualFree(relays, 0, MEM_RELEASE);
        return false;
    }
    std::array<bool, Count> installed{};
    for (size_t i = 0; i < sites.size(); ++i) {
        const auto address = image_base + PatchWordAddress(sites[i]);
        if (SwapWord(address, sites[i].original_word, patched[i], installed[i])) continue;
        for (size_t j = 0; j <= i; ++j) {
            if (installed[j]) {
                bool restored = false;
                SwapWord(image_base + PatchWordAddress(sites[j]), patched[j], sites[j].original_word, restored);
                if (!restored) Log("Could not restore a call site. Quit SMB4 to discard the process changes.");
            }
        }
        // A thread may already have fetched a relay address. Retain the page until this process exits.
        return false;
    }
    return true;
}

bool MatchesFileHash(const wchar_t* path, const std::array<unsigned char, 32>& expected) noexcept {
    auto file = CreateFileW(path, GENERIC_READ, FILE_SHARE_READ | FILE_SHARE_DELETE,
                            nullptr, OPEN_EXISTING, FILE_FLAG_SEQUENTIAL_SCAN, nullptr);
    if (file == INVALID_HANDLE_VALUE) return false;
    BCRYPT_ALG_HANDLE algorithm = nullptr;
    BCRYPT_HASH_HANDLE hash = nullptr;
    bool ok = BCryptOpenAlgorithmProvider(&algorithm, BCRYPT_SHA256_ALGORITHM, nullptr, 0) >= 0 &&
              BCryptCreateHash(algorithm, &hash, nullptr, 0, nullptr, 0, 0) >= 0;
    unsigned char buffer[65536];
    DWORD read;
    while (ok) {
        ok = ReadFile(file, buffer, sizeof(buffer), &read, nullptr) != 0;
        if (!ok || !read) break;
        ok = BCryptHashData(hash, buffer, read, 0) >= 0;
    }
    std::array<unsigned char, kGameHash.size()> sum{};
    ok = ok && BCryptFinishHash(hash, sum.data(), static_cast<ULONG>(sum.size()), 0) >= 0 && sum == expected;
    if (hash) BCryptDestroyHash(hash);
    if (algorithm) BCryptCloseAlgorithmProvider(algorithm, 0);
    CloseHandle(file);
    return ok;
}

#include "player.inc"
#include "bake.inc"

BOOL CALLBACK InitializeHooks(PINIT_ONCE, PVOID, PVOID*) noexcept {
    wchar_t executable[MAX_PATH], marker[MAX_PATH];
    const DWORD size = GetModuleFileNameW(nullptr, executable, _countof(executable));
    if (!size || size >= _countof(executable)) return TRUE;
    const auto slash = std::wcsrchr(executable, L'\\');
    if (!slash || _wcsicmp(slash + 1, L"supermegabaseball.exe") != 0) return TRUE;
    const auto folder_size = static_cast<size_t>(slash + 1 - executable);
    if (folder_size + _countof(mock_neck_runtime::kOptIn) > _countof(marker)) return TRUE;
    std::wmemcpy(marker, executable, folder_size);
    std::wmemcpy(marker + folder_size, mock_neck_runtime::kOptIn, _countof(mock_neck_runtime::kOptIn));
    const auto attributes = GetFileAttributesW(marker);
    if (attributes == INVALID_FILE_ATTRIBUTES || attributes & FILE_ATTRIBUTE_DIRECTORY) return TRUE;
    if (!MatchesFileHash(executable, kGameHash)) {
        Log("Team Mock Neck disabled. Unsupported SMB4 executable SHA-256.");
        return TRUE;
    }

    image_base = reinterpret_cast<uintptr_t>(GetModuleHandleW(nullptr));
    const bool ready = mock_neck_runtime::LoadStyles(marker) && mock_neck_runtime::ReadSettings() &&
                       mock_neck_runtime::InstallEditor() && collar_bake::Install();
    mock_neck_runtime::enabled.store(ready, std::memory_order_release);
    Log(ready ? "Team Mock Neck: Body-tab toggle and team styles enabled."
              : "Team Mock Neck disabled. Could not initialize the editor, styles, or character bake.");
    return TRUE;
}

HMODULE real_input;
INIT_ONCE input_once = INIT_ONCE_STATIC_INIT;
INIT_ONCE hook_once = INIT_ONCE_STATIC_INIT;

BOOL CALLBACK LoadSystemInput(PINIT_ONCE, PVOID, PVOID*) noexcept {
    wchar_t path[MAX_PATH];
    constexpr wchar_t suffix[] = L"\\dinput8.dll";
    const UINT len = GetSystemDirectoryW(path, _countof(path));
    if (len && len + _countof(suffix) <= _countof(path)) {
        std::wmemcpy(path + len, suffix, _countof(suffix));
        real_input = LoadLibraryExW(path, nullptr, LOAD_LIBRARY_SEARCH_SYSTEM32);
    }
    return TRUE;
}

}  // namespace

extern "C" __declspec(dllexport) HRESULT WINAPI DirectInput8Create(HINSTANCE instance, DWORD version,
                                                                   const IID& iid, void** output,
                                                                   void* outer) noexcept {
    using CreateInput = HRESULT (WINAPI *)(HINSTANCE, DWORD, const IID&, void**, void*);
    InitOnceExecuteOnce(&input_once, LoadSystemInput, nullptr, nullptr);
    if (!real_input) return HRESULT_FROM_WIN32(ERROR_MOD_NOT_FOUND);
    const auto original = std::bit_cast<CreateInput>(GetProcAddress(real_input, "DirectInput8Create"));
    if (!original) return HRESULT_FROM_WIN32(ERROR_PROC_NOT_FOUND);
    const HRESULT result = original(instance, version, iid, output, outer);
    if (SUCCEEDED(result)) InitOnceExecuteOnce(&hook_once, InitializeHooks, nullptr, nullptr);
    return result;
}
