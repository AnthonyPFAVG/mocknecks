namespace mock_neck_runtime {

using mock_neck::PlayerGuid;
constexpr wchar_t kOptIn[] = L"smb4-team-mock-neck.offline.bin";
constexpr uintptr_t kActorTable = 0x0266a018;
constexpr uintptr_t kDefinitionTable = 0x01fec210;
constexpr uintptr_t kBodyTable = 0x02741800;
constexpr uintptr_t kEditorTable = 0x02741ef8;
constexpr uintptr_t kAppearanceHash = 0x00bddc70;
constexpr uintptr_t kEnterBody = 0x011bea60;
constexpr uintptr_t kLeaveBody = 0x011bf950;
constexpr wchar_t kPanelClass[] = L"SMB4TeamMockNeckControl";

std::atomic<bool> enabled{false};
std::atomic<bool> reported_submission{false};
std::atomic<bool> reported_fabric{false};
std::atomic<bool> reported_fabric_surface{false};
std::atomic<bool> reported_missing{false};
SRWLOCK settings_lock = SRWLOCK_INIT;
std::array<PlayerGuid, 512> players{};
wchar_t settings_path[MAX_PATH]{};
uintptr_t active_body{};
HWND panel{};

PlayerGuid ReadDefinition(uintptr_t player) noexcept {
    PlayerGuid guid{};
    if (Pointer(player) == image_base + kDefinitionTable) Read(player + 0x78, guid);
    return guid;
}

PlayerGuid ReadActor(uintptr_t actor) noexcept {
    if (Pointer(actor) != image_base + kActorTable) return {};
    return ReadDefinition(Pointer(actor + 0x16130));
}

#include "runtime.inc"

PlayerGuid SelectedPlayer() noexcept {
    const auto team = SelectedTeam();
    uint32_t index = 0;
    if (!team || !Read(image_base + 0x02e979d0, index) || index >= 22) return {};
    return ReadDefinition(team + 0x1328 + 0x2a8 * index);
}

bool IsOn(const PlayerGuid& guid) noexcept {
    if (guid == PlayerGuid{}) return false;
    AcquireSRWLockShared(&settings_lock);
    const bool on = std::ranges::find(players, guid) != players.end();
    ReleaseSRWLockShared(&settings_lock);
    return on;
}

void FormatGuid(const PlayerGuid& guid, wchar_t (&text)[33]) noexcept {
    constexpr wchar_t digits[] = L"0123456789abcdef";
    for (size_t i = 0; i < guid.size(); ++i) {
        text[i * 2] = digits[guid[i] >> 4];
        text[i * 2 + 1] = digits[guid[i] & 15];
    }
    text[32] = L'\0';
}

bool ReadSettings() noexcept {
    if (!SetTeamSettingsPath()) return false;
    wchar_t entries[24000]{};
    const DWORD count = GetPrivateProfileSectionW(L"Players", entries, _countof(entries), settings_path);
    if (count >= _countof(entries) - 2) return false;
    const auto nibble = [](wchar_t c) -> int {
        if (c >= L'0' && c <= L'9') return c - L'0';
        if (c >= L'a' && c <= L'f') return c - L'a' + 10;
        return -1;
    };
    size_t used = 0;
    for (const wchar_t* entry = entries; *entry; entry += std::wcslen(entry) + 1) {
        if (used == players.size() || std::wcslen(entry) != 34 || std::wcscmp(entry + 32, L"=1")) return false;
        PlayerGuid guid{};
        for (size_t i = 0; i < guid.size(); ++i) {
            const int high = nibble(entry[i * 2]), low = nibble(entry[i * 2 + 1]);
            if (high < 0 || low < 0) return false;
            guid[i] = static_cast<uint8_t>(high * 16 + low);
        }
        if (guid == PlayerGuid{} || std::ranges::find(players, guid) != players.end()) return false;
        players[used++] = guid;
    }
    return true;
}

bool Toggle(const PlayerGuid& guid) noexcept {
    if (guid == PlayerGuid{}) return false;
    wchar_t key[33];
    FormatGuid(guid, key);
    AcquireSRWLockExclusive(&settings_lock);
    auto slot = std::ranges::find(players, guid);
    const bool on = slot != players.end();
    if (!on) slot = std::ranges::find(players, PlayerGuid{});
    const bool saved = slot != players.end() &&
        WritePrivateProfileStringW(L"Players", key, on ? nullptr : L"1", settings_path);
    if (saved) *slot = on ? PlayerGuid{} : guid;
    ReleaseSRWLockExclusive(&settings_lock);
    return saved;
}

uint32_t AppearanceHash(uintptr_t actor) noexcept {
    const auto stock = GameFunction<uint32_t (*)(uintptr_t)>(kAppearanceHash)(actor);
    if (!enabled.load(std::memory_order_acquire) || !IsOn(ReadActor(actor))) return stock;
    const auto style = StyleForActor(actor);
    return style ? team_mock_neck::AppearanceHash(stock, *style) : stock;
}

void PositionPanel(HWND window) noexcept {
    RECT client{};
    const auto game = GetWindow(window, GW_OWNER);
    const auto foreground = GetForegroundWindow();
    if (!game || foreground != game || !GetClientRect(game, &client) || SelectedPlayer() == PlayerGuid{}) {
        ShowWindow(window, SW_HIDE);
        return;
    }
    const int width = 226, height = 62;
    POINT position{std::max(8L, client.right - width - 24), std::max(8L, client.bottom - height - 86)};
    if (!ClientToScreen(game, &position)) return;
    SetWindowPos(window, HWND_TOP, position.x, position.y, width, height, SWP_NOACTIVATE | SWP_SHOWWINDOW);
    InvalidateRect(window, nullptr, FALSE);
}

LRESULT CALLBACK PanelProcedure(HWND window, UINT message, WPARAM wparam, LPARAM lparam) noexcept {
    if (message == WM_MOUSEACTIVATE) return MA_NOACTIVATE;
    if (message == WM_TIMER) {
        PositionPanel(window);
        return 0;
    }
    if (message == WM_LBUTTONUP) {
        const auto guid = SelectedPlayer();
        if (!StyleForTeam(SelectedTeam())) return 0;
        if (Toggle(guid)) {
            Log(IsOn(guid) ? "Mock neck enabled for selected player." : "Mock neck disabled for selected player.");
        } else {
            Log("Mock neck setting could not be saved.");
        }
        InvalidateRect(window, nullptr, FALSE);
        return 0;
    }
    if (message == WM_PAINT) {
        PAINTSTRUCT paint;
        HDC dc = BeginPaint(window, &paint);
        RECT content;
        GetClientRect(window, &content);
        HBRUSH background = CreateSolidBrush(RGB(21, 28, 48));
        FillRect(dc, &content, background);
        DeleteObject(background);
        SelectObject(dc, GetStockObject(DEFAULT_GUI_FONT));
        SetBkMode(dc, TRANSPARENT);
        SetTextColor(dc, RGB(244, 239, 225));
        const bool on = IsOn(SelectedPlayer());
        const wchar_t* label = !StyleForTeam(SelectedTeam()) ? L"Mock Neck     No team style"
            : on ? L"Mock Neck     On" : L"Mock Neck     Off";
        RECT top{14, 8, content.right - 14, 33};
        DrawTextW(dc, label, -1, &top, DT_SINGLELINE | DT_VCENTER);
        SetTextColor(dc, RGB(177, 187, 211));
        RECT bottom{14, 32, content.right - 14, content.bottom - 5};
        DrawTextW(dc, L"Reselect player to refresh", -1, &bottom, DT_SINGLELINE | DT_VCENTER);
        EndPaint(window, &paint);
        return 0;
    }
    return DefWindowProcW(window, message, wparam, lparam);
}

using BodyCallback = int (*)(uintptr_t, uintptr_t, uintptr_t);

int EnterBody(uintptr_t body, uintptr_t previous, uintptr_t context) noexcept {
    const auto result = GameFunction<BodyCallback>(kEnterBody)(body, previous, context);
    if (result || !enabled.load(std::memory_order_acquire)) return result;
    const auto game = GetForegroundWindow();
    DWORD pid = 0;
    GetWindowThreadProcessId(game, &pid);
    if (pid != GetCurrentProcessId()) return result;
    active_body = body;
    if (panel) DestroyWindow(panel);
    WNDCLASSW window_class{};
    window_class.lpfnWndProc = &PanelProcedure;
    window_class.hInstance = GetModuleHandleW(nullptr);
    window_class.hCursor = LoadCursorW(nullptr, MAKEINTRESOURCEW(32649));
    window_class.lpszClassName = kPanelClass;
    RegisterClassW(&window_class);
    panel = CreateWindowExW(WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW, kPanelClass, L"Mock Neck", WS_POPUP,
                            0, 0, 0, 0, game, nullptr, window_class.hInstance, nullptr);
    if (panel) {
        SetTimer(panel, 1, 200, nullptr);
        PositionPanel(panel);
    }
    return result;
}

int LeaveBody(uintptr_t body, uintptr_t next, uintptr_t context) noexcept {
    if (active_body == body) {
        active_body = 0;
        if (panel) DestroyWindow(panel);
        panel = nullptr;
    }
    return GameFunction<BodyCallback>(kLeaveBody)(body, next, context);
}

bool InstallEditor() noexcept {
    struct Slot { uintptr_t address, original, replacement; };
    const std::array slots{
        Slot{kActorTable + 0x78, kAppearanceHash, reinterpret_cast<uintptr_t>(&AppearanceHash)},
        Slot{kBodyTable + 0x38, kEnterBody, reinterpret_cast<uintptr_t>(&EnterBody)},
        Slot{kBodyTable + 0x40, kLeaveBody, reinterpret_cast<uintptr_t>(&LeaveBody)},
    };
    for (const auto& slot : slots) {
        if (Pointer(image_base + slot.address) != image_base + slot.original) return false;
    }
    std::array<bool, slots.size()> changed{};
    for (size_t i = 0; i < slots.size(); ++i) {
        const auto& slot = slots[i];
        if (SwapWord(image_base + slot.address, image_base + slot.original, slot.replacement, changed[i])) continue;
        for (size_t j = 0; j <= i; ++j) {
            if (!changed[j]) continue;
            bool restored = false;
            SwapWord(image_base + slots[j].address, slots[j].replacement, image_base + slots[j].original, restored);
        }
        return false;
    }
    return true;
}

}  // namespace mock_neck_runtime
