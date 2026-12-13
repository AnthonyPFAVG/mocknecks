// Included inside the team's copy of the existing player-editor runtime.
std::vector<team_mock_neck::Style> styles;
std::vector<team_mock_neck::TeamStyle> exact_styles, lineage_styles;

bool LoadStyles(const wchar_t* filename) noexcept {
    constexpr size_t header_size = 20;
    constexpr DWORD maximum_size = 4 * 1024 * 1024;
    const auto file = CreateFileW(filename, GENERIC_READ, FILE_SHARE_READ, nullptr,
                                  OPEN_EXISTING, FILE_FLAG_SEQUENTIAL_SCAN, nullptr);
    if (file == INVALID_HANDLE_VALUE) return false;
    const DWORD size = GetFileSize(file, nullptr);
    std::vector<unsigned char> bytes;
    try {
        if (size >= header_size && size <= maximum_size) bytes.resize(size);
    } catch (...) {
        CloseHandle(file);
        return false;
    }
    DWORD read = 0;
    const bool ok = !bytes.empty() && ReadFile(file, bytes.data(), size, &read, nullptr) && read == size;
    CloseHandle(file);
    if (!ok || std::memcmp(bytes.data(), "SMB4TMN1", 8) != 0) return false;

    size_t cursor = 8;
    const auto take_word = [&] {
        uint32_t value;
        std::memcpy(&value, bytes.data() + cursor, sizeof(value));
        cursor += sizeof(value);
        return value;
    };
    const size_t styles_count = take_word(), exact_count = take_word(), lineage_count = take_word();
    if (styles_count > 4096 || header_size + styles_count * 4 + (exact_count + lineage_count) * 20 != size)
        return false;
    try {
        styles.resize(styles_count);
        for (size_t i = 0; i < styles_count; ++i) {
            auto& style = styles[i];
            style.salt = take_word();
            if (style.salt == 0 || style.salt == 0xffffffffu) return false;
            std::snprintf(style.prefix, sizeof(style.prefix), "T%03X", static_cast<unsigned>(i));
        }
        const auto load_rules = [&](std::vector<team_mock_neck::TeamStyle>& rules, size_t count) {
            rules.resize(count);
            for (auto& rule : rules) {
                std::memcpy(rule.team.data(), bytes.data() + cursor, rule.team.size());
                cursor += rule.team.size();
                rule.style = take_word();
                if (rule.team == team_mock_neck::Guid{} || rule.style >= styles_count) return false;
            }
            return true;
        };
        return load_rules(exact_styles, exact_count) && load_rules(lineage_styles, lineage_count);
    } catch (...) {
        return false;
    }
}

const team_mock_neck::Style* StyleForTeam(uintptr_t team) noexcept {
    team_mock_neck::Guid active{}, source{};
    if (!team || !Read(team + 0x40, active)) return nullptr;
    if (!Read(team + 0x563c, source)) source = {};
    return team_mock_neck::Select(active, source, styles, exact_styles, lineage_styles);
}

const team_mock_neck::Style* StyleForActor(uintptr_t actor) noexcept {
    if (Pointer(actor) != image_base + kActorTable) return nullptr;
    // The stock appearance hash itself reads its team definition at this offset.
    return StyleForTeam(Pointer(actor + 0x16138));
}

uintptr_t SelectedTeam() noexcept {
    if (!active_body || Pointer(active_body) != image_base + kBodyTable) return 0;
    uint8_t active = 0;
    if (!Read(active_body + 0xd0, active) || !active) return 0;
    const auto editor = Pointer(active_body + 0x38);
    if (Pointer(editor) != image_base + kEditorTable) return 0;
    return Pointer(editor + 0x58a18);
}

bool SetTeamSettingsPath() noexcept {
    const auto size = GetModuleFileNameW(nullptr, settings_path, _countof(settings_path));
    if (!size || size >= _countof(settings_path)) return false;
    const auto slash = std::wcsrchr(settings_path, L'\\');
    constexpr wchar_t marker[] = L"smb4-team-mock-neck-installed.json";
    if (!slash || static_cast<size_t>(slash + 1 - settings_path) + _countof(marker) > _countof(settings_path))
        return false;
    std::wmemcpy(slash + 1, marker, _countof(marker));
    if (GetFileAttributesW(settings_path) != INVALID_FILE_ATTRIBUTES) {
        constexpr wchar_t suffix[] = L"\\SMB4 Team Mock Neck\\smb4-team-mock-neck-players.ini";
        const auto local = GetEnvironmentVariableW(L"LOCALAPPDATA", settings_path, _countof(settings_path));
        if (!local || local + _countof(suffix) > _countof(settings_path)) return false;
        std::wmemcpy(settings_path + local, suffix, _countof(suffix));
        return true;
    }
    constexpr wchar_t filename[] = L"smb4-team-mock-neck-players.ini";
    if (static_cast<size_t>(slash + 1 - settings_path) + _countof(filename) > _countof(settings_path))
        return false;
    std::wmemcpy(slash + 1, filename, _countof(filename));
    return true;
}
