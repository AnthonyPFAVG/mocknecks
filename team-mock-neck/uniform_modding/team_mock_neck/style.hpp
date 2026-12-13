#pragma once

#include "material.hpp"

namespace team_mock_neck {

using Guid = mock_neck::PlayerGuid;

struct Style {
    char prefix[5];
    std::uint32_t salt;
};

struct TeamStyle {
    Guid team;
    std::size_t style;
};

inline const Style* Select(const Guid& active, const Guid& source, std::span<const Style> styles,
                           std::span<const TeamStyle> exact, std::span<const TeamStyle> lineage) noexcept {
    if (active == Guid{}) return nullptr;
    for (const auto entries : {exact, lineage}) {
        for (const auto& entry : entries) {
            if (entry.team == active) return &styles[entry.style];
        }
    }
    if (source != Guid{}) {
        for (const auto& entry : lineage) {
            if (entry.team == source) return &styles[entry.style];
        }
    }
    return nullptr;
}

inline std::uint32_t AppearanceHash(std::uint32_t stock, const Style& style) noexcept {
    return stock == style.salt ? ~style.salt : stock ^ style.salt;
}

template <typename Lookup>
bool BuildMaterial(const Style& style, const mock_neck::ParameterBuffer& stock, Lookup lookup,
                   mock_neck::ParameterBuffer& result, mock_neck::BakePass pass, bool& used_fabric) noexcept {
    used_fabric = false;
    std::uint32_t size;
    std::memcpy(&size, stock.data(), sizeof(size));
    if (size != stock.size()) return false;
    struct Catalog { const char* stock; const char* fitted; const char* fabric; const char* extension; unsigned count; };
    constexpr std::array catalogs{
        Catalog{"Male", "Mock", "Coat", "", 32},
        Catalog{"Female", "Collar", "Fabric", "FE", 12},
    };
    char name[128];
    const auto resolve = [&](const char* prefix, const char* extension, unsigned head, const char* suffix) {
        std::snprintf(name, sizeof(name), "assets/characters/baseball/Heads/maps/Head_%s%s_%02u_%s.png",
                      prefix, extension, head, suffix);
        return lookup(name);
    };
    for (const auto& catalog : catalogs) {
        for (unsigned head = 1; head <= catalog.count; ++head) {
            mock_neck::HeadTextures textures{};
            textures.stock[0] = resolve(catalog.stock, "", head, "ALB");
            if (!mock_neck::FindTexture(stock, 0, textures.stock[0])) continue;
            textures.stock[1] = resolve(catalog.stock, "", head, "Multiply_ALB");
            textures.stock[2] = resolve(catalog.stock, "", head, "NRM");
            textures.stock[3] = resolve(catalog.stock, "", head, "RGH");
            textures.collar[2] = resolve(catalog.fitted, "", head, "NRM");
            textures.collar[3] = resolve(catalog.fitted, "", head, "RGH");
            const auto color = resolve(style.prefix, catalog.extension, head, "ALB");
            const auto mask = resolve(catalog.fabric, "", head, "Multiply_ALB");
            used_fabric = mock_neck::BuildFabricMaterial(stock, textures, pass, color, mask, result);
            return used_fabric;
        }
    }
    return false;
}

}  // namespace team_mock_neck
