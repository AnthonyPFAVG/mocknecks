namespace collar_bake {

constexpr uintptr_t kSchedule = 0x00ba6f40;
constexpr uintptr_t kPayloadConstructor = 0x00b96d80;
constexpr uintptr_t kPayloadDestructor = 0x00b98ce0;
constexpr uintptr_t kBake = 0x00ba2740;
constexpr uintptr_t kBakeMethodSlot = 0x02664af8;
constexpr uintptr_t kBakeAlbedoTechnique = 0x02fd2a48;
constexpr uintptr_t kBakeSurfaceTechnique = 0x02fd2a68;
constexpr uintptr_t kDraw = 0x00289fb0;

struct Payload {
    uintptr_t address{};
    const team_mock_neck::Style* style{};
    mock_neck::BakePass pass{mock_neck::BakePass::Other};
};

SRWLOCK payload_lock = SRWLOCK_INIT;
std::array<Payload, 1024> payloads{};
thread_local const team_mock_neck::Style* scheduling_style{};
thread_local Payload prepared{};

const team_mock_neck::Style* SelectedStyle(uintptr_t group) noexcept {
    if (!mock_neck_runtime::enabled.load(std::memory_order_acquire)) return nullptr;
    const auto actor = Pointer(group + 0x1430);
    const auto guid = mock_neck_runtime::ReadActor(actor);
    return mock_neck_runtime::IsOn(guid) ? mock_neck_runtime::StyleForActor(actor) : nullptr;
}

uintptr_t Schedule(uintptr_t group, uintptr_t builder, uintptr_t record) noexcept {
    const auto previous = scheduling_style;
    scheduling_style = SelectedStyle(group);
    const auto result = GameFunction<uintptr_t (*)(uintptr_t, uintptr_t, uintptr_t)>(kSchedule)(
        group, builder, record);
    scheduling_style = previous;
    return result;
}

uintptr_t SchedulePreview(uintptr_t group, uintptr_t builder) noexcept {
    const auto previous = scheduling_style;
    scheduling_style = SelectedStyle(group);
    const auto result = GameFunction<uintptr_t (*)(uintptr_t, uintptr_t)>(0x00ba8e80)(group, builder);
    scheduling_style = previous;
    return result;
}

void TrackPayload(uintptr_t payload) noexcept {
    if (!scheduling_style || !payload) return;
    AcquireSRWLockExclusive(&payload_lock);
    auto entry = std::ranges::find(payloads, payload, &Payload::address);
    if (entry == payloads.end()) entry = std::ranges::find(payloads, uintptr_t{0}, &Payload::address);
    if (entry != payloads.end()) *entry = {payload, scheduling_style};
    ReleaseSRWLockExclusive(&payload_lock);
}

uintptr_t CreatePayload(uintptr_t object, uintptr_t builder, uintptr_t source) noexcept {
    const auto payload = GameFunction<uintptr_t (*)(uintptr_t, uintptr_t, uintptr_t)>(kPayloadConstructor)(
        object, builder, source);
    TrackPayload(payload);
    return payload;
}

uintptr_t CreatePreviewJob(uintptr_t object, uintptr_t payload_ref, uint32_t job, uintptr_t graphics,
                           uintptr_t technique) noexcept {
    TrackPayload(Pointer(payload_ref));
    using Original = uintptr_t (*)(uintptr_t, uintptr_t, uint32_t, uintptr_t, uintptr_t);
    return GameFunction<Original>(0x00b978c0)(object, payload_ref, job, graphics, technique);
}

void DestroyPayload(uintptr_t payload) noexcept {
    AcquireSRWLockExclusive(&payload_lock);
    const auto found = std::ranges::find(payloads, payload, &Payload::address);
    if (found != payloads.end()) *found = {};
    ReleaseSRWLockExclusive(&payload_lock);
    GameFunction<void (*)(uintptr_t)>(kPayloadDestructor)(payload);
}

uintptr_t Bake(uintptr_t job, uintptr_t graphics) noexcept {
    const auto previous = prepared;
    prepared = {};
    if (mock_neck_runtime::enabled.load(std::memory_order_acquire)) {
        const auto payload = Pointer(job + 8);
        if (payload) {
            AcquireSRWLockShared(&payload_lock);
            const auto selected = std::ranges::find(payloads, payload, &Payload::address);
            if (selected != payloads.end()) prepared = *selected;
            ReleaseSRWLockShared(&payload_lock);
        }
        const auto technique = Pointer(job + 0x20);
        if (technique == image_base + kBakeAlbedoTechnique) prepared.pass = mock_neck::BakePass::Albedo;
        if (technique == image_base + kBakeSurfaceTechnique) prepared.pass = mock_neck::BakePass::Surface;
    }
    const auto result = GameFunction<uintptr_t (*)(uintptr_t, uintptr_t)>(kBake)(job, graphics);
    prepared = previous;
    return result;
}

uintptr_t LookupTexture(const char* name) noexcept {
    const auto node = GameFunction<uintptr_t (*)(const char*)>(0x002babc0)(name);
    if (!node) return 0;
    auto type = Pointer(node + 0x40);
    for (int depth = 0; type && depth < 16; ++depth) {
        if (type == image_base + 0x03082700) return Pointer(node + 0x38);
        type = Pointer(type + 0x78);
    }
    return 0;
}

uintptr_t FindHeadParameters(uintptr_t material_list) noexcept {
    const auto parts = Pointer(prepared.address + 0x1358);
    const auto atom = Pointer(image_base + 0x034d7520);
    uint32_t count;
    if (!parts || !atom || !Read(prepared.address + 0x1360, count) || count > 128) return 0;
    for (uint32_t i = 0; i < count; ++i) {
        const auto part = Pointer(parts + i * 24);
        if (part && Pointer(part + 0x78) == material_list && Pointer(part + 8) == atom)
            return Pointer(part + 0x60);
    }
    return 0;
}

struct DrawMaterials {
    uintptr_t methods;
    uintptr_t material_list;
};

struct MaterialList {
    uint32_t count;
    uint32_t padding;
    uintptr_t single_material;
};

struct Material {
    uintptr_t shader;
    uintptr_t parameters;
};

int Draw(uintptr_t renderer, uintptr_t mesh, const DrawMaterials* descriptor, uintptr_t options,
         uint32_t flags, uintptr_t diagnostic) noexcept {
    const auto original = GameFunction<int (*)(uintptr_t, uintptr_t, const DrawMaterials*, uintptr_t,
                                               uint32_t, uintptr_t)>(kDraw);
    DrawMaterials actual{};
    MaterialList materials{};
    Material material{};
    const auto address = reinterpret_cast<uintptr_t>(descriptor);
    const auto parameters = prepared.style && Read(address, actual) &&
                            actual.methods == image_base + 0x01fe8f48
                            ? FindHeadParameters(actual.material_list) : 0;
    if (!parameters || !Read(actual.material_list, materials) || (materials.count & 0x7fffffffu) != 1 ||
        !Read(materials.single_material, material) || !material.shader || material.parameters != parameters) {
        return original(renderer, mesh, descriptor, options, flags, diagnostic);
    }

    mock_neck::ParameterBuffer stock;
    alignas(16) mock_neck::ParameterBuffer tinted;
    bool fabric;
    if (!Read(parameters, stock) || !team_mock_neck::BuildMaterial(
            *prepared.style, stock, LookupTexture, tinted, prepared.pass, fabric)) {
        if (!mock_neck_runtime::reported_missing.exchange(true)) {
            Log("Mock neck: head material or a fitted texture was unavailable.");
        }
        return original(renderer, mesh, descriptor, options, flags, diagnostic);
    }
    material.parameters = reinterpret_cast<uintptr_t>(tinted.data());
    materials.single_material = reinterpret_cast<uintptr_t>(&material);
    actual.material_list = reinterpret_cast<uintptr_t>(&materials);
    const auto result = original(renderer, mesh, &actual, options, flags, diagnostic);
    if (result == 0 && fabric) {
        if (prepared.pass == mock_neck::BakePass::Albedo && !mock_neck_runtime::reported_fabric.exchange(true)) {
            Log("Mock neck: submitted the separate fabric albedo layer.");
        } else if (prepared.pass == mock_neck::BakePass::Surface &&
                   !mock_neck_runtime::reported_fabric_surface.exchange(true)) {
            Log("Mock neck: submitted the fabric surface without the skin lighting flag.");
        }
    }
    if (result == 0 && !mock_neck_runtime::reported_submission.exchange(true)) {
        Log("Mock neck: submitted the selected player's private head maps.");
    }
    return result;
}

bool Install() noexcept {
    const std::array sites{
        CallSite{0x00ba4e60, 0xfe46e9000020dbe8ull, reinterpret_cast<uintptr_t>(&Schedule)},
        CallSite{0x00ba6fd3, 0xfffefda8e8c88b48ull, reinterpret_cast<uintptr_t>(&CreatePayload)},
        CallSite{0x00b9ff42, 0xbaffff8d99e8cb8bull, reinterpret_cast<uintptr_t>(&DestroyPayload)},
        CallSite{0x00ba2a68, 0x8d4890ff6e7543e8ull, reinterpret_cast<uintptr_t>(&Draw)},
        CallSite{0x00ba49e3, 0x00004498e8d68b48ull, reinterpret_cast<uintptr_t>(&SchedulePreview)},
        CallSite{0x00ba8f93, 0xfffee928e8c88b48ull, reinterpret_cast<uintptr_t>(&CreatePreviewJob)},
    };
    if (Pointer(image_base + kBakeMethodSlot) != image_base + kBake || !InstallCalls(sites)) return false;
    bool swapped = false;
    if (SwapWord(image_base + kBakeMethodSlot, image_base + kBake, reinterpret_cast<uintptr_t>(&Bake), swapped)) {
        return true;
    }
    if (swapped) {
        bool restored = false;
        SwapWord(image_base + kBakeMethodSlot, reinterpret_cast<uintptr_t>(&Bake), image_base + kBake, restored);
    }
    return false;
}

}  // namespace collar_bake
