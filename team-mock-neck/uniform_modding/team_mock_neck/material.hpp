#pragma once

#include <array>
#include <cstddef>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <span>

namespace mock_neck {

using PlayerGuid = std::array<std::uint8_t, 16>;

struct TextureBinding {
    std::uint64_t state;
    std::uintptr_t sampler;
    std::uintptr_t texture;
};
static_assert(sizeof(TextureBinding) == 24);

using LinearColor = std::array<float, 4>;
using ParameterBuffer = std::array<std::byte, 2896>;

enum class BakePass { Other, Albedo, Surface };

struct HeadTextures {
    // Base albedo, multiply albedo, normal and roughness, in that order.
    std::array<std::uintptr_t, 4> stock;
    std::array<std::uintptr_t, 4> collar;
};

inline std::size_t FindTexture(const ParameterBuffer& stock, std::size_t map,
                               std::uintptr_t texture) noexcept {
    if (!texture) return 0;
    constexpr std::array<std::size_t, 4> offsets{0x7e8, 0x7e8, 0x758, 0x7a0};
    const std::size_t layer_count = map < 2 ? 12 : 1;
    std::size_t matched = 0;
    for (std::size_t layer = 0; layer < layer_count; ++layer) {
        const auto offset = offsets[map] - layer * 0xa8 + offsetof(TextureBinding, texture);
        std::uintptr_t pointer;
        std::memcpy(&pointer, stock.data() + offset, sizeof(pointer));
        if (pointer != texture) continue;
        if (matched) return 0;
        matched = offset;
    }
    return matched;
}

inline bool BuildFabricMaterial(const ParameterBuffer& stock, const HeadTextures& textures,
                                BakePass pass, std::uintptr_t color_map, std::uintptr_t mask_map,
                                ParameterBuffer& result) noexcept {
    constexpr std::size_t use_layer = 0x98c;
    uint32_t active;
    std::memcpy(&active, stock.data() + use_layer, sizeof(active));
    if (active || !color_map || !mask_map || color_map == mask_map) return false;
    const auto base_albedo = FindTexture(stock, 0, textures.stock[0]);
    const auto normal = FindTexture(stock, 2, textures.stock[2]);
    const auto roughness = FindTexture(stock, 3, textures.stock[3]);
    if (!base_albedo || !FindTexture(stock, 1, textures.stock[1]) || !normal || !roughness ||
        !textures.collar[2] || !textures.collar[3] || textures.collar[2] == textures.stock[2] ||
        textures.collar[3] == textures.stock[3]) return false;

    result = stock;
    const auto write = [&result]<typename T>(std::size_t offset, const T& value) {
        std::memcpy(result.data() + offset, &value, sizeof(value));
    };
    write(normal, textures.collar[2]);
    write(roughness, textures.collar[3]);
    if (pass == BakePass::Other) return true;

    // Use the last layer and match the stock head UVs so both bakes share the collar mask.
    const std::size_t base_layer = (0x7f8 - base_albedo) / 0xa8;
    TextureBinding color, mask;
    std::memcpy(&color, stock.data() + base_albedo - offsetof(TextureBinding, texture), sizeof(color));
    mask = color;
    color.texture = color_map;
    mask.texture = mask_map;
    write(0x98, mask);
    write(use_layer, uint32_t{1});
    write(0x978, uint32_t{0});  // Replace through the layer mask.
    std::memcpy(result.data() + 0x970, stock.data() + 0xb28 - base_layer * 0x28, 2 * sizeof(uint32_t));
    constexpr uint32_t red_mask = 0x200;
    if (pass == BakePass::Albedo) {
        write(0xb0, color);
        write(0x8b0, LinearColor{1, 1, 1, 1});
        write(0x8ac, red_mask | 0x1);  // Albedo map.
    } else {
        write(0x97c, 0.0f);  // Classify the masked surface as fabric.
        write(0x8ac, red_mask | 0x40);  // Constant skinness.
    }
    return true;
}

}  // namespace mock_neck
